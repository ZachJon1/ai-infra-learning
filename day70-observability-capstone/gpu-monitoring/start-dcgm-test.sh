#!/usr/bin/env bash

set -euo pipefail

docker run -d \
  --name day70-dcgm-exporter \
  --gpus all \
  -p 127.0.0.1:9400:9400 \
  nvcr.io/nvidia/k8s/dcgm-exporter:4.4.1-4.6.0-ubuntu22.04