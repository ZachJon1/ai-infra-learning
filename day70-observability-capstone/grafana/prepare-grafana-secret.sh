#!/usr/bin/env bash

set -euo pipefail

NAMESPACE="day70-observability"
CONTEXT="gpu-lab"

if kubectl --context="$CONTEXT" \
  get secret grafana-admin \
  -n "$NAMESPACE" >/dev/null 2>&1; then

    echo "Grafana administrator Secret already exists."
    exit 0

fi

read -rsp "Enter Grafana administrator password: " PASSWORD
echo

if [[ ${#PASSWORD} -lt 12 ]]; then
    echo "Use a password of at least 12 characters."
    exit 1
fi

printf '%s' "$PASSWORD" |
  kubectl --context="$CONTEXT" \
    create secret generic grafana-admin \
    -n "$NAMESPACE" \
    --from-literal=admin-user=admin \
    --from-file=admin-password=/dev/stdin

unset PASSWORD
