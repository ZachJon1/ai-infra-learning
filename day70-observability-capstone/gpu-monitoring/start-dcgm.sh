#!/usr/bin/env bash

set -euo pipefail

HOST_IP=$(minikube -p gpu-lab ssh -- \
  'getent ahostsv4 host.minikube.internal' |
  awk 'NR==1 {print $1}')

if [[ -z "$HOST_IP" ]]; then
  echo "Unable to resolve Minikube host address"
  exit 1
fi

echo "Minikube host IP: $HOST_IP"

docker run -d \
  --name day70-dcgm-exporter \
  --hostname day70-dcgm-exporter \
  --gpus all \
  --restart unless-stopped \
  -e DCGM_EXPORTER_INTERVAL=1000 \
  -p 127.0.0.1:9400:9400 \
  -p "${HOST_IP}:9400:9400" \
  nvcr.io/nvidia/k8s/dcgm-exporter:4.4.1-4.6.0-ubuntu22.04

echo "Exporter target: ${HOST_IP}:9400"