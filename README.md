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
