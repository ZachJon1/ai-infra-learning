<div align="center">
  <img src="assets/hero.svg" alt="AI Infrastructure Day 78: Load Balancing — routing strategies, fault injection, measured recovery" width="100%" />

  <p><strong>Reproducible Layer 7 load-balancing lab</strong> · NGINX · Docker Compose · Python · Reliability engineering</p>
  <p>
    <code>Day 78 / 220</code> &nbsp; <code>Local / no cloud bill</code> &nbsp; <code>6 measured experiments</code> &nbsp; <code>3 backends</code> &nbsp; <code>2 routing algorithms</code>
  </p>
</div>

> [!IMPORTANT]
> **Measured results, not invented benchmarks.** The numbers in this README come from a completed local lab on **December 17, 2026**. They represent a **Python HTTP inference simulator**, not GPU inference, production vLLM, AWS ALB, or Google Cloud Load Balancing. The six historical JSON summaries were transcribed from the original terminal output, and are included under [`results/`](results/PROVENANCE.md).

**The central finding:** In a 30-request baseline, **least connections delivered 8.943 requests/s versus 7.507 requests/s for round robin**—a **19.1% observed throughput increase**. During a separate failed-backend test, however, *every client request still returned success while some requests incurred approximately two extra seconds from failed upstream connection attempts*. **Availability is not the same as low latency.**

---

## Navigation

- [Project at a glance](#project-at-a-glance)
- [Why this matters for AI infrastructure](#why-this-matters-for-ai-infrastructure)
- [Architecture and traffic flow](#architecture-and-traffic-flow)
- [Implementation walkthrough](#implementation-walkthrough)
- [Run the lab](#run-the-lab)
- [Experiment design and metrics](#experiment-design-and-metrics)
- [Baseline: round robin vs least connections](#baseline-round-robin-vs-least-connections)
- [Failure injection: the hidden 504 → 200](#failure-injection-the-hidden-504--200)
- [Recovery and validation](#recovery-and-validation)
- [Health-check, timeout, and retry semantics](#health-check-timeout-and-retry-semantics)
- [Production cloud / GPU architecture](#production-cloud--gpu-architecture)
- [Troubleshooting runbook](#troubleshooting-runbook)
- [Limitations and next experiments](#limitations-and-next-experiments)
- [Interview preparation](#interview-preparation)
- [Repository map and sources](#repository-map-and-sources)

---

## Project at a glance

| Dimension | Implementation / outcome |
|---|---|
| **Goal** | Compare request-routing algorithms; test backend failure and recovery; analyze request-level and upstream-level evidence. |
| **Edge component** | NGINX Open Source (`nginx:stable-alpine` image in Compose). |
| **Routing policies** | **Round robin** on `127.0.0.1:8080`; **least connections** on `127.0.0.1:8081`. |
| **Backend pool** | Three Python 3.12 HTTP containers (`inference-a`, `inference-b`, `inference-c`) listening internally on TCP `8000`. |
| **Controlled heterogeneity** | Backend A sleeps **3× longer** than B/C for the same requested base delay. |
| **Workload generator** | Python standard library `ThreadPoolExecutor`; configurable request count, concurrency, base delay, and output JSON. |
| **Failure mechanism** | Stop Backend B; NGINX observes real-request failures and retries eligible upstream attempts. |
| **Recovery mechanism** | Restart Backend B; verify Docker health and successful routing back to B. |
| **Baseline result** | 30/30 client successes for both algorithms; least connections: **+19.1% observed throughput**. |
| **Failure result** | 18/18 client successes per algorithm, but upstream timeouts raised tail latency. |
| **Security boundary** | Published host ports bind to `127.0.0.1`; backend ports are *not* published to the host. |
| **Date of recorded run** | December 17, 2026. |

### Skills demonstrated

`Reverse proxy` · `Docker networking` · `HTTP upstream routing` · `Concurrency` · `Fault injection` · `Passive health checks` · `Tail latency` · `Failover logging` · `Observability` · `Performance tradeoffs` · `Production reasoning`

### What success looks like

- [x] NGINX configuration passes syntax verification.
- [x] All three containers start and pass Docker health checks.
- [x] Requests through both listeners identify the selected backend.
- [x] Baseline 30-request tests succeed under both policies.
- [x] Stopping one backend does not eliminate client-visible availability in the observed tests.
- [x] NGINX logs expose the *failed attempt* and the *successful retry*.
- [x] Restored Backend B resumes receiving requests.
- [x] Containers and Compose network are cleaned up after testing.

---

## Why this matters for AI infrastructure

An LLM inference service may appear healthy while clients experience very different latencies depending on request placement. For example, requests can differ in **prompt length**, **generation length**, **KV-cache footprint**, **queueing time**, **stream duration**, and **model availability**.

A traditional reverse proxy is excellent at getting requests to an *available* backend, but does not automatically know which GPU has the most *effective serving capacity*. This lab isolates one piece of that problem: how routing decisions and upstream failures change the user-facing outcome.

| Concern | Web-app / proxy view | Additional LLM-serving concern |
|---|---|---|
| Backend health | Can I connect and get a valid HTTP response? | Is the model loaded, ready, and able to admit more work? |
| Load | Active connections or in-flight requests | Waiting sequences, scheduled tokens, compute/memory pressure, KV-cache usage |
| Latency | HTTP request completion time | Time to first token (TTFT), inter-token latency, total generation time |
| Retry | Can another target serve the request? | Could replay duplicate a costly / non-idempotent generation? |
| Scale-out | Add another service replica | GPU availability, model warmup, weight loading, per-AZ capacity |

> **Portfolio interpretation:** The goal is not to claim that NGINX `least_conn` is a GPU-aware scheduler. It is to demonstrate **experimental reasoning**: identify a measurable hypothesis, run a controlled comparison, inject a failure, inspect intermediate errors, and propose an informed production architecture.

---

## Architecture and traffic flow

![Architecture of one NGINX container with two listener ports and three Python simulated inference backends](assets/architecture.svg)

The lab contains **four containers**. The NGINX container owns **two listeners**, but the listeners route to the **same three backend containers** using different selection policies. There are **not** two independent load-balancer containers.

### Request path

```mermaid
sequenceDiagram
    autonumber
    participant Client as Client / load_test.py
    participant LB as NGINX :8080 or :8081
    participant Pool as Upstream selection
    participant Worker as Python backend :8000
    Client->>LB: GET /infer?delay=0.5
    LB->>Pool: Select target by listener's algorithm
    Pool-->>LB: inference-a / b / c
    LB->>Worker: Proxy HTTP request
    Note over Worker: Sleep base_delay × SLOW_FACTOR
    Worker-->>LB: HTTP 200 + backend label
    LB-->>Client: HTTP 200 + X-LB-Algorithm
```

### Why this is a Layer 7 lab

NGINX receives and proxies HTTP requests, emits response headers, and records HTTP status / upstream timing fields. The **routing method is selected by listener port**; this lab does **not** implement separate URL-path routing rules such as `/chat` versus `/embeddings`.

A conceptual comparison:

| L4 transport routing | L7 application routing (this project) |
|---|---|
| Uses transport/network flow attributes (IP, ports, TCP/UDP). | Processes HTTP requests and can route using application attributes. |
| Often applies backend selection to connections/flows. | Can use HTTP-oriented routing and application-level response information. |
| Example AWS product: Network Load Balancer. | Example AWS product: Application Load Balancer. |
| Does not inherently route `/chat` and `/embed` differently. | Can do path- or host-based routing if configured. |

The two published host addresses are **loopback-only**: `127.0.0.1:8080` and `127.0.0.1:8081`. Docker-internal service names resolve within the project's network; their port `8000` is **not** exposed directly to the host.

### APIs exposed by every simulated backend

| Endpoint | Purpose | Example |
|---|---|---|
| `GET /health` | Returns a basic liveness-style JSON response and backend ID. | `{"status":"healthy","backend":"A"}` |
| `GET /infer?delay=0.5` | Waits `delay × SLOW_FACTOR` seconds, then responds with metadata. | A: 1.5 s; B/C: 0.5 s requested delay. |
| `GET /v1/models` | Returns a static simulated model listing. | `simulated-inference-model` |
| Other paths | Return HTTP 404. | Useful for routing/error checks. |

No actual model forward pass occurs. `ThreadingHTTPServer` handles concurrent incoming calls, and `time.sleep()` creates a repeatable explanatory workload—not a realistic representation of GPU execution or vLLM continuous batching.

---

## Implementation walkthrough

### `compose.yaml`: topology and readiness at startup

Four services are defined. These two patterns are particularly important:

```yaml
inference-a:
  image: python:3.12-alpine
  environment:
    BACKEND_NAME: A
    SLOW_FACTOR: "3.0"
  # ... Python server command, bind mount, and healthcheck ...

lb:
  image: nginx:stable-alpine
  ports:
    - "127.0.0.1:8080:8080"
    - "127.0.0.1:8081:8081"
  depends_on:
    inference-a:
      condition: service_healthy
    inference-b:
      condition: service_healthy
    inference-c:
      condition: service_healthy
```

The example excerpt is explanatory; the full deployable definition is in [`compose.yaml`](compose.yaml).

`depends_on: condition: service_healthy` delays **initial startup** of `lb` until each dependency's **Docker container health check** passes. It does **not** continuously reconfigure the NGINX upstream when a backend later becomes unhealthy.

### `nginx.conf`: side-by-side policy comparison

```nginx
# Round robin: NGINX's default HTTP upstream strategy
upstream rr_backends {
    server inference-a:8000 max_fails=1 fail_timeout=10s;
    server inference-b:8000 max_fails=1 fail_timeout=10s;
    server inference-c:8000 max_fails=1 fail_timeout=10s;
}

# Select the upstream with the fewest active upstream connections
upstream lc_backends {
    least_conn;
    server inference-a:8000 max_fails=1 fail_timeout=10s;
    server inference-b:8000 max_fails=1 fail_timeout=10s;
    server inference-c:8000 max_fails=1 fail_timeout=10s;
}
```

A listener on `8080` proxies to `rr_backends`; another on `8081` proxies to `lc_backends`. The lab also sets:

| NGINX directive | Value | Operational meaning |
|---|---|---|
| `worker_processes` | `1` | Single NGINX worker process in this small instructional environment. |
| `max_fails` | `1` | One qualifying failed attempt during the window can mark a peer unavailable. |
| `fail_timeout` | `10s` | Failure-counting window and temporary exclusion interval. |
| `proxy_connect_timeout` | `2s` | Maximum wait for an upstream connection to be established per attempt. |
| `proxy_read_timeout` | `45s` | Maximum inactivity between successive upstream reads, **not** a hard total-generation deadline. |
| `proxy_next_upstream` | `error timeout http_502 http_503 http_504` | Conditions under which an attempt may be moved to another peer, subject to retry restrictions. |
| `proxy_next_upstream_tries` | `3` | Maximum number of upstream connection attempts for one request. |
| `X-LB-Algorithm` | `round-robin` / `least-connections` | Teaching header showing which listener handled the request. |

> [!NOTE]
> This is **NGINX Open Source passive failure detection**, not NGINX Plus active upstream polling. The Docker health checks and NGINX passive failure tracking are **two different mechanisms**. Also, `least_conn` counts active upstream **connections**; AWS ALB *least outstanding requests* is a different algorithm.

### `load_test.py`: what the measurement means

The tester uses `ThreadPoolExecutor` and `urllib.request.urlopen` from the Python standard library. It records each client request's wall-clock latency and successful backend identity. Its JSON summaries include:

```json
{
  "algorithm": "least-connections",
  "requests": 30,
  "concurrency": 9,
  "base_delay_seconds": 0.5,
  "backend_counts": {"A": 6, "B": 12, "C": 12},
  "success_count": 30,
  "error_count": 0,
  "elapsed_wall_seconds": 3.3546,
  "throughput_requests_per_second": 8.943,
  "p50_success_latency_seconds": 0.5054,
  "p95_success_latency_seconds": 1.8427
}
```

This is the **observed** least-connections baseline from the supplied terminal output (not a synthetic example).

The script computes throughput as:

$$
\text{throughput (requests/s)} = \frac{\text{attempted requests}}{\text{elapsed test wall time}}
$$

It computes percentiles using a **nearest-rank** rule on *successful-request latencies only*. For **30 successes**, p95 is the 29th smallest observed latency; for **18 successes**, `ceil(0.95 × 18) = 18`, so the reported **p95 equals the largest measured latency**. This makes the failure/recovery p95 values quite sensitive to one outlier. The script does not collect p99, per-attempt retry counts, GPU telemetry, or statistical confidence intervals.

---

## Run the lab

### Prerequisites

- Linux, macOS, or Windows with a supported Docker Engine / Docker Desktop installation and the **Compose v2** CLI.
- Python **3.10+** (Python 3.12 is used in the backend images) and `curl` on the host.
- Available local TCP ports `8080` and `8081`.
- Network access for the first Docker image pulls.
- No Python third-party packages, GPU, cloud account, or paid services are required.

> [!CAUTION]
> Execute the commands from this project directory. The failure test **intentionally stops a container**; do not run it in a production Compose project. The local lab uses **plain HTTP**, no login, and no production data. Do not expose the listeners on public interfaces without appropriate security controls.

### 1. Validate the deployment configuration

```bash
docker compose config -q
```

**Parts:** `docker` = Docker CLI · `compose` = multi-service command group · `config` = validate/render Compose YAML · `-q` = quiet validation. **Outcome:** no output on successful validation. **Variation:** omit `-q` to inspect the resolved configuration.

### 2. Start four containers

```bash
docker compose up -d
```

**Parts:** `up` = create/start required services · `-d` = detached/background mode. **Outcome:** three simulator backends and NGINX start. **Variation:** omit `-d` to see live container output in the foreground.

### 3. Inspect readiness

```bash
docker compose ps
```

**Parts:** `ps` = list Compose containers, status, health, and port mappings. **Outcome:** backends should eventually display `healthy`, and `lb` should be running. **Variation:** `docker compose ps -a` includes exited containers.

### 4. Test the NGINX syntax

```bash
docker compose exec lb nginx -t
```

**Parts:** `exec` = run a command in a running service · `lb` = NGINX service · `nginx -t` = test syntax and referenced files. **Outcome:** NGINX reports a successful configuration test. **Variation:** `docker compose logs lb` displays NGINX startup errors.

### 5. Confirm the HTTP entry points

```bash
curl -i http://127.0.0.1:8080/health
curl -i http://127.0.0.1:8081/health
```

**Parts:** `curl` = HTTP client · `-i` = include response headers · `127.0.0.1` = host loopback · `8080` / `8081` = RR / LC listeners · `/health` = assigned backend's health endpoint. **Outcome:** HTTP `200`, a JSON `backend` field, `X-Backend`, and `X-LB-Algorithm`. **Variation:** `curl -sS ...` prints the response body without headers.

Example **actually observed** on the round-robin listener:

```http
HTTP/1.1 200 OK
X-Backend: A
X-LB-Algorithm: round-robin

{"status": "healthy", "backend": "A"}
```

**Caveat:** `/health` through NGINX only tests **whichever backend was selected for that request**; one response does not certify the whole pool healthy.

### 6. Establish the baseline

```bash
python3 load_test.py \
  --port 8080 \
  --requests 30 \
  --concurrency 9 \
  --delay 0.5 \
  --output results/round_robin.json

python3 load_test.py \
  --port 8081 \
  --requests 30 \
  --concurrency 9 \
  --delay 0.5 \
  --output results/least_connections.json
```

**Parts:** `python3` = Python interpreter · `load_test.py` = concurrent HTTP generator · `--port` = listener/algorithm selector · `--requests` = number of submitted requests · `--concurrency` = worker-thread limit · `--delay` = backend's requested **base** sleep in seconds · `--output` = JSON summary path · `\` = shell line continuation. **Outcome:** compare algorithms under the *same* workload parameters. **Variation:** use `--concurrency 1` for sequential behavior, then repeat at 3/6/9/15 to see concurrency effects.

> The archived results in this repository reflect **the previous completed run**. Rerunning the commands will overwrite those JSON files with your machine's measurements. Back them up or change the `--output` path if you want to keep both sets.

### 7. Inject one backend failure

```bash
docker compose stop inference-b
```

**Parts:** `stop` = stop the running container without removing its definition · `inference-b` = chosen backend. **Outcome:** Backend B is unavailable to NGINX. **Variation:** `docker compose kill inference-b` models a more abrupt stop.

### 8. Exercise both algorithms in the degraded state

```bash
python3 load_test.py \
  --port 8080 --requests 18 --concurrency 6 --delay 0.1 \
  --output results/failure_round_robin.json

python3 load_test.py \
  --port 8081 --requests 18 --concurrency 6 --delay 0.1 \
  --output results/failure_least_connection.json
```

**Parts:** `--requests 18` = reduced-size fault-injection sample · `--concurrency 6` = six simultaneous clients · `--delay 0.1` = short requests so a ~2-second retry penalty stands out · `--output` = separate evidence files. **Outcome:** measure client success and tail latency while B is stopped. **Variation:** repeat at `--concurrency 1` to investigate the effect of fewer simultaneous attempts on passive detection.

### 9. Inspect the real upstream attempts

```bash
docker compose logs --tail=40 lb
```

**Parts:** `logs` = retrieve stdout/stderr for a Compose service · `--tail=40` = last 40 lines · `lb` = NGINX service. **Outcome:** inspect failed connection attempts, upstream addresses, retries, and final HTTP status. **Variation:** `docker compose logs -f lb` follows new entries; interrupt following with Ctrl+C.

### 10. Restore Backend B

```bash
docker compose start inference-b
```

**Parts:** `start` = restart an existing stopped service container · `inference-b` = target service. **Outcome:** B starts and should regain Docker healthy status. **Variation:** `docker compose restart inference-b` restarts an already-running backend.

```bash
docker compose ps
sleep 11
```

**Parts:** `ps` = inspect current Compose status · `sleep` = pause the shell · `11` = allow longer than the configured 10-second NGINX `fail_timeout` interval to elapse. **Outcome:** confirm B is healthy and provide opportunity for passive recovery during subsequent client traffic. **Variation:** `sleep 15` allows additional time, but neither sleep command performs an active NGINX health probe.

### 11. Verify re-admission after recovery

```bash
python3 load_test.py \
  --port 8080 --requests 18 --concurrency 6 --delay 0.1 \
  --output results/recovered_round_robin.json

python3 load_test.py \
  --port 8081 --requests 18 --concurrency 6 --delay 0.1 \
  --output results/recovered_least_connection.json
```

**Parts:** identical load-generator arguments to Step 8, except each `--output` writes a recovery record. **Outcome:** Backend B should appear again in the `backend_counts` summaries. **Variation:** run a few additional trials to observe how the retry/exclusion window affects initial re-admission.

### 12. Clean up

```bash
docker compose down
```

**Parts:** `down` = stop/remove this project's containers and Compose-managed network. **Outcome:** leaves the source files and saved results intact. **Variation:** `docker compose stop` stops without removing the containers. Avoid `down -v` unless you explicitly want to remove named volumes too.

---

## Experiment design and metrics

There are **three experimental conditions**, each run once under **both** policies. The baseline uses different workload parameters from failure and recovery, so **do not interpret baseline → recovery as a controlled performance change**.

| Condition | Backend B | Requests | Concurrency | Base delay | Comparison objective |
|---|---|---:|---:|---:|---|
| Baseline | Running | 30 | 9 | 0.5 s | Routing distribution and performance without a failure. |
| Failure | Stopped | 18 | 6 | 0.1 s | Success despite internal timeouts and failover. |
| Recovery | Running again | 18 | 6 | 0.1 s | Re-admission and restored latency. |

All experiments use Backend A = **3×** base delay, and B/C = **1×** base delay.

### Definitions: measure the right thing

| Metric | Interpretation | Important caveat |
|---|---|---|
| `backend_counts` | Number of **completed client responses** reporting each backend ID. | Not necessarily the number of initial attempted upstream connections; failed attempts may be retried. |
| `success_count` | Number of requests returning final HTTP `200`. | Cannot alone reveal failed upstream attempts hidden by retries. |
| `error_count` | Number of non-200 client results, including caught errors. | Final client error rate can remain zero during degraded operation. |
| `elapsed_wall_seconds` | Total observed test duration. | Includes workload scheduling and client runtime overhead. |
| `throughput_requests_per_second` | Requests attempted divided by wall time. | Does not measure tokens per second or GPU throughput. |
| `p50_success_latency_seconds` | Median-like latency for successful requests. | Calculated with nearest-rank, not interpolation. |
| `p95_success_latency_seconds` | Tail latency for successful requests. | With 18 successes, this implementation returns the **single worst latency**. |

**Reproducibility warning:** Six experiments, but **only one run per condition/policy**. Hardware details and variance were not recorded. Observed direction and magnitude of differences are valid descriptions of this run, **not statistically proven speedups**.

---

## Baseline: round robin vs least connections

### Where did each request go?

![Measured baseline distribution showing 10-10-10 round-robin requests versus 6-12-12 least-connections requests for A/B/C](assets/baseline-distribution.svg)

| Backend | Round robin | Least connections | Relative interpretation |
|---|---:|---:|---|
| **A** (3× slower) | 10 | **6** | Least connections assigned fewer new requests while its longer requests kept connections occupied. |
| **B** (normal) | 10 | 12 | Accepted a larger share of work. |
| **C** (normal) | 10 | 12 | Accepted a larger share of work. |
| **Total** | **30** | **30** | Both test runs had 30 successful responses and zero client-visible errors. |

### Measured throughput and latency

![Three measured baseline comparisons: throughput 7.507 versus 8.943 req/s, p50 0.862 versus 0.5054 s, p95 1.8892 versus 1.8427 s](assets/baseline-performance.svg)

| Metric | Round robin | Least connections | Observed effect of LC |
|---|---:|---:|---:|
| Successes | 30 / 30 | 30 / 30 | Same success count |
| Errors | 0 | 0 | Same client error count |
| Throughput | **7.507 req/s** | **8.943 req/s** | **+19.1%** |
| p50 latency | 0.8620 s | **0.5054 s** | **−41.4%** |
| p95 latency | 1.8892 s | **1.8427 s** | **−2.5%** |
| Wall time | 3.9965 s | **3.3546 s** | −16.1% |

The throughput change is derived from the submitted values:

$$
\frac{8.943 - 7.507}{7.507} \times 100 \approx 19.1\%.
$$

**Interpretation:** With heterogeneous service times, least connections favored backends B and C and achieved higher throughput and lower median latency in this run. The modest **2.5%** p95 reduction reminds us that the tail can be less responsive than the median. This does **not** justify the statement that least connections always wins, nor is it a test of AWS ALB's `least_outstanding_requests` algorithm.

---

## Failure injection: the hidden 504 → 200

Backend B was deliberately stopped, while NGINX and A/C remained running. Under both policies, all **18 of 18 client-visible requests succeeded** in the observed tests. But the logs revealed internal failures.

![Observed failover: backend B connection attempt times out after about 2.001 seconds, retry succeeds after 0.102 seconds, client ultimately gets 200](assets/failover-timeline.svg)

### A representative trace from the original logs

```text
status=200
upstream=172.22.0.3:8000, 172.22.0.4:8000
upstream_status=504, 200
request_time=2.103
upstream_time=2.001, 0.102
```

This was accompanied by:

```text
upstream server temporarily disabled while connecting to upstream
upstream timed out (110: Operation timed out) while connecting to upstream
```

**How to read the trace:**

1. The proxy attempts to connect to an upstream target (in the supplied incident, the stopped B address).
2. That attempt reaches approximately the **2-second connect timeout**.
3. NGINX records an upstream **504** for the unsuccessful attempt and tries a different target for this eligible GET request.
4. The replacement backend returns **200** in about **0.102 seconds**.
5. The client sees final **HTTP 200**, but total `request_time` is about **2.103 seconds**—far longer than the successful backend's own 0.102-second processing interval.

> [!WARNING]
> If you monitor **only** final client 5xx rates, you may completely miss this incident. Inference production monitoring also needs **per-attempt upstream failures, retry counts, timeout causes, request and token latencies, and queue pressure**.

See the sanitized captured excerpt in [`evidence/nginx-failover-excerpt.log`](evidence/nginx-failover-excerpt.log).

### Degraded-state results

| Metric | Round robin | Least connections |
|---|---:|---:|
| Completed by A | 8 | 5 |
| Completed by B | 0 | 0 |
| Completed by C | 10 | 13 |
| Client successes | **18 / 18** | **18 / 18** |
| Client errors | 0 | 0 |
| Throughput | 5.191 req/s | 6.916 req/s |
| p50 latency | 0.3176 s | 0.1080 s |
| **p95 latency** | **2.3359 s** | **2.5955 s** |

Two important findings coexist:

- The proxy **preserved client-visible request success** by routing eligible requests to available targets after failed attempts.
- Least connections achieved higher *throughput* but actually had **worse observed p95 latency during failure** (2.5955 versus 2.3359 seconds). One performance metric does not describe the whole incident.

Because the failure-state sample contains only **18 successful requests**, its nearest-rank p95 is the **maximum latency** in that run. Treat this especially carefully: one slow upstream timeout can determine the entire reported p95.

---

## Recovery and validation

Once Backend B restarted, Docker reported the container as healthy. Both routing policies again completed requests on Backend B. This is **direct evidence of re-admission**, rather than an assumption based only on container state.

| Metric | Round robin | Least connections |
|---|---:|---:|
| Backend A / B / C completions | 7 / **4** / 7 | 5 / **6** / 7 |
| Client successes | 18 / 18 | 18 / 18 |
| Throughput | 17.666 req/s | 20.022 req/s |
| p50 latency | 0.3042 s | 0.1064 s |
| p95 latency | **0.5954 s** | **0.5758 s** |

![p95 latency before and after Backend B recovery under the same 18-request, 0.1-second workload](assets/failure-recovery-p95.svg)

**Interpretation:** The recovered runs no longer display the ~2-second connection-timeout penalty in their p95 results. These failure/recovery runs are directly comparable by workload configuration: both use 18 requests, concurrency 6, and base delay 0.1 seconds. The 30-request baseline is a separate workload.

### The complete incident lifecycle

```mermaid
stateDiagram-v2
    [*] --> Healthy: A / B / C available
    Healthy --> Degraded: Stop B
    Degraded --> Retry: Request selects unavailable target
    Retry --> Degraded: Eligible attempt goes to A or C
    Degraded --> Recovering: Start B
    Recovering --> Healthy: B receives responses again
    Healthy --> [*]: Compose cleanup
```

**Diagnosis:** observed transient upstream connection timeouts and passive exclusion. **Mitigation:** alternate upstream attempts for eligible requests. **Verification:** final HTTP success, lower recovery p95, and B appearing in `backend_counts`. **Remaining risk:** repeated retries and non-idempotent generation semantics in a real serving API.

---

## Health-check, timeout, and retry semantics

This lab deliberately exposes an important operational distinction:

```mermaid
flowchart LR
    subgraph Compose[Docker Compose startup readiness]
        HC[Container GET /health] --> Ready{Healthy?}
        Ready -->|Yes| Start[Start NGINX lb service]
    end
    subgraph NGINX[NGINX passive upstream failure logic]
        Req[Real client request] --> Attempt[Connect to selected backend]
        Attempt -->|Failure| Exclude[Mark peer temporarily unavailable]
        Exclude --> Retry[Eligible retry elsewhere]
    end
```

| Mechanism | Trigger | What it proves | What it does **not** prove |
|---|---|---|---|
| Docker `healthcheck` | Periodic check **inside each backend container** | The backend's `/health` responded inside its container. | NGINX has route reachability to that peer right now. |
| Compose `service_healthy` | Dependency startup | Dependencies passed health before `lb` started. | Continuous enforcement of runtime upstream health. |
| NGINX `max_fails=1` / `fail_timeout=10s` | Real upstream request failures | A peer may be temporarily excluded after qualifying failures. | Periodic dedicated probing of `/health`. |
| NGINX `proxy_next_upstream` | Eligible failed attempts | Another upstream may handle the same client request. | Guaranteed safe replay for arbitrary inference POSTs. |
| HTTP 200 from `/health` | Successful route to **one** selected peer | That individual request worked. | All backends are available or any GPU is uncongested. |

### Why inference POST retries require more care

Our load test uses **GET** and a side-effect-free sleep simulator. Real inference generally uses **POST**. Replaying a POST after a backend has already begun computing could cause **duplicate generation, duplicated charges, inconsistent side effects, or wasted GPU cycles**. NGINX has explicit constraints on retrying non-idempotent requests once sent to an upstream. An application-level idempotency policy and precise retry budget should be designed before enabling broader retries.

### Why idle timeout differs from total generation time

A proxy's upstream **read timeout** is commonly defined as a maximum interval between network reads—not necessarily the maximum duration of the entire response. A 120-second streaming response can work with a 45-second read timeout if data continues flowing sufficiently frequently; a long silent prefill can still time out. Production testing should record **TTFT, time between streamed chunks, and end-to-end completion time** rather than treating one `latency` number as everything.

---

## Production cloud / GPU architecture

**This section is a future design extension, not something implemented or measured in the local Docker lab.** The goal is to show where Day 78 skills fit into a production-style vLLM deployment.

```mermaid
flowchart TB
    U[Clients / SDKs] -->|HTTPS 443| ALB[Cloud L7 Load Balancer / API Gateway]
    ALB --> Router[Internal inference-aware request router]
    Router -->|model-compatible route| S1[vLLM worker A / GPU]
    Router -->|model-compatible route| S2[vLLM worker B / GPU]
    Router -->|model-compatible route| S3[vLLM worker C / GPU]
    S1 -. queue / KV / TTFT .-> Metrics[Prometheus / inference telemetry]
    S2 -. queue / KV / TTFT .-> Metrics
    S3 -. queue / KV / TTFT .-> Metrics
    Metrics -. capacity signals .-> Router
    Metrics --> Grafana[Dashboards and alerting]
```

### Architecture considerations

1. **Public entry:** use an internet-facing application load balancer for HTTPS, path or host routing, and connection management.
2. **Private backends:** keep serving instances or Kubernetes Pods on private network paths; restrict access by appropriate security groups / firewall rules.
3. **Readiness:** distinguish application **alive**, **model loaded**, and **capacity to accept more work**. Do not restart a serving worker merely because its GPU is busy.
4. **Routing:** a conventional ALB does not natively understand the KV cache. If needed, introduce a service-aware gateway evaluating model compatibility, queue depth, token demand, and stale/healthy telemetry.
5. **Observability:** capture client status, upstream attempt status, retry count, TTFT, p50/p95/p99 request latency, token throughput, queue depth, errors, and GPU memory usage.
6. **Fault tolerance:** provision sufficient surviving capacity for an AZ failure, not merely a healthy load-balancer endpoint.
7. **Costs:** use GPU replicas only when justified by capacity; this repository stays free of cloud/GPU costs.

### AWS, GCP, and Kubernetes terminology

| Requirement | AWS option | Google Cloud option | Kubernetes concept |
|---|---|---|---|
| HTTP-aware edge | Application Load Balancer (ALB) | Application Load Balancer | Ingress / Gateway API backed by a controller |
| Transport-oriented LB | Network Load Balancer (NLB) | Network Load Balancer | `Service` / external LB integration, implementation-dependent |
| Backend grouping | Target group | Backend service / instance or endpoint groups | Service discovery and Endpoints / EndpointSlices |
| Backend health | Target health checks | Backend health checks | Readiness and startup probes, controller integration |
| Routing rules | ALB listener rules | URL maps | `HTTPRoute` / Ingress rules |

**Important:** These are functional analogies, **not** identical resource models. For example, the GCP global external Application Load Balancer frontend does not replicate the AWS ALB public-subnet architecture one-for-one.

### AWS ALB routing is *not* identical to this NGINX lab

AWS ALB's current target-group algorithms include **round robin**, **least outstanding requests**, and **weighted random**. This repository's `least_conn` is based on **active upstream connections**, not ALB outstanding request counts. Neither mechanism, by itself, is a model-aware GPU scheduler.

---

## Troubleshooting runbook

| Symptom | Evidence to collect | Likely classes of cause | Next safe action |
|---|---|---|---|
| `502` / `504` from proxy | Final status, `upstream_status`, upstream address and timing | Backend down, connection timeout, failed target | Confirm backend health and reachability; inspect retry policy. |
| All client responses `200`, but high p95 | Upstream attempts, number of retries, request time | Hidden upstream failure followed by successful fallback | Alert on upstream failures and p95, not only final 5xx. |
| One backend receives fewer requests | Per-backend completed counts, active connections, simulated delay | Least-connections selection favors shorter requests | Check whether the distribution improves *service* performance. |
| Docker says healthy but proxy still times out | Docker `/health`, NGINX logs, service DNS, network | Different health and data paths; DNS or network mismatch | Test the specific proxy→backend path. |
| Backend recovers but is not selected immediately | `fail_timeout`, new attempts, server restart status | Passive re-admission timing | Allow the exclusion interval, send new traffic, inspect logs. |
| Requests fail after heavy generation begins | Proxy timeout, streamed chunk timing, model logs | Long read-idle period or backend exhaustion | Differentiate TTFT, stream gaps, and total duration. |
| All replicas healthy but TTFT increases | Queue depth, KV-cache usage, GPU memory, request mix | Serving capacity saturation | Investigate load and capacity before scaling or changing routing. |

### Five operational questions every incident report should answer

1. **What failed?** Backend, transport connection, model worker, or routing policy?
2. **Who noticed?** Clients, upstream telemetry, health checks, or GPU metrics?
3. **Was the problem availability, latency, or both?** A success rate alone is insufficient.
4. **How was it mitigated?** Retry, drain, capacity restoration, route change, rollback?
5. **How was recovery confirmed?** Service health **and** client-facing SLOs, with relevant backend telemetry.

---

## Limitations and next experiments

These limitations are intentional and documented rather than hidden:

| Current limitation | Improvement for a stronger experiment |
|---|---|
| **One benchmark run per policy** | Run 5–10 paired trials, alternate RR/LC order, and publish medians and confidence intervals. |
| **Synthetic `time.sleep()` workload** | Use real vLLM with a documented small model and real GPU for additional experiments. |
| **Only 18 successful samples in incident tests** | Increase sample size; track p95/p99 with enough observations and use bootstrap uncertainty where appropriate. |
| **Only final client counts in JSON** | Add per-attempt proxy retry counters, 5xx reasons, and upstream distribution metrics. |
| **Only three fixed backend identities** | Explore dynamic worker registration, DNS changes, graceful drain, and model-specific routing. |
| **No request cost model** | Capture prompt/output token lengths, TTFT, tokens/s, queue depth, and KV-cache pressure. |
| **No active upstream probe in NGINX OSS** | Compare with a real cloud LB's active target health checks or an appropriately designed controller. |
| **No TLS / authentication** | Add a separate hardened production-style HTTPS gateway with authentication and reasonable timeouts. |
| **No load-generating reproducibility harness** | Add a versioned test matrix, environment details, and CI validation (no paid GPU required). |

Potential additions to this project:

- **Experiment 2:** heterogeneous request delays and load levels with repeated trials.
- **Experiment 3:** inject intermittent failures, not just a fully stopped backend.
- **Experiment 4:** vary `proxy_connect_timeout` and report final success *versus* retry-amplified p95.
- **Experiment 5:** prototype an inference-aware router based on queue length and model compatibility.
- **Experiment 6:** map the design to Kubernetes Gateway API / cloud load balancer controllers.

> [!NOTE]
> **No claim is made of production readiness, real GPU speedup, statistical significance, or cloud deployment.** The value of this repository is the executable experiment and the engineering interpretation grounded in the collected data.

---

## Interview preparation

<details>
<summary><strong>1. Why did least connections perform better than round robin in the baseline?</strong></summary>

**Model answer:** Backend A had a 3× larger simulated service delay. Round robin assigned 10 requests to each worker, while least connections assigned only 6 to A and 12 each to B and C. That changed the load distribution and coincided with 8.943 versus 7.507 requests/s. This is a single-run observation, not a general claim that least connections always wins.

</details>

<details>
<summary><strong>2. How can a load balancer return HTTP 200 when an upstream backend fails?</strong></summary>

**Model answer:** NGINX can retry eligible requests on another upstream before sending a final response. One actual logged request had `upstream_status=504, 200` and a final `status=200`. The user received success but incurred an additional timeout of roughly two seconds. This is why I would alert on retry and upstream-failure rates as well as final client status.

</details>

<details>
<summary><strong>3. Are Docker health checks equivalent to NGINX active health checks?</strong></summary>

**Model answer:** No. Docker's health check runs inside each container. Compose `service_healthy` gates initial startup of the load balancer. This NGINX Open Source configuration uses `max_fails` and `fail_timeout` to infer problems from real upstream attempts. It does not periodically poll each upstream's `/health` endpoint.

</details>

<details>
<summary><strong>4. Would you switch a real LLM platform to least connections?</strong></summary>

**Model answer:** Not without measuring the request mix and backend state. Connection count does not capture token length, KV-cache usage, queue depth, model compatibility, or stream duration. I would benchmark a conventional baseline first, add per-worker queue and model telemetry, and evaluate an inference-aware routing/admission strategy if needed.

</details>

<details>
<summary><strong>5. Why could p95 during failure be worse even with 100% final success?</strong></summary>

**Model answer:** Success can follow slow retries. In the actual trace, a ~2-second failed upstream connection preceded a ~0.1-second successful one. The client saw 200 but the latency budget had already been consumed. Also, the incident run's p95 equals its maximum sample because it had only 18 successes.

</details>

<details>
<summary><strong>6. What would you change before deploying this design in cloud Kubernetes?</strong></summary>

**Model answer:** I'd add private worker placement, HTTPS and authentication at the edge, active health/readiness integration, traffic restrictions, graceful connection draining, tested timeout/retry budgets, metrics for TTFT/queue/KV-cache pressure, multi-AZ capacity planning, repeated performance trials, and operational rollback and incident procedures.

</details>

### 60-second portfolio walkthrough

> I built a four-container local inference-routing experiment: an NGINX proxy with separate round-robin and least-connections listeners, plus three simulated Python backends. One backend was deliberately three times slower. In a 30-request baseline, least connections assigned only 6 requests to that slow backend, rather than 10 with round robin, and measured throughput was 19.1% higher in that run. I then stopped a backend. Both routing policies completed all 18 client requests, but NGINX logs showed that some requests timed out upstream and were retried—`504, 200` internally—even though clients saw `200`. After restoring the container, it received traffic again and p95 dropped substantially under the comparable failure/recovery workload. The key lesson was that failover can preserve availability while harming tail latency, and that real LLM load balancing needs additional request- and GPU-specific signals. The repository includes the code, diagrams, measured JSON outputs, and a failure-analysis runbook.

---

## Repository map and sources

```text
day78-load-balancing/
├── README.md                         # This illustrated project guide
├── compose.yaml                      # Three backends + one NGINX load balancer
├── nginx.conf                        # RR :8080 / least_conn :8081, passive failover
├── app.py                             # Threaded Python HTTP inference simulator
├── load_test.py                       # Concurrent tester + JSON metrics
├── assets/
│   ├── hero.svg                       # GitHub banner / quick stats
│   ├── architecture.svg               # Data-plane topology
│   ├── baseline-distribution.svg      # Actual per-backend assignments
│   ├── baseline-performance.svg       # Actual throughput/p50/p95
│   ├── failover-timeline.svg          # Internal 504 → successful 200 sequence
│   └── failure-recovery-p95.svg       # Comparable degraded/recovered p95
├── results/
│   ├── PROVENANCE.md                  # Origin/limitations of archived measurements
│   ├── round_robin.json
│   ├── least_connections.json
│   ├── failure_round_robin.json
│   ├── failure_least_connection.json
│   ├── recovered_round_robin.json
│   └── recovered_least_connection.json
├── evidence/
│   └── nginx-failover-excerpt.log     # Selected sanitized incident evidence
├── docs/
│   └── Day78_Lab_Report.md           # Detailed engineering experiment report
└── .gitignore
```

**Data integrity:** All six result summaries were transcribed from the participant's supplied command output; see [`results/PROVENANCE.md`](results/PROVENANCE.md). The evidence log is a selected excerpt, not a full packet capture. The two names ending in `least_connection.json` preserve the historical singular filename used in the original commands.

### Further reading — official documentation

- [NGINX: HTTP load balancing](https://nginx.org/en/docs/http/load_balancing.html)
- [NGINX: upstream module / `least_conn`, `max_fails`, `fail_timeout`](https://nginx.org/en/docs/http/ngx_http_upstream_module.html)
- [NGINX: proxy module / timeouts and `proxy_next_upstream`](https://nginx.org/en/docs/http/ngx_http_proxy_module.html)
- [Docker Compose: startup dependencies and `service_healthy`](https://docs.docker.com/compose/how-tos/startup-order/)
- [AWS: Application Load Balancer target-group routing algorithms](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/edit-target-group-attributes.html)
- [Kubernetes Gateway API](https://gateway-api.sigs.k8s.io/)

**Roadmap position:** Day 78 — Load Balancers; Phase 5, Cloud & Infrastructure as Code. The next planned topic is Day 79: managed Kubernetes (EKS/GKE).

---

<div align="center">
  <strong>Systems lesson:</strong> <em>A successful HTTP response is not proof that the request was served efficiently—or without an upstream failure.</em>
  <p><sub>Educational lab · Evidence recorded 2026-12-17 · No production/cloud/GPU benchmark claimed.</sub></p>
</div>
