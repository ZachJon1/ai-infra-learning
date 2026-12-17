# Day 78: Local Layer-7 Load-Balancing Lab

This lab supports the 220-day AI Infrastructure roadmap, Day 78 (Load Balancers).

**Scope:** Three *simulated* inference backends, an NGINX reverse proxy, two routing algorithms, a concurrent load generator, and failure/recovery tests. There is **no actual model or GPU** in this lab. The 3× slowdown of backend A is deliberate to make the algorithms easier to compare.

## Architecture

```text
                HTTP client / load tester
                         |
               +---------+---------+
               |                   |
          localhost:8080       localhost:8081
               |                   |
          NGINX round robin   NGINX least_conn
               |                   |
               +--------+----------+
                        |
            +-----------+------------+
            |           |            |
     inference-a    inference-b   inference-c
       delay x3       delay x1      delay x1
      /health and /infer?delay=0.5 (port 8000, private Docker network)
```

## Files

- `compose.yaml`: Three Python containers and NGINX. All host ports bind only to localhost.
- `app.py`: Python standard-library inference simulator with `/health`, `/infer`, and `/v1/models`.
- `nginx.conf`: Port 8080 round robin, port 8081 least connections; passive failure handling and log formatting.
- `load_test.py`: Concurrent HTTP benchmark, backend distribution and latency percentiles; saves JSON.
- `results/`: Local outputs (created by the commands below).

## Prerequisites

Docker Engine and Docker Compose v2, Python 3, curl, unzip. Internet access is required for first-time image pulls.

## Start and inspect

```bash
docker compose config -q
docker compose up -d
docker compose ps
docker compose exec lb nginx -t
curl -sS http://127.0.0.1:8080/health
curl -sS http://127.0.0.1:8081/health
```

`depends_on` and container `healthcheck` ensure the three backends are healthy **at startup**. They are not NGINX's runtime active upstream health checks. NGINX Open Source uses **passive** failure detection in this configuration.

## Compare routing methods

```bash
python3 load_test.py --port 8080 --requests 30 --concurrency 9 --delay 0.5 --output results/round_robin.json
python3 load_test.py --port 8081 --requests 30 --concurrency 9 --delay 0.5 --output results/least_connections.json
```

With server A intentionally 3× slower, round robin tends toward equal backend request counts, while least connections often favors B/C as A accumulates active work. **Exact counts, performance and p95 can vary**; this is not a real GPU benchmark. Both algorithms are NGINX HTTP upstream algorithms; neither should be conflated with AWS ALB's *least outstanding requests*.

## Break/fix incident

```bash
docker compose stop inference-b
python3 load_test.py --port 8080 --requests 18 --concurrency 6 --delay 0.1 --output results/failure_round_robin.json
docker compose logs --tail=40 lb
docker compose start inference-b
docker compose ps
python3 load_test.py --port 8080 --requests 18 --concurrency 6 --delay 0.1 --output results/recovered_round_robin.json
```

Expect NGINX to log backend connection failures and to select other servers for many eligible GET requests. It may briefly retry a failed connection before marking B unavailable. After `fail_timeout=10s`, B can be retried on real traffic and eventually serve again. **NGINX Open Source does not periodically probe `/health`** in this configuration. A `GET /health` through NGINX tests an *assigned backend* and is not a standalone health survey of all backends.

## Security, retry and shutdown notes

- Host ports bind to `127.0.0.1` only. Keep this local teaching demo off public interfaces.
- `proxy_next_upstream` only retries within the semantics and limitations defined by NGINX; in particular, non-idempotent requests (such as `POST`) may not be retried after being sent to an upstream. A real LLM API needs explicit retry/idempotency policy.
- The Docker health checks are not the same as AWS ALB active target health checks.
- `docker compose down` removes the lab containers and its Compose-managed network.

## Cleanup

```bash
docker compose down
```

## Record for GitHub

Include: architecture, setup commands, two benchmark JSON outputs, a before/after failure observation, one NGINX log excerpt (scrub sensitive information), interpretation of round-robin vs least-connections behavior, and a caveat that requests are simulated rather than actual GPU inference.

Official reference: https://nginx.org/en/docs/http/load_balancing.html
