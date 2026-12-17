# Day 78 — Load Balancing Lab: Benchmark and Failure Analysis

**Date:** December 17, 2026  
**Track:** AI Infrastructure & ML Systems — Cloud / Infrastructure as Code (Day 78)  
**Scope:** Docker Compose, NGINX Open Source, three simulated inference backends, routing policy comparison, failure injection, and recovery.

## Executive summary

The lab started with a working NGINX reverse proxy and three Python simulated inference backends (A, B, C). Two listeners implemented **round robin on port 8080** and **least connections on port 8081**. Backend A was deliberately configured to be slower than B and C.

In the baseline 30-request, nine-concurrent-client experiment, least connections achieved **8.943 requests/second vs. 7.507 for round robin**, an observed **19.1% throughput improvement**. Both completed 30/30 requests successfully. The difference is consistent with least connections sending fewer requests to the slower Backend A (6 vs. 10).

The fault-injection test stopped Backend B. Both policies still produced 18/18 successful client responses, but NGINX logs showed **upstream connection timeouts and retries**, with internal upstream statuses `504, 200`. Thus **100% final client success did not mean zero failures or good tail latency**: degraded-state p95 response times were 2.3359 seconds (round robin) and 2.5955 seconds (least connections).

After Backend B restarted, Docker showed it healthy and both tests again routed work to B; both policies completed 18/18 requests with p95 latencies under 0.6 seconds. `docker compose down` removed the containers and Compose network.

> This is a local simulation, not a GPU or cloud benchmark. Sample sizes are small and each condition has only one run.

## Topology

```mermaid
flowchart TD
    C[Concurrent clients / load_test.py] --> LB[NGINX load balancer]
    LB -->|Port 8080: round robin| RR[Round-robin upstream]
    LB -->|Port 8081: least connections| LC[Least-connection upstream]
    RR --> A[Inference A: deliberately slower]
    RR --> B[Inference B]
    RR --> D[Inference C]
    LC --> A
    LC --> B
    LC --> D
```

The backend services exposed `GET /health` and a simulated `GET /infer?delay=...` endpoint. NGINX Open Source's upstream availability here used **passive failure observation**: `max_fails=1` and `fail_timeout=10s`, not active polling of the `/health` endpoint by NGINX.

## Environment and validation

- `nginx -t`: syntax and configuration tests successful.
- A local `/health` request through the round-robin listener returned HTTP `200 OK` with `X-Backend: A` and `X-LB-Algorithm: round-robin`.
- Docker Compose showed the three backends healthy after B was restarted.
- NGINX version reported by the HTTP response: `nginx/1.30.9`.

## Baseline experiment

**Workload:** 30 requests, concurrency 9, base delay 0.5 seconds.

| Metric | Round robin (:8080) | Least connections (:8081) |
|---|---:|---:|
| Assignments to A | 10 | 6 |
| Assignments to B | 10 | 12 |
| Assignments to C | 10 | 12 |
| Client successes / attempts | 30/30 | 30/30 |
| Client errors | 0 | 0 |
| Wall time (seconds) | 3.9965 | 3.3546 |
| Throughput (req/s) | 7.507 | 8.943 |
| Successful p50 latency (seconds) | 0.8620 | 0.5054 |
| Successful p95 latency (seconds) | 1.8892 | 1.8427 |

**Derived comparisons (least connections versus round robin):**

- Throughput: **+19.1%**.
- p50 latency: **−41.4%**.
- p95 latency: **−2.5%**.
- The higher throughput and substantially lower median latency are consistent with directing less work to Backend A.
- The small p95 improvement shows that tail-latency gains were more modest than median-latency gains in this specific run.

## Failure-injection experiment

**Action:** `docker compose stop inference-b`.  
**Workload:** 18 requests, concurrency 6, base delay 0.1 seconds.

| Metric | Round robin (:8080) | Least connections (:8081) |
|---|---:|---:|
| Assignments to A | 8 | 5 |
| Assignments to B | 0 | 0 |
| Assignments to C | 10 | 13 |
| Client successes / attempts | 18/18 | 18/18 |
| Client errors | 0 | 0 |
| Wall time (seconds) | 3.4679 | 2.6028 |
| Throughput (req/s) | 5.191 | 6.916 |
| Successful p50 latency (seconds) | 0.3176 | 0.1080 |
| Successful p95 latency (seconds) | 2.3359 | 2.5955 |

**Log evidence:**

```text
upstream server temporarily disabled while connecting to upstream
upstream timed out (110: Operation timed out) while connecting to upstream
status=200 upstream=172.22.0.3:8000, 172.22.0.4:8000 upstream_status=504, 200 request_time=2.103 upstream_time=2.001, 0.102
```

**Interpretation:**

1. NGINX initially attempted a connection to an unavailable backend (the failed `172.22.0.3:8000` address is consistent with Backend B in this experiment).
2. The connection attempt lasted approximately 2 seconds and recorded an internal unsuccessful upstream attempt (`504`).
3. The retry targeted another backend and succeeded (`200`).
4. The final HTTP response to the client was `200`, even though the request first encountered an upstream failure.
5. As a result, a client-only success-rate metric hides some real backend errors; the extra retry latency appears in p95.
6. The worst tail latency was **higher** under least connections (2.5955 s vs. 2.3359 s) despite its higher throughput. A strategy can improve one metric but degrade another in a particular run.

## Recovery experiment

**Action:** `docker compose start inference-b`.  
**Observed state:** Backend B reported `Up ... (healthy)` by Docker Compose.  
**Workload:** 18 requests, concurrency 6, base delay 0.1 seconds.

| Metric | Round robin (:8080) | Least connections (:8081) |
|---|---:|---:|
| Assignments to A | 7 | 5 |
| Assignments to B | 4 | 6 |
| Assignments to C | 7 | 7 |
| Client successes / attempts | 18/18 | 18/18 |
| Client errors | 0 | 0 |
| Wall time (seconds) | 1.0189 | 0.8990 |
| Throughput (req/s) | 17.666 | 20.022 |
| Successful p50 latency (seconds) | 0.3042 | 0.1064 |
| Successful p95 latency (seconds) | 0.5954 | 0.5758 |

**Interpretation:** B receiving 4 and 6 requests (respectively) is direct evidence that it rejoined the routing rotation. The substantial drop in p95 from the failure case is consistent with recovery removing the approximately 2-second upstream connection timeouts.

**Caution:** Compare failure and recovery to one another because they use the same base delay (0.1 seconds). Do **not** directly compare their absolute latency/throughput against the 0.5-second baseline as if the load conditions were identical.

## Reliability lessons

- **Final response success is not the whole story.** Inspect both final HTTP status and each attempted upstream status.
- **Passive checks are reactive.** In NGINX Open Source, failed production requests can be the trigger for excluding a backend; `max_fails`/`fail_timeout` do not implement dedicated periodic health polling.
- **Retry latency can dominate p95.** A single upstream connection timeout may add seconds even if another backend eventually succeeds.
- **Policy differences are workload-dependent.** Least connections favored faster backends in this setup but did not guarantee superior failure-state p95.
- **HTTP inference requires careful retry semantics.** Retrying a non-idempotent generation POST after execution has begun may duplicate inference work or costs.
- **Real LLM traffic needs additional signals.** Request count, queue length, token estimates, model compatibility, KV-cache pressure, GPU memory, and TTFT can matter more than raw TCP connection count.

## Evidence preserved

Reported outputs correspond to:

- `results/round_robin.json`
- `results/least_connections.json`
- `results/failure_round_robin.json`
- `results/failure_least_connection.json` (name as typed in the submitted shell output; verify local filename)
- `results/recovered_round_robin.json`
- `results/recovered_least_connection.json` (name as typed in the submitted shell output; verify local filename)
- `docker compose logs --tail=40 lb` captured during fault injection
- `docker compose ps` showing Backend B healthy after restart
- `docker compose down` showing container and network cleanup

## Limitations and follow-up

1. **Repeatability:** Run at least 5 paired trials per policy, alternate policy order, report medians and variability, and include warmup.
2. **Workload realism:** Test heterogeneous prompt lengths, streaming duration, and concurrency; actual GPUs and vLLM are required for genuine GPU claims.
3. **Failure detection:** Record first failure time, number of attempted failed upstream requests, exclusion window, and recovery behavior.
4. **Observability:** Add metrics for successful retries, upstream connection errors, p50/p95/p99 latency, and error rates.
5. **Safety:** Use a retry policy suitable for idempotent requests; for production inference POSTs, define explicit semantics before retrying.
6. **Portfolio:** Keep reproducible source files, raw benchmark JSON, logged failure evidence, and a short narrated incident walkthrough.

## Five engineering review answers

1. **Distribution:** Round robin sent 10/10/10 requests to A/B/C; least connections sent 6/12/12.
2. **Performance:** Least connections improved observed throughput 19.1%, median latency 41.4%, and p95 latency 2.5% under the baseline simulated workload, likely because it avoided the slow backend more often.
3. **Failure:** When B stopped, both policies succeeded on all 18 client-visible requests, but logs proved some requests experienced internal upstream connection timeouts, followed by successful retries.
4. **Recovery:** Docker indicated B was healthy; the recovery request distribution showed B receiving 4 round-robin and 6 least-connections requests.
5. **GPU-aware routing:** No. Least connections has no native knowledge of KV-cache pressure, waiting-token count, or request complexity. Those require extra telemetry and routing/admission-control logic.

---

*This document reports the observed local simulated benchmark only; no cloud-hosted GPU or real vLLM load test was performed.*
