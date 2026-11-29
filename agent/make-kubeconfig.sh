#!/usr/bin/env bash
# Creates the agent's read-only ServiceAccount and writes agent/kubeconfig,
# which authenticates as that ServiceAccount instead of your cluster-admin user.
# The token lasts 24h; rerun this script to refresh it.
set -euo pipefail

CTX="${1:-kind-netlab}"
DIR="$(cd "$(dirname "$0")" && pwd)"
OUT="$DIR/kubeconfig"

kubectl --context "$CTX" apply -f "$DIR/rbac.yaml"

TOKEN=$(kubectl --context "$CTX" -n ai-agent create token k8s-agent --duration=24h)
SERVER=$(kubectl config view --minify --context "$CTX" -o jsonpath='{.clusters[0].cluster.server}')
CA=$(kubectl config view --raw --minify --context "$CTX" -o jsonpath='{.clusters[0].cluster.certificate-authority-data}')

umask 077
cat > "$OUT" <<EOF
apiVersion: v1
kind: Config
clusters:
  - name: cluster
    cluster:
      server: $SERVER
      certificate-authority-data: $CA
users:
  - name: k8s-agent
    user:
      token: $TOKEN
contexts:
  - name: k8s-agent
    context: {cluster: cluster, user: k8s-agent}
current-context: k8s-agent
EOF

echo "wrote $OUT"
echo -n "can list pods:     "; kubectl --kubeconfig "$OUT" auth can-i list pods -A
echo -n "can delete pods:   "; kubectl --kubeconfig "$OUT" auth can-i delete pods -A || true
echo -n "can read secrets:  "; kubectl --kubeconfig "$OUT" auth can-i get secrets -A || true
