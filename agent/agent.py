#!/usr/bin/env python3
"""Minimal Kubernetes troubleshooting agent.

Talks to Ollama's native chat API and gives the model a few read-only kubectl
tools. Standard library only. (Native API rather than Ollama's OpenAI-compatible
one because only the native API lets us raise the context window per request.)

    python3 agent/agent.py "why is checkout broken in namespace demo?"

Environment:
    OLLAMA_URL     default http://localhost:11434  (point at a remote Ollama, e.g. over Tailscale)
    LLM_MODEL      default qwen3.5:9b
    LLM_NUM_CTX    default 16384  (Ollama's server default of 4096 is too small for tool output)
    LLM_THINK      default off; set to 1 to let the model reason before each step (slower)
    AGENT_KUBECONFIG  default agent/kubeconfig (read-only ServiceAccount)
"""
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
MODEL = os.environ.get("LLM_MODEL", "qwen3.5:9b")
NUM_CTX = int(os.environ.get("LLM_NUM_CTX", "16384"))
THINK = os.environ.get("LLM_THINK", "0").lower() in ("1", "true", "yes", "on")
KUBECONFIG = os.environ.get("AGENT_KUBECONFIG", str(Path(__file__).parent / "kubeconfig"))
MAX_STEPS = 15
MAX_OUTPUT = 6000  # chars of tool output sent back to the model

SYSTEM_PROMPT = """You are a Kubernetes troubleshooting assistant with read-only cluster access.
Investigate by calling tools: start broad (list pods, events), then drill into the
failing resource (describe, logs, previous logs for restarting containers).
Check Services against their endpoints and pod labels when traffic is the concern.
Verify labels with describe; never infer from names.
Do not guess: base every conclusion on tool output you actually saw.
When done, reply with:
ROOT CAUSE: <one or two sentences>
EVIDENCE: <the specific output lines that prove it>
FIX: <the exact change or command a human should apply>"""

# --- tools -------------------------------------------------------------------

NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9.\-/]*$")  # blocks flag injection like "--kubeconfig=..."


def _arg(value, field):
    if value is None:
        return None
    value = str(value).strip()
    if not NAME_RE.match(value):
        raise ValueError(f"invalid {field}: {value!r}")
    return value


def kubectl(*args):
    cmd = ["kubectl", "--kubeconfig", KUBECONFIG, "--request-timeout=20s", *args]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    out = (p.stdout + p.stderr).strip() or "(no output)"
    if len(out) > MAX_OUTPUT:
        out = out[:MAX_OUTPUT] + f"\n... (truncated, {len(out)} chars total)"
    return out


def kubectl_get(resource, namespace=None, name=None, wide=False):
    args = ["get", _arg(resource, "resource")]
    if name:
        args.append(_arg(name, "name"))
    args += ["-n", _arg(namespace, "namespace")] if namespace else ["-A"]
    if wide:
        args += ["-o", "wide"]
    return kubectl(*args)


def kubectl_describe(resource, name, namespace):
    return kubectl("describe", _arg(resource, "resource"), _arg(name, "name"), "-n", _arg(namespace, "namespace"))


def kubectl_logs(pod, namespace, previous=False, container=None):
    args = ["logs", _arg(pod, "pod"), "-n", _arg(namespace, "namespace"), "--tail=100"]
    if container:
        args += ["-c", _arg(container, "container")]
    if previous:
        args.append("--previous")
    return kubectl(*args)


def get_events(namespace):
    return kubectl("get", "events", "-n", _arg(namespace, "namespace"), "--sort-by=.lastTimestamp")


TOOLS = {
    "kubectl_get": (kubectl_get, "List resources, e.g. pods, deployments, services, endpoints, nodes.", {
        "resource": {"type": "string", "description": "Resource type, e.g. pods"},
        "namespace": {"type": "string", "description": "Namespace; omit for all namespaces"},
        "name": {"type": "string", "description": "Optional single resource name"},
        "wide": {"type": "boolean", "description": "Use -o wide"},
    }, ["resource"]),
    "kubectl_describe": (kubectl_describe, "Describe one resource, including its recent events.", {
        "resource": {"type": "string"},
        "name": {"type": "string"},
        "namespace": {"type": "string"},
    }, ["resource", "name", "namespace"]),
    "kubectl_logs": (kubectl_logs, "Last 100 log lines of a pod. Use previous=true for a crashed/restarted container.", {
        "pod": {"type": "string"},
        "namespace": {"type": "string"},
        "previous": {"type": "boolean"},
        "container": {"type": "string"},
    }, ["pod", "namespace"]),
    "get_events": (get_events, "Events in a namespace, oldest first.", {
        "namespace": {"type": "string"},
    }, ["namespace"]),
}

TOOL_SPECS = [
    {"type": "function", "function": {
        "name": name, "description": desc,
        "parameters": {"type": "object", "properties": props, "required": req},
    }}
    for name, (_, desc, props, req) in TOOLS.items()
]


def run_tool(name, args):
    try:
        if isinstance(args, str):
            args = json.loads(args or "{}")
        fn = TOOLS[name][0]
        return fn(**args)
    except KeyError:
        return f"error: unknown tool {name}"
    except Exception as e:  # report back to the model so it can correct itself
        return f"error: {e}"


# --- agent loop --------------------------------------------------------------

def chat(messages):
    body = json.dumps({
        "model": MODEL, "messages": messages, "tools": TOOL_SPECS,
        "stream": False, "think": THINK, "options": {"num_ctx": NUM_CTX},
    }).encode()
    req = urllib.request.Request(f"{OLLAMA_URL}/api/chat", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        return json.load(resp)["message"]


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    if not Path(KUBECONFIG).exists():
        sys.exit(f"{KUBECONFIG} not found; run agent/make-kubeconfig.sh first")

    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": " ".join(sys.argv[1:])}]

    for step in range(1, MAX_STEPS + 1):
        msg = chat(messages)
        calls = msg.get("tool_calls") or []
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        if not calls:
            answer = (msg.get("content") or "").strip()
            thinking = msg.get("thinking") or ""
            if not answer and "ROOT CAUSE:" in thinking:
                # Qwen thinking models sometimes write the final answer in the thinking field.
                answer = thinking[thinking.rindex("ROOT CAUSE:"):].strip()
            print("\n" + (answer or "(empty answer)"))
            return
        for call in calls:
            fn = call["function"]
            print(f"[{step}] {fn['name']} {json.dumps(fn.get('arguments', {}))}", file=sys.stderr)
            result = run_tool(fn["name"], fn.get("arguments"))
            messages.append({"role": "tool", "tool_name": fn["name"], "content": result})

    print(f"\nGave up after {MAX_STEPS} steps without a final answer.")


if __name__ == "__main__":
    main()
