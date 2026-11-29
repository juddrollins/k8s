# k8s

Local Kubernetes development environment using [kind](https://kind.sigs.k8s.io/) (Kubernetes IN Docker).

## Prerequisites

- [Docker](https://docs.docker.com/get-docker/)
- [kind](https://kind.sigs.k8s.io/docs/user/quick-start/#installation)
- [kubectl](https://kubernetes.io/docs/tasks/tools/)

## Setup

Create the cluster:

```bash
kind create cluster
```

Verify it's running:

```bash
kubectl cluster-info --context kind-kind
```

## Usage

```bash
# List nodes
kubectl get nodes

# Delete the cluster
kind delete cluster
```

## AI troubleshooting agent

A minimal LLM agent that diagnoses broken workloads using read-only cluster access.
It uses an Ollama model (`qwen3.5:9b` by default) and has no Python dependencies. Set `OLLAMA_URL` if Ollama runs on another machine.

```bash
kind create cluster --config kind-netlab.yaml   # if not already running
kubectl apply -f scenarios/broken.yaml          # 5 intentionally broken workloads in ns "demo"
./agent/make-kubeconfig.sh                      # read-only ServiceAccount (`view`), 24h token
python3 agent/agent.py "why is checkout broken in namespace demo?"
```

- `agent/agent.py` — agent loop with read-only kubectl tools (get, describe, logs, events)
- `agent/rbac.yaml` — ServiceAccount bound to `view`: no writes, no Secrets
- `scenarios/broken.yaml` — CrashLoopBackOff, ImagePullBackOff, OOMKilled, Pending, Service selector mismatch

Override the model with `OLLAMA_URL`, `LLM_MODEL`, `LLM_NUM_CTX`. Thinking is off by default; `LLM_THINK=1` turns it on.
