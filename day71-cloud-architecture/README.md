# Day 71 — Cloud architecture fundamentals

**Status:** Architecture design and mathematical simulation; no cloud deployment or production benchmark. The included simulation was executed in the ChatGPT working environment. Execution on the learner's Ubuntu system has not been confirmed.

## Objective

Extend the production-style Kubernetes GPU/ML platform into a portable cloud architecture for LLM serving. Preserve the existing vLLM, Prometheus and Grafana stack and prepare for the Terraform implementation in Days 80–85. Avoid unnecessary paid cloud GPU resources.

## Architecture

```mermaid
flowchart TD
    C[API clients] -->|HTTPS| E[Authenticated gateway / WAF]
    E --> L[Regional load balancer]
    subgraph VPC[Virtual private cloud]
      L --> A[Private AZ-A: CPU and GPU workers]
      L --> B[Private AZ-B: CPU and GPU workers]
      L --> D[Private AZ-C: CPU and GPU workers]
    end
    K[Managed Kubernetes control plane] -. orchestration .-> A
    K -. orchestration .-> B
    K -. orchestration .-> D
    S[Private model store / registry] -. initialization .-> A
    S -. initialization .-> B
    S -. initialization .-> D
    I[Workload identity / KMS] -. authorization .-> A
    I -. authorization .-> B
    I -. authorization .-> D
    A --> O[Prometheus / Grafana / alerts]
    B --> O
    D --> O
```

Logical view, not a provider-specific deployment diagram. DNS resolves the entry endpoint; it is not a forwarding proxy. Managed control plane is outside the inference request path. Backend transport security must be configured as appropriate.

## Requirements and assumptions

| Item | Illustrative value |
|---|---:|
| Off-peak demand | 320 requests/s for 18 hours/day |
| Peak demand | 800 requests/s for 6 hours/day |
| Sustainable throughput per replica | 100 requests/s |
| Target fraction of sustainable throughput | 80% |
| GPUs per replica | 1 |
| Failure domains | 3 zones; tolerate loss of any one |
| Availability target | 99.9% request-based |
| Latency targets | p95 TTFT <= 500 ms; p95 TPOT <= 50 ms/token |
| Effective GPU-hour price | $2 (hypothetical) |

No throughput or latency values above are measured results. Equal replica capacity and ideal traffic distribution are assumed.

## Capacity and cost

`required = ceil(demand / (throughput * target_fraction))`

`per_zone = ceil(required / (zones - tolerated_zone_failures))`

| Period | Replicas per zone | Total | Surviving target capacity | Period cost |
|---|---:|---:|---:|---:|
| Off-peak | 2 | 6 | 320 req/s | $216 |
| Peak | 5 | 15 | 800 req/s | $180 |

- Elastic GPU compute: $396/day; $11,880 per 30 days; $144,540 per 365 days.
- Static peak GPU compute: $720/day; $262,800 per 365 days.
- Modeled savings: $324/day, 45%, or $118,260 per 365 days.
- Elastic without zonal failure reserve: $264/day. Modeled zonal resilience premium: $132/day.

Compute-only estimates exclude CPU nodes, storage, networking, managed services, pre-scaling, commitments and other costs.

## Architecture decisions

| Decision | Rationale / trade-off |
|---|---|
| Managed Kubernetes | Reduces control-plane operations; customer still secures workloads |
| Three availability zones | Balanced placement reduces single-zone capacity loss; no regional DR |
| Separate CPU and GPU pools | Preserve expensive accelerators for suitable workloads |
| Private workers, controlled public entry | Reduce network exposure; maintain authenticated HTTPS access |
| Object storage and approved registry | Version and protect model and container artifacts |
| Workload identity, least privilege and KMS | Limit credential exposure; enforce storage and key authorization |
| Scheduled minimums and reactive scaling | Protect zonal capacity; coordinate node provisioning and drain |
| Prometheus, Grafana and GPU telemetry | Monitor latency, queues, ready replicas by zone and costs |
| Terraform (planned) | Repeatable cloud infrastructure configuration |

## Network plan (AWS-style reference)

VPC: `10.0.0.0/16`. Public subnets: `10.0.1.0/24`, `10.0.2.0/24`, `10.0.3.0/24`. Private subnets: `10.0.11.0/24`, `10.0.12.0/24`, `10.0.13.0/24`. No public IPs for workers. Use controlled outbound access via supported private endpoints or appropriate NAT, and restrict traffic using firewall and pod-network policies. This is not a complete security-group or routing manifest.

## Reproduce locally

Python 3 standard library only. From this directory:

```bash
python3 capacity_planner.py
```

- `python3`: Python interpreter.
- `capacity_planner.py`: local architecture simulation.
- **What it does:** calculates capacity/cost and checks positive and negative failure scenarios.
- Alternative: `python3 -u capacity_planner.py` uses unbuffered output.

```bash
python3 capacity_planner.py > capacity_results.txt
```

- `python3`: interpreter; `capacity_planner.py`: simulation.
- `>`: redirects standard output to the named file (overwrites it).
- `capacity_results.txt`: results destination.
- **What it does:** runs the checks and preserves output while retaining the Python command's exit status.
- Alternative: `python3 capacity_planner.py | tee capacity_results.txt` also displays output; in Bash enable `pipefail` for pipeline error propagation.

## Validation evidence

See `capacity_results.txt` for output from the ChatGPT execution environment. Positive cases: each single-zone failure at both demand levels. Negative cases: peak placement [7,4,4] fails when the largest zone is lost; balanced peak fleet loses target capacity when two zones fail. An expected negative-case FAIL indicates the validator detected a design violation. Assertions run in normal Python mode (do not use `-O`).

## Troubleshooting guide

| Symptom | Investigate |
|---|---|
| Pending GPU pods | Scheduling events, eligible nodes, quotas and provider stock |
| Model access denied | Workload identity, storage policy, KMS |
| External 503 with Ready pods | Service endpoints, target health, health checks and network |
| Queue keeps growing | End-to-end bottleneck, actual throughput and admission control |
| Cost unchanged after HPA scale-down | Billable node allocation and safe consolidation |
| Control plane unavailable | Protect existing data plane; restore reconciliation |

## Limitations and next steps

- Simulation tests capacity arithmetic, not physical redundancy, latency, or achieved availability.
- The reference architecture is not deployed. Actual GPU selection, quota, availability and cost need validation.
- Shared dependencies, security configuration, startup delay, multi-zone routing and model quality require integration testing.
- Next: Days 72–79 cloud components; Days 80–85 Terraform and cloud capstone; Days 86–100 integrated CI/CD work.

Detailed notes: `docs/Day71_Cloud_Architecture_Notes.pdf` and its LaTeX source.
