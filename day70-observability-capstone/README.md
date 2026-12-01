# Day 70 — AI Inference Observability Capstone

**Phase 4: Observability | AI Infrastructure / ML Systems Engineering | Completed December 1, 2026**

A single-node, GPU-backed Kubernetes inference platform with metrics, centralized logs, distributed traces, reliability objectives, alert routing and temperature-aware performance testing. All capstone workloads were built in a dedicated namespace from scratch on an existing GPU-enabled Minikube platform. This is an educational lab, not a production SLA or a high-availability deployment.

## Results at a glance

| Evidence | Result |
|---|---|
| Inference | Qwen2.5-0.5B-Instruct, vLLM, one RTX 3070 Laptop GPU |
| Monitoring | 14/14 scrape targets healthy at the verified final alerting checkpoint |
| Visualization | 6 provisioned Grafana dashboards, 50 panels |
| Reliability | 99.9% availability objective; 95% successful responses within 3 s; 8 recording and 9 alerting rules |
| Alert delivery | Critical firing and resolved webhooks verified; duplicate warning inhibited |
| Benchmark | 416/416 attempted requests successful, 26,624 generated tokens (excluding smoke test) |
| Burst throughput | 999.84 output tokens/s at concurrency 16; 11.02x C1 baseline |
| Overload screening | C32: two groups of 16 latencies, approximately 1.12 s and 2.09 s |
| Thermal guard | Extended C4 stopped after 12 of 144 requests; 132 never submitted |
| Failure/recovery | Backend endpoints removed: HTTP 502 (8.547 ms); restored: HTTP 200 (241.066 ms) |

## Architecture

```mermaid
flowchart TD
    C[Client / async benchmark] --> G[FastAPI inference gateway]
    G --> V[vLLM Service and GPU pod]
    V --> GPU[RTX 3070 Laptop GPU]
    G -->|OTLP HTTP spans| O[OpenTelemetry Collector]
    O -->|OTLP gRPC| T[Tempo]
    G -->|stdout JSON| L[Alloy]
    V -->|container logs| L
    L --> K[Loki]
    D[Host DCGM exporter] -->|scrape| P[Prometheus]
    S[kube-state-metrics / kubelet] -->|scrape| P
    G -->|metrics| P
    V -->|metrics| P
    O -->|metrics| P
    P -->|alerts| A[Alertmanager]
    A -->|webhooks| R[Notification receiver]
    R -->|stdout JSON| L
    P --> F[Grafana]
    K --> F
    T --> F
```

Prometheus pulls metrics from targets; the arrows labeled scrape show the direction of data, not the HTTP request direction. Grafana queries its data sources on demand. The gateway is the instrumented request boundary; vLLM internals are observed through engine metrics rather than application-generated vLLM spans.

## Platform and components

Ubuntu 24.04; Minikube profile `gpu-lab` (Docker driver), Kubernetes v1.35.1; NVIDIA driver 580.196.07; NVIDIA device plugin; one GPU, nominal 8 GiB VRAM. vLLM uses FP16, `--gpu-memory-utilization 0.75`, `--max-model-len 2048`, `--max-num-seqs 16`, eager execution, persistent model cache. The local GPU is also the display GPU.

| Component | Version / role | Service and ports |
|---|---|---|
| vLLM | v0.10.2; inference | `llm-inference:8000` |
| Gateway | 0.2.1; FastAPI / HTTPX / OTel | `inference-gateway:8080` |
| Prometheus | v3.16.0; 5 s scrapes, 15 s rule evaluation | `metrics-server-prometheus:9090` |
| DCGM exporter | 4.4.1-4.6.0-ubuntu22.04; host Docker container | host bridge `:9400` |
| kube-state-metrics | v2.19.0; API object state | `k8s-state-exporter:8080,8081` |
| kubelet | TLS-authenticated resource metrics | node `:10250/metrics/resource` |
| Loki | 3.7.0; logs | `logs-backend:3100` |
| Alloy | v1.22.0; namespace-scoped pod log collection | `log-collector:12345` |
| Tempo | 2.10.10; traces | `traces-backend:3200,4317,4318` |
| OTel Collector | runtime logs report 0.140.1; trace transport | `telemetry-collector:4317,4318,8888,13133` |
| Grafana | 12.4.16; visualization | `monitoring-ui:3000` |
| Alertmanager | v0.35.1; routing, grouping, inhibition | `alert-dispatcher:9093` |
| Notification receiver | 0.1.0; observable local webhook | `notification-receiver:8090` |

## Repository layout

```text
day70-observability-capstone/
  inference/             # vLLM Deployment, Service, PVC
  prometheus/            # scrape configuration, Deployment, storage
  gpu-monitoring/        # host DCGM exporter startup script
  kubernetes-metrics/    # KSM, scoped RBAC, kubelet CA preparation
  logging/               # Loki and Alloy configurations / manifests
  tracing/               # Tempo, OTel Collector, synthetic trace generator
  gateway/               # FastAPI source, Dockerfile, dependencies, manifest
  grafana/               # data sources, dashboard provider, generator, JSON
  alerting/              # rules, tests, Alertmanager, webhook receiver
  load-testing/          # async benchmark and dependencies
  incidents/             # incident evidence (raw logs ignored)
  results/               # local raw experiment outputs (ignored)
  docs/                  # performance-summary.md and Day 70 study notes
  README.md
```

## Reproduce the lab

These instructions describe the implementation order; use the checked-in manifests as the authoritative configuration. Actual host bridge IP, node name, kubelet CA, image tags and StorageClass must match your environment. No previous-day applications are required.

1. Confirm the GPU-enabled Minikube profile, node readiness, NVIDIA device plugin, Docker GPU access and `standard` StorageClass. Select the correct context. Create namespace `day70-observability` if missing. Verify `nvidia.com/gpu` allocatable is at least one; do not evict unrelated workloads.
2. Apply `inference/vllm.yaml`; verify model download, pod readiness and `llm-inference` endpoints. Keep the corrected Service name: `vllm` originally collided with the automatically injected `VLLM_PORT` environment variable.
3. Run `gpu-monitoring/start-dcgm.sh` using Bash on the host. It starts `day70-dcgm-exporter` on the loopback and Minikube host bridge. Configure the actual DCGM bridge address in Prometheus.
4. Apply the kube-state-metrics RBAC and workload manifests in `kubernetes-metrics/`. Run `prepare-kubelet-ca.sh` with the appropriate node/profile and apply the generated serving-CA ConfigMap. Apply Prometheus RBAC. Validate kubelet certificate trust and server name instead of disabling TLS verification.
5. Create the Prometheus rules ConfigMap from `alerting/rules.yaml`, then apply `prometheus/configmap.yaml`, `prometheus/pvc.yaml`, `prometheus/deployment.yaml`. The final configuration references the CA and rules mounts. Targets for components not yet deployed will initially be down.
6. Apply Loki config before `logging/loki.yaml`, then Alloy RBAC, config and `logging/alloy.yaml`. Apply Tempo config before `tracing/tempo.yaml`; apply OTel config before `tracing/otel-collector.yaml`.
7. Build the gateway image inside the Minikube profile with the exact image tag in the gateway manifest (final app version 0.2.1). Apply the gateway manifest. Validate healthy and invalid requests; verify metrics and trace/log correlation.
8. Generate dashboards with `python3 grafana/generate-dashboards.py`. Create `grafana-admin` Secret using the keys expected by the deployment, using secure local input, not a committed value. Apply datasource and provider ConfigMaps, dashboard ConfigMap and Grafana manifest.
9. Apply `alerting/alertmanager-config.yaml` and `alerting/alertmanager-deployment.yaml`; build the local receiver image and apply `alerting/notification-receiver.yaml`. Validate rule syntax and tests. Roll out Prometheus if its mounted configuration changed; confirm all 14 targets.

Representative commands (from capstone root):

```bash
kubectl config current-context
kubectl get nodes
kubectl get pods -n day70-observability
kubectl get storageclass
kubectl get node gpu-lab -o jsonpath='{.status.allocatable.nvidia\.com/gpu}'

kubectl apply -f inference/vllm.yaml
kubectl rollout status deployment/vllm -n day70-observability --timeout=300s
kubectl get endpointslices -n day70-observability -l kubernetes.io/service-name=llm-inference

kubectl create configmap prometheus-rules -n day70-observability \
  --from-file=rules.yaml=alerting/rules.yaml --dry-run=client -o yaml | kubectl apply -f -
python3 grafana/generate-dashboards.py
kubectl create configmap grafana-dashboards -n day70-observability \
  --from-file=grafana/dashboards/ --dry-run=client -o yaml | kubectl apply -f -
minikube -p gpu-lab image build -t day70-notification-receiver:0.1.0 alerting/receiver/
```

`-n` selects the namespace; `-o jsonpath` extracts a field; `-f` reads manifests; `-l` filters labels; `--timeout` bounds rollout waiting; `--from-file` builds ConfigMap data; `--dry-run=client -o yaml` renders without creating; `apply -f -` consumes stdin; `-p` selects Minikube profile and `-t` tags the built image. `kubectl describe pod` and `kubectl logs --previous` are alternatives for startup diagnostics.

## Access the services

Run each port-forward in its own terminal (local loopback by default):

```bash
kubectl -n day70-observability port-forward svc/inference-gateway 8088:8080
kubectl -n day70-observability port-forward svc/llm-inference 8000:8000
kubectl -n day70-observability port-forward svc/metrics-server-prometheus 9090:9090
kubectl -n day70-observability port-forward svc/monitoring-ui 3000:3000
kubectl -n day70-observability port-forward svc/logs-backend 3100:3100
kubectl -n day70-observability port-forward svc/traces-backend 3200:3200
kubectl -n day70-observability port-forward svc/alert-dispatcher 9093:9093
```

`port-forward svc/NAME LOCAL:REMOTE` maps a local port to a backing pod selected by the Service. Restart stale forwards after a pod replacement. Port-forwarding is an administrative convenience, not a production ingress or a test of the Service ClusterIP path.

### Smoke test

```bash
curl -fsS http://127.0.0.1:8088/health
curl -sS -D - -w '\nhttp=%{http_code} elapsed=%{time_total}s\n' \
  http://127.0.0.1:8088/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"Qwen/Qwen2.5-0.5B-Instruct","messages":[{"role":"user","content":"Explain fault recovery."}],"max_tokens":16,"stream":false}'
```

`-f` fails on HTTP errors, `-sS` suppresses progress but shows transfer errors, `-D -` prints headers, `-w` prints HTTP status and elapsed time, `-H` sets the content type, `-d` posts JSON. Inspect `x-request-id`, `x-trace-id`, model usage, and actual HTTP status; `/health` alone is not sufficient.

## Observability and reliability

- **Metrics:** 14 jobs: prometheus, vllm, dcgm, kube-state-metrics, kube-state-metrics-self, kubelet-resource, loki, alloy, tempo, otel-collector, gateway, grafana, alertmanager, notification-receiver. Compare `sum(up)` and `count(up)` (both 14 at validated checkpoint), and inspect target labels individually.
- **Logs:** Alloy discovers namespace pods and forwards stdout/stderr to Loki. Query `{namespace="day70-observability",app="gateway"} | json | status >= 500` in Explore. Search by trace ID; do not promote request IDs to Loki stream labels or Prometheus labels.
- **Traces:** gateway server span, validation span and upstream HTTP span; OTLP HTTP to Collector, OTLP gRPC to Tempo. Grafana Loki derived fields and Tempo traces-to-logs support navigation in both directions. A synthetic three-span trace and real inference correlation were verified.
- **Storage:** Prometheus 7d / 3 GB retention target; Tempo 168h local storage; PVCs for model cache, Prometheus, Loki, Tempo, Grafana, Alertmanager. Loki automatic retention not configured. PVC-backed deployments are not evidence of tested disaster recovery.

Grafana dashboards: (01) Inference Service, (02) GPU Infrastructure, (03) vLLM Inference Engine, (04) Kubernetes Resources, (05) Telemetry Pipeline, (06) Service Reliability and Alerting. 50 provisioned panels total. The service uses a local admin Secret; no anonymous access.

### Representative PromQL

```promql
sum(up)
count(up)
sum(rate(gateway_inference_requests_total{job="gateway",status="200"}[1m]))
histogram_quantile(0.95, sum by (le) (rate(gateway_inference_duration_seconds_bucket{job="gateway"}[5m])))
sum(rate(vllm:generation_tokens_total{job="vllm"}[1m]))
sum(vllm:num_requests_waiting{job="vllm"})
100 * vllm:kv_cache_usage_perc{job="vllm"}
DCGM_FI_DEV_GPU_TEMP{job="dcgm"}
100 * day70:slo_availability:ratio5m
100 * day70:slo_latency:ratio5m
```

`rate` estimates counter increase per second, `sum` aggregates series, `histogram_quantile` estimates a percentile from bucket rates, and `le` preserves cumulative bucket boundaries. Use `increase` for approximate event counts in a range. A missing series or NaN is not an all-clear.

### SLO policy

Availability = successful eligible requests / all eligible requests. Latency = eligible successful requests completed in <=3 s / all eligible requests. Success is 2xx; 429, 499 and 5xx are failures; other 4xx are excluded; other non-2xx responses are failures. Targets: 99.9% and 95% respectively. Lab windows: 5m and 1h, not a verified 30-day SLO. Burn rate = observed bad fraction / allowed bad fraction. No eligible traffic means undefined SLI, not 100%. A handler counter cannot record requests that never reach the gateway; use independent synthetic probes in production.

Eight recording rules and nine operational alert rules cover target loss, availability/latency burn, queue pressure, unavailable replicas, dropped logs, export failures and collector queue pressure. Alertmanager groups by alertname/job/instance, routes critical/warning/default, inhibits matching `ScrapeTargetDown` warning when `InferenceTargetDown` critical fires, and sends resolved webhooks. Local receiver logs JSON and exposes delivery/event counters; it is not a durable incident-management service.

```bash
docker run --rm -v "$PWD/alerting:/work:ro" -w /work \
  --entrypoint /bin/promtool prom/prometheus:v3.16.0 test rules rules-test.yaml
```

`--rm` removes the test container; `-v ...:ro` mounts rules read-only; `-w` sets the working directory; `--entrypoint` selects promtool. Two scenarios (10 assertions) passed in the lab. Rule evaluation health only shows evaluation success, not SLO satisfaction.

## Performance testing

```bash
python3 -m venv load-testing/.venv
source load-testing/.venv/bin/activate
python -m pip install -r load-testing/requirements.txt
nvidia-smi -q -d TEMPERATURE,POWER,PERFORMANCE
# Only if GPU is below the starting limit; stop if temperatures rise.
python load-testing/benchmark.py --concurrency 1 --requests 12 \
  --max-tokens 64 --start-temp 75 --stop-temp 80 --output results/new-baseline.json
```

`-m venv` creates isolation; `source` activates it; `pip -r` installs pinned direct dependencies; NVIDIA SMI `-q -d` queries selected diagnostics. Benchmark flags configure workers, request count, token limit, start/stop temperature and unique JSON output path. Do not repeat the larger runs without checking thermals. The thresholds are lab policy, not certified hardware limits. The guard stops submissions, not in-flight GPU work.

| Concurrency | Successful/planned | Output tok/s | Mean s | P95 s | Start/peak C |
|---:|---:|---:|---:|---:|---:|
| 1 | 12/12 | 90.72 | 0.705 | 0.757 | 68/74 |
| 2 | 24/24 | 150.51 | 0.849 | 0.887 | 68/75 |
| 4 | 48/48 | 308.56 | 0.828 | 0.871 | 68/75 |
| 8 | 96/96 | 556.45 | 0.916 | 0.983 | 71/78 |
| 16 | 192/192 | 999.84 | 1.016 | 1.085 | 71/79 |
| 32 (burst) | 32/32 | 964.42 | 1.603 | 2.097 | 74/79 |
| 4 (extended, aborted) | 12/144 | 309.56 | 0.819 | 0.850 | 73/79 |

C1-C16: 12 requests per worker, C32: 1 request per worker; all use the same 49-token prompt, 64 generated tokens, sampling temperature zero. Closed-loop fixed concurrency. C16 is the best observed burst configuration, not a sustained guarantee. C32 showed two groups of 16 latencies, consistent with the configured scheduler limit, but direct C32 scheduler telemetry was not confirmed. Extended C4 stopped at 78 C policy threshold; final sample 79 C. Monitored clock-event counter deltas were zero in C2/C4/C8/C16/C32/extended C4; C1 lacked paired measurements. See `docs/performance-summary.md` for details.

## Incident and resilience evidence

| ID | Symptom and diagnosis | Recovery / evidence |
|---|---|---|
| INC-001 | vLLM startup conflict due to Service-injected `VLLM_PORT` | Rename Service `llm-inference`; model serves |
| INC-002 | Local port-forward stale | Re-establish forward; backend healthy |
| INC-003 | Kubelet certificate trust / IP name mismatch | Trust serving CA, verify DNS `gpu-lab`, scoped token |
| INC-004 | GPU admission error after reboot | Replacement pod ready; exact race cause not established |
| INC-005 | Invalid `span.set_attribute` call in gateway finally block | Version 0.2.1 splits calls; HTTP 200/400 and metrics validated |
| EXP-001 | Gateway scaled to zero, then restored | Critical firing/resolved webhook; generic warning inhibited |
| EXP-002G | Thermal guard reached configured stop point | 12 submitted succeeded; 132 unsubmitted; partial JSON |
| EXP-003 | Backend selector changed; EndpointSlice empty | Client 502, failure metric and error log; restore selector, endpoint and HTTP 200 |

EXP-003 is a documentation label for the final controlled upstream failure. On December 1, 2026 at 18:13:41 UTC, the gateway returned `{"error":"Upstream connection failure"}`, request ID `363bb9f145354a5cb91425b2b83a39d1`, trace ID `7ebe27fb863ad86e6b7e930df483e980`. Gateway counter snapshot: success 419, failure 1, excluded 0. The structured log recorded status 502, outcome failure, handler latency 1.7 ms. Client observed 8.547 ms. The original endpoint `10.244.0.95:8000` was restored; a 16-token inference returned HTTP 200 in 241.066 ms. The initial selector precheck showed no visible JSON output; restoration was verified by the returned endpoint and successful inference. Trace retrieval for this failed request and contemporaneous Loki ingestion were not separately verified. Recovery request latency is not outage duration or MTTR.

## Known limitations and production extensions

Single node, GPU and replicas; no HA, multi-tenant security or distributed storage; lab-local plaintext telemetry endpoints; no independent external SLI probe, streaming support, gateway authentication, admission control or durable notification deduplication. Collector buffering is in memory. Telemetry outage/retry, restart persistence and disaster recovery were not tested. Rule tests and live webhooks do not prove production availability. A 502 classification was verified, not a 504 timeout. Handler metrics can diverge from client delivery (INC-005). Benchmarks are single-trial, short, repeated-prompt tests; cache effects, GPU clocks and different starting temperatures are confounders. No sustainable throughput or production 99.9% availability established. 416/416 attempted requests is a sample result, not a guarantee; 132 unsubmitted requests were not HTTP failures.

## Git checkpoints

| Commit | Description |
|---|---|
| `b8af9fc` | Inference and infrastructure metrics |
| `00b0ea0` | Centralized logging |
| `62859c2` | Distributed tracing |
| `b936740` | Whitespace correction |
| `662ea3f` | Instrumented gateway |
| `5318752` | Unified dashboards |
| `7d95c6b` | SLOs, alerting and notifications |
| `1659728` | Temperature-aware benchmarking |

## Study material
- [Performance summary](docs/performance-summary.md)
