#!/usr/bin/env bash

set -euo pipefail

PROFILE="gpu-lab"
NAMESPACE="day70-observability"

cd "$(dirname "$0")/.."

mkdir -p results kubernetes-metrics

minikube -p "$PROFILE" ssh -- \
  'sudo cat /var/lib/kubelet/pki/kubelet.crt' \
  > results/kubelet-serving-chain.pem

awk '
  /-----BEGIN CERTIFICATE-----/ {n++}
  n == 2 {print}
  /-----END CERTIFICATE-----/ && n == 2 {exit}
' results/kubelet-serving-chain.pem \
  > kubernetes-metrics/kubelet-ca.crt

openssl x509 \
  -in kubernetes-metrics/kubelet-ca.crt \
  -noout -subject -issuer -ext basicConstraints

NODE_IP=$(minikube -p "$PROFILE" ip)

openssl s_client \
  -connect "${NODE_IP}:10250" \
  -servername "$PROFILE" \
  -verify_hostname "$PROFILE" \
  -CAfile kubernetes-metrics/kubelet-ca.crt \
  -verify_return_error -brief \
  </dev/null

kubectl --context="$PROFILE" create configmap kubelet-serving-ca \
  -n "$NAMESPACE" \
  --from-file=kubelet-ca.crt=kubernetes-metrics/kubelet-ca.crt \
  --dry-run=client -o yaml \
  > kubernetes-metrics/kubelet-ca-configmap.yaml

kubectl --context="$PROFILE" apply \
  -f kubernetes-metrics/kubelet-ca-configmap.yaml