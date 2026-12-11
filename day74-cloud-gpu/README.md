# Day 74 — Cloud GPU Instances: Provisioning, Capacity Planning & Cost Optimization

> **AI Infrastructure & ML Systems — 220-Day Roadmap**  
> **Phase 5:** Cloud & Infrastructure as Code  
> **Focus:** AWS EC2 GPU instances, Google Cloud GPU VMs, NVIDIA driver/runtime validation, inference capacity, economics, observability, and incident response  
> **Learning assessment:** **50/50 (100%)** across five sections

[![Topic](https://img.shields.io/badge/Day-74%20of%20220-087D84)](#learning-objectives) [![Track](https://img.shields.io/badge/Track-AI%20Infrastructure-102C4C)](#overview) [![Assessment](https://img.shields.io/badge/Knowledge%20checks-50%2F50-success)](#learning-outcome-and-evidence) [![Cloud](https://img.shields.io/badge/Cloud-AWS%20%7C%20GCP-526176)](#cloud-gpu-instance-selection)

## Overview

This module explores **how to choose, provision, validate, monitor, troubleshoot, and economically operate GPU-backed cloud virtual machines for machine learning and LLM inference**. It extends previous work on Linux, Docker, Kubernetes GPU scheduling, vLLM model serving, and observability into cloud infrastructure engineering.

Rather than optimizing solely for the biggest GPU or cheapest hourly rate, the central engineering question is:

> **What is the least expensive, recoverable GPU configuration that satisfies model-memory, throughput, latency, and availability requirements under realistic load?**

The reference serving workload is a small **Qwen2.5-0.5B + vLLM** deployment; larger 7B and 70B models appear in sizing exercises. AWS EC2 is the primary lab target, with a Google Compute Engine comparison.

**Evidence disclaimer:** The 50/50 score represents completed conceptual assessments. The cloud incident scenarios, GPU throughput examples, and cost estimates below are **instructional/hypothetical**, not observed cloud benchmarks, validated service-level objectives (SLOs), or proof that an EC2/GCP GPU was provisioned during this day. Commands are reproducible exercises; their outputs should be collected and attached only after they are executed in your environment.

## Contents

1. [Learning objectives](#learning-objectives)
2. [Architecture](#architecture)
3. [Cloud GPU instance selection](#cloud-gpu-instance-selection)
4. [GPU memory capacity planning](#gpu-memory-capacity-planning)
5. [Prerequisites and safe execution paths](#prerequisites-and-safe-execution-paths)
6. [Lab A: inspect AWS GPU infrastructure](#lab-a-inspect-aws-gpu-infrastructure-read-only)
7. [Lab B: host and container GPU verification](#lab-b-host-and-container-gpu-verification)
8. [Lab C: Google Cloud comparison](#lab-c-google-cloud-comparison)
9. [Lab D: vLLM metrics and GPU telemetry](#lab-d-vllm-metrics-and-gpu-telemetry)
10. [Cloud GPU cost engineering](#cloud-gpu-cost-engineering)
11. [Troubleshooting runbooks](#troubleshooting-runbooks)
12. [Production architecture exercise](#production-architecture-exercise)
13. [Hands-on acceptance checklist](#hands-on-acceptance-checklist)
14. [Interview preparation](#interview-preparation)
15. [Learning outcome and evidence](#learning-outcome-and-evidence)
16. [Reference material and next steps](#reference-material-and-next-steps)

---

## Learning objectives

By the end of Day 74, the expected competencies are:

- **Architecture:** Explain how GPU hardware is exposed to a VM, OS, NVIDIA driver, container runtime, and inference application.
- **Sizing:** Estimate model weight memory and KV cache; assess GPU VRAM headroom for concurrency and context length.
- **Selection:** Compare GPU capacity, compute characteristics, memory bandwidth, interconnects, availability, and cost.
- **Provisioning:** Distinguish instance offering, account quota, actual capacity, and software compatibility.
- **Verification:** Test the GPU separately at the host, Docker, and inference-service layers.
- **Economics:** Calculate billable instance-hours, effective dollars per output token, productive duty cycle, and Spot pricing tradeoffs.
- **Operations:** Diagnose routing imbalance, queue growth, high latency, idle GPU spending, and interrupted Spot capacity.
- **System design:** Defend an SLO-aware inference platform architecture with appropriate redundancy and telemetry.

## Architecture

### 1. Cloud GPU execution path

```mermaid
flowchart TB
    Client[API clients / inference requests] --> LB[Ingress / API gateway / load balancer]
    LB --> App[vLLM / PyTorch inference service]
    subgraph VM[Cloud GPU virtual machine]
        App --> Lib[CUDA-compatible libraries]
        Lib --> Runtime[GPU-enabled container runtime]
        Runtime --> Driver[Linux + NVIDIA driver]
        Driver --> GPU[NVIDIA GPU: compute + VRAM]
        CPU[VM vCPU / RAM / disk / network] -. supports .-> App
    end
    App -. metrics .-> Telemetry[Prometheus / GPU monitoring]
```

**Why each layer matters:** A GPU-backed VM is not automatically a working ML deployment. Model loading may fail despite a healthy device; a container may not see a GPU that is visible on the host; and a correctly configured model can still violate request latency targets when overloaded.

| Layer | Role | Typical failure signal |
| --- | --- | --- |
| Cloud control plane | Creates VM, allocates resources, enforces quotas | `InstanceLimitExceeded`, capacity/authorization errors |
| Guest OS / NVIDIA driver | Makes host GPU available to software | `nvidia-smi` fails on host |
| Docker / NVIDIA Container Toolkit | Exposes GPU inside containers | Host `nvidia-smi` works but `docker --gpus` fails |
| CUDA / PyTorch / vLLM | Executes inference and manages device memory | CUDA errors, OOM, startup failures |
| Application routing / scheduling | Distributes requests, batching, queue management | Uneven load, rising queue, high TTFT |
| Observability / billing | Measures performance and operational cost | Unexplained instance-hours or poor cost per token |

### 2. Local vs. cloud practice

```mermaid
flowchart LR
    A[Choose execution path] --> B[Local NVIDIA Linux host]
    A --> C[Optional cloud GPU VM]
    B --> D[Driver + Docker + vLLM checks]
    C --> E[Quota + zone + image + IAM + network]
    E --> D
    D --> F[Record real metrics and evidence]
    F --> G[Compare SLO compliance and cost]
```

**Cost-conscious default:** Start with read-only AWS/GCP queries and local GPU tests. Provision an actual cloud GPU only if quota, budget, credentials, and a shutdown plan are ready.

## Cloud GPU instance selection

These families illustrate common choices. Confirm present-day regional offerings and hardware specifications before deployment.

| Provider | Example instance/family | Accelerator | Typical consideration |
| --- | --- | --- | --- |
| AWS EC2 | `g6.xlarge` / G6 | NVIDIA L4 | Smaller inference, cost-conscious serving |
| AWS EC2 | G6e | NVIDIA L40S | Larger-memory inference; more throughput potential |
| AWS EC2 | P5 | NVIDIA H100 | Large models, demanding training/inference |
| Google Cloud | `g2-standard-12` / G2 | NVIDIA L4 | General GPU inference |
| Google Cloud | A3 High | NVIDIA H100 | High-performance ML |
| Google Cloud | A4 | NVIDIA B200 | Large-scale AI workloads |

**Reference comparison:** AWS `g6.xlarge` has one L4, 4 vCPUs, and 16 GiB of system RAM. GCP `g2-standard-12` is an L4 offering with 12 vCPUs and 48 GiB system RAM. The L4 has nominal 24 GB GPU memory, though providers may report available/exposed capacity in GiB.

Selection requires **five independent questions**:

1. **Capacity:** Can weights, KV cache, activation/workspace allocations, and safety headroom fit?
2. **Compute:** Can it satisfy prefill and decode latency for realistic prompts?
3. **Bandwidth:** Does autoregressive decoding become constrained by memory movement?
4. **Topology:** Can a multi-GPU model efficiently communicate over the available interconnect?
5. **Economics and supply:** Can the GPU be provisioned within quota, at the required location, and at acceptable cost?

Two GPUs with 24 GB each are **not** automatically a unified 48 GB VRAM pool. Multi-GPU model serving may require supported tensor/pipeline parallelism or offload, with communication overhead.

## GPU memory capacity planning

### Raw model weights

For `P` parameters stored at `b` bits per parameter:

$$
M_{\text{weights}}\;(\text{bytes}) \approx \frac{P\,b}{8}
$$

For a **7B FP16/BF16** model:

$$
7\times10^{9}\times2=14\times10^9\text{ bytes}\approx14\text{ GB}\approx13.04\text{ GiB}
$$

| Model | FP16/BF16 | Ideal 8-bit | Ideal 4-bit |
| --- | ---: | ---: | ---: |
| 0.5B | 1 GB | 0.5 GB | 0.25 GB |
| 7B | 14 GB | 7 GB | 3.5 GB |
| 13B | 26 GB | 13 GB | 6.5 GB |
| 70B | 140 GB | 70 GB | 35 GB |

**Caution:** These are *raw weight* approximations in decimal GB. Real quantization adds scales/metadata, and actual model execution consumes additional memory.

### Total inference memory

$$
M_{\text{total}}\approx M_{\text{weights}} + M_{\text{KV cache}} + M_{\text{activations}} + M_{\text{runtime}}
$$

A model can load successfully with low concurrency yet encounter GPU out-of-memory errors as request count or context length rises.

For standard attention-cache accounting:

$$
M_{\text{KV}} = 2 L H_{\text{KV}} D T B
$$

where `L` is transformer layers, `H_KV` is KV heads, `D` is head dimension, `T` is the **total cached token positions across active requests**, and `B` is bytes per element.

**Worked hypothetical example:** With `L=32`, `H_KV=8`, `D=128`, BF16 (`B=2`), and 4,096 cached tokens/request, KV memory is **0.5 GiB per sequence**, or **4 GiB for eight such sequences**. This does **not** describe the actual KV-head configuration or benchmark of Qwen2.5-0.5B.

**Compute vs. memory:** Model *prefill* often places more emphasis on arithmetic throughput; small-batch token-by-token *decode* can be more sensitive to memory bandwidth. GPU capacity determines whether a workload fits at all.

## Prerequisites and safe execution paths

| Tool or access | Local route | Cloud route |
| --- | --- | --- |
| Linux shell | Required | Required |
| NVIDIA GPU + installed driver | Required for GPU execution | Required on GPU VM |
| Docker + NVIDIA Container Toolkit | Required for container test | Required for container test |
| vLLM running on `127.0.0.1:8000` | Optional for metrics lab | Optional for metrics lab |
| AWS CLI / credentials | Optional for read-only AWS lab | Required for CLI provisioning |
| GCP CLI / credentials | Optional for comparison | Required for GCP CLI workflows |
| Cloud budget + quota + cleanup plan | Not needed for local-only tests | **Required before starting a paid GPU** |

**Security and financial guardrails**

- Never commit AWS credentials, private keys, tokens, account identifiers, or sensitive logs.
- Prefer least-privilege IAM and Session Manager; otherwise restrict SSH ingress to your public IP.
- Do not open a vLLM inference endpoint publicly without appropriate authentication, TLS, and access control.
- Keep storage encrypted; use approved AMIs, images, and compatible drivers.
- A budget alert is **not** a hard spending cap; it cannot guarantee automatic shutdown.
- EC2 `--dry-run` checks request permissions/validation but does **not** reserve GPU capacity.
- Stopping a VM generally ends running compute charges; EBS, static IPs, snapshots, and other retained resources may continue billing.
- Treat every shell variable such as `$AMI_ID` or `$INSTANCE_ID` as a placeholder until verified.

## Lab A: inspect AWS GPU infrastructure (read-only)

The reference region is `us-east-1`. Commands below perform queries or an explicit dry run and should **not start a GPU VM**. AWS CLI execution may still require account access and permission.

### A1. Verify account/profile context

```bash
aws configure list
aws sts get-caller-identity
```

- **Parts:** `aws` = CLI; `configure list` = show configuration sources; `sts get-caller-identity` = resolve the active identity.
- **Purpose:** Check the account context before querying or launching anything.
- **Alternative:** Use `--profile <profile-name>` for a named credential profile.

### A2. Read `g6.xlarge` specifications

```bash
aws ec2 describe-instance-types \
  --instance-types g6.xlarge \
  --region us-east-1 \
  --query 'InstanceTypes[0].[VCpuInfo.DefaultVCpus,MemoryInfo.SizeInMiB,GpuInfo]' \
  --output json
```

- **Parts:** `describe-instance-types` = EC2 hardware catalog; `--instance-types` = target type; `--region` = location; `--query` = select CPU/RAM/GPU fields; `--output json` = structured output.
- **Purpose:** Inspect advertised specifications without allocating a VM.
- **Alternative:** Substitute a compatible `g6e` type for comparison.

### A3. Check which zones offer G6

```bash
aws ec2 describe-instance-type-offerings \
  --location-type availability-zone \
  --filters Name=instance-type,Values=g6.xlarge \
  --region us-east-1 \
  --query 'InstanceTypeOfferings[].Location' \
  --output table
```

- **Parts:** `describe-instance-type-offerings` = catalog of offerings; `--location-type` = zone granularity; `--filters` = select G6; `--query` = choose zone column; `--output table` = readable display.
- **Purpose:** Identify advertised zones; **offered != currently available**.
- **Alternative:** Use `--location-type region` to inspect region-level offering data.

**Separately check the applicable EC2 GPU-family quota** in [AWS Service Quotas](https://console.aws.amazon.com/servicequotas/home/services/ec2/quotas/). Even with sufficient quota, a request can fail because physical capacity is temporarily unavailable.

### A4. Validate an EC2 launch request without launching

Prepare `AMI_ID`, `KEY_NAME`, `SG_ID`, and `SUBNET_ID` with **real identifiers from your account**. Use a compatible GPU AMI and do not echo confidential identifiers into public logs.

```bash
aws ec2 run-instances \
  --image-id "$AMI_ID" \
  --instance-type g6.xlarge \
  --count 1 \
  --key-name "$KEY_NAME" \
  --security-group-ids "$SG_ID" \
  --subnet-id "$SUBNET_ID" \
  --region us-east-1 \
  --dry-run
```

- **Parts:** `run-instances` = request launch; `--image-id` = AMI; `--instance-type` = hardware; `--count` = quantity; `--key-name`, `--security-group-ids`, `--subnet-id` = access/networking; `--dry-run` = validate without launching.
- **Purpose:** Test authorization/request shape while avoiding GPU compute charges.
- **Alternative:** Review the instance launch form in the [EC2 console](https://console.aws.amazon.com/ec2/). A successful dry run may return `DryRunOperation` as an expected error-style response.

> **Optional real deployment:** Select a supported Deep Learning NVIDIA GPU AMI for the chosen GPU, secure networking, pick disk size/encryption, set a spending alert, verify quota and exact regional pricing, and create the VM only when ready. No real VM launch is required to complete the conceptual module.

## Lab B: host and container GPU verification

Execute these on **your GPU-equipped Linux host**, whether local or on an intentionally provisioned EC2 VM.

### B1. Remote connection (cloud route only)

```bash
ssh -i ~/.ssh/day74-key.pem ubuntu@EC2_PUBLIC_IP
```

- **Parts:** `ssh` = secure shell; `-i` = private identity file; `ubuntu@EC2_PUBLIC_IP` = default Ubuntu user and example host placeholder.
- **Purpose:** Open a shell on the remote VM (assuming SSH and security group have been configured).
- **Alternative:** AWS Systems Manager Session Manager, if IAM/agent/connectivity prerequisites are met.

### B2. Host visibility

```bash
nvidia-smi
nvidia-smi -L
```

- **Parts:** `nvidia-smi` = NVIDIA management CLI; `-L` = compact device listing.
- **Purpose:** Verify GPUs are visible to the **host driver**.
- **Alternative:** `nvidia-smi --query-gpu=name,memory.total --format=csv` for a concise CSV report.

The `CUDA Version` field shown in the `nvidia-smi` banner reports driver-supported CUDA capability; it **does not prove** a matching CUDA Toolkit or `nvcc` is installed.

### B3. Verify Docker

```bash
docker version
```

- **Parts:** `docker` = container CLI; `version` = client/daemon version details.
- **Purpose:** Verify the Docker client can communicate with the Docker daemon.
- **Alternative:** `docker info` to view daemon/runtime information.

### B4. Verify GPU access *inside* a container

```bash
docker run --rm --gpus all \
  nvidia/cuda:12.8.1-base-ubuntu22.04 \
  nvidia-smi
```

- **Parts:** `docker run` = create and execute container; `--rm` = remove after completion; `--gpus all` = expose available GPUs; `nvidia/cuda:...` = image tag; final `nvidia-smi` = the command run in the container.
- **Purpose:** Confirm the NVIDIA Container Toolkit and runtime expose the host GPU to containerized software.
- **Alternative:** `--gpus '"device=0"'` for a specific device; select a supported CUDA image tag compatible with the host driver.

**Layer isolation rule:**

```text
host nvidia-smi fails
  -> verify GPU allocation, driver/kernel, and host health
host nvidia-smi works; Docker GPU test fails
  -> verify NVIDIA Container Toolkit and Docker runtime integration
host + container tests work; model fails
  -> inspect CUDA/PyTorch/vLLM compatibility, model memory, and configuration
```

## Lab C: Google Cloud comparison

```bash
gcloud compute machine-types describe g2-standard-12 \
  --zone=us-central1-a
```

- **Parts:** `gcloud` = GCP CLI; `compute machine-types describe` = SKU metadata query; `g2-standard-12` = L4 VM type; `--zone` = requested zone.
- **Purpose:** Examine a GPU VM's machine-type specifications without creating it.
- **Alternative:** `gcloud compute machine-types list` to inspect additional offerings.

GPU availability and quotas must be checked separately. If you deploy, use a supported driver/image combination and limit exposure through firewall rules and IAM.

## Lab D: vLLM metrics and GPU telemetry

### D1. Collect a point-in-time GPU snapshot

```bash
nvidia-smi \
  --query-gpu=timestamp,name,utilization.gpu,memory.used,memory.total \
  --format=csv
```

- **Parts:** `--query-gpu` = select GPU fields; `--format=csv` = machine-readable output.
- **Purpose:** Capture a single GPU activity and VRAM-use observation.
- **Alternative:** `nvidia-smi -l 1` to refresh GPU status once per second.

### D2. Inspect vLLM scheduling / cache gauges

If your vLLM server exposes Prometheus metrics on local port `8000`:

```bash
curl -fsS http://127.0.0.1:8000/metrics | \
  grep -E '^vllm:(num_requests_running|num_requests_waiting|kv_cache_usage_perc)' | \
  head -n 30
```

- **Parts:** `curl -fsS` = fetch HTTP, fail on error, suppress progress, show errors; `grep -E` = match metric names; `head -n 30` = limit display.
- **Purpose:** Inspect request scheduling and KV-cache signals **if supported by the deployed vLLM release**.
- **Alternative:** Inspect `vllm:time_to_first_token_seconds` and `vllm:e2e_request_latency_seconds` metric families; confirm exact names by inspecting raw `/metrics` output for your version.

**Evidence that would make this a stronger portfolio artifact:** Save sanitized, timestamped observations of model revision, workload generator, concurrency, request/output token distributions, GPU memory, throughput, TTFT p50/p95, and queue depth. Do not populate a “Results” table with made-up measurements.

## Cloud GPU cost engineering

### The relevant equations

$$
C_{\mathrm{compute}} = p_h\cdot H
$$

$$
C_{\mathrm{total}} = C_{\mathrm{compute}} + C_{\mathrm{storage}} + C_{\mathrm{network}} + C_{\mathrm{platform}} + C_{\mathrm{other}}
$$

$$
C_{1M\,\mathrm{output\ tokens}} = \frac{p_h\cdot10^6}{T\cdot3600}
$$

where `p_h` is hourly compute price, `H` is billed hours, and `T` is the **sustained productive output rate in tokens/sec** (assuming productive generation throughout billed time).

If an instance produces at active rate `T` for just a fraction `u` of billed time:

$$
C_{1M,\mathrm{effective}} = \frac{p_h\cdot10^6}{T\cdot u\cdot3600}
$$

> Productive duty cycle `u` is **not** the same measurement as the GPU utilization percentage reported by `nvidia-smi`.

### Fixed educational pricing assumptions

The lesson uses the following **historical/reference teaching inputs**, **not a live pricing quote**:

| Assumption | Value |
| --- | ---: |
| AWS `g6.xlarge` compute | $0.8048/hour |
| AWS `g6e.xlarge` compute | $1.8610/hour |
| EBS gp3 | $0.08 per GB-month |
| Assumed Spot discount | 55% |
| Modeled month | 730 hours |

Always confirm current OS-, region-, and purchase-option-specific rates in the [AWS pricing calculator](https://calculator.aws/) before starting paid resources.

### Worked monthly cost examples

| Scenario | Calculation | Modeled compute cost |
| --- | --- | ---: |
| One G6 running 24/7 | `730 × 0.8048` | **$587.50** |
| One G6 running 8h × 22 days | `176 × 0.8048` | **$141.64** |
| Two G6 instances running 24/7 | `2 × 730 × 0.8048` | **$1,175.01** |
| One G6, 176h, hypothetical 55% Spot discount | `176 × 0.8048 × 0.45` | **$63.74** |
| 100 GB EBS storage for one month | `100 × 0.08` | **$8.00 storage** |

The scheduling comparison saves approximately **$445.86/month** in modeled compute costs; this is only appropriate if shutting down outside business hours respects service availability requirements.

### Output token efficiency example

**Illustrative throughput assumptions, not benchmarks:**

| GPU example | Hourly compute | Assumed sustained output | Cost / 1M output tokens |
| --- | ---: | ---: | ---: |
| L4 | $0.8048 | 80 tokens/sec | **$2.79** |
| L40S | $1.8610 | 220 tokens/sec | **$2.35** |

L40S break-even rate relative to the assumed L4 result:

$$
T_{\mathrm{L40S,break\ even}} = 80\cdot \frac{1.8610}{0.8048} \approx185\;\text{tokens/s}
$$

The L40S must sustain **more than ~185 tokens/sec under comparable conditions** to cost less per generated output token, ignoring other overheads. With an L4 active rate of 80 tokens/sec but only 20% productive duty cycle, effective cost rises to approximately **$13.97 per million output tokens**.

**Optimization hierarchy:** SLO compliance → right-size instance/VRAM → remove unnecessary billed hours → improve batching/cache efficiency → consider Spot for recoverable demand → evaluate total costs, including storage and recovery.

### Non-mutating cloud cost audit

Inspect running G6/G6e instances:

```bash
aws ec2 describe-instances \
  --filters Name=instance-state-name,Values=running \
            Name=instance-type,Values=g6.xlarge,g6e.xlarge \
  --region us-east-1 \
  --query 'Reservations[].Instances[].[InstanceId,InstanceType,LaunchTime]' \
  --output table
```

- **Parts:** `describe-instances` = instance inventory; `--filters` = running GPU types; `--region` = location; `--query` = columns; `--output table` = format.
- **Purpose:** Find GPU resources that *may* generate compute charges.
- **Alternative:** Remove the type filter to audit every running EC2 VM.

Inspect a small sample of Spot prices:

```bash
aws ec2 describe-spot-price-history \
  --instance-types g6.xlarge \
  --product-descriptions 'Linux/UNIX' \
  --max-items 5 \
  --region us-east-1 \
  --query 'SpotPriceHistory[].{Zone:AvailabilityZone,Price:SpotPrice,Time:Timestamp}' \
  --output table
```

- **Parts:** `describe-spot-price-history` = Spot price records; `--instance-types` = instance; `--product-descriptions` = OS category; `--max-items` = number of records; `--query` = selected fields.
- **Purpose:** Inspect recent *observed* Spot price records, not availability guarantees.
- **Alternative:** Compare another GPU family/region.

Inspect retained EBS volumes:

```bash
aws ec2 describe-volumes \
  --region us-east-1 \
  --query 'Volumes[].[VolumeId,Size,VolumeType,State]' \
  --output table
```

- **Parts:** `describe-volumes` = storage inventory; `--region` = scope; `--query` = volume metadata; `--output table` = readable form.
- **Purpose:** Find storage that may remain billable after instances stop.
- **Alternative:** Add `--filters Name=status,Values=available` for unattached volumes, then verify ownership before deleting anything.

**Cleanup only after verifying the exact instance identity:**

```bash
# Set INSTANCE_ID to the confirmed ID of your own expendable lab VM.
aws ec2 stop-instances --instance-ids "$INSTANCE_ID" --region us-east-1
```

- **Parts:** `stop-instances` = shutdown request; `--instance-ids` = target; `--region` = location.
- **Purpose:** Stop EBS-backed test compute and generally end its running-instance charges after it stops.
- **Alternative:** Terminate only when permanent deletion is intended and after reviewing EBS retention flags, snapshots, and any shared dependency.

## Troubleshooting runbooks

### Incident A — Inference spend rises despite fewer tokens

**Simulated evidence:** Month A: one G6 × 176h × $0.8048 = **$141.64** for 12M tokens. Month B: two G6 × 730h each = **$1,175.01** for 8M tokens.

- **Symptom:** Monthly compute expense rose **$1,033.37** as token output dropped.
- **Economics:** Compute cost per million tokens increased from **~$11.80** to **~$146.88**.
- **Possible causes:** Minimum replica count changed, autoscaler failed to scale down, increased availability requirement, inactive/duplicated GPUs, or failed traffic routing.
- **Triage:** Compare actual billed instance-hours, desired/minimum replicas, request volume, p95 TTFT, per-GPU output tokens, and incident/change history.
- **Mitigation:** Remove demonstrably unnecessary compute, revise scaling behavior, and document before/after performance. **Do not** terminate capacity without checking the SLO and redundancy requirements.

### Incident B — One GPU idle, the other has a queue

**Simulated evidence:** GPU A has 7% activity and 2 requests/sec; GPU B has 88% activity, 18 requests/sec, and a waiting queue of 18 requests.

- **Symptom:** p95 TTFT = 4.2 seconds against a 1.5-second goal.
- **Initial hypothesis:** Uneven request routing or a per-replica configuration/readiness problem.
- **Investigate:** Connection pinning, load balancing, endpoint readiness, prompt length distribution, request queues, CPU saturation, KV cache, and GPU load.
- **Mitigation:** Correct routing if proven; only add GPUs after comparing balanced capacity against the actual arrival rate.
- **Caution:** GPU utilization of 88% alone is **not proof** of saturation; queues and service rates provide needed context.

### Incident C — Spot reclaim during live inference

```mermaid
flowchart TD
    A[Receive interruption notice] --> B[Mark affected GPU replica unready]
    B --> C[Stop new admissions / drain where feasible]
    C --> D[Redirect clients to healthy capacity]
    D --> E[Provision / warm replacement]
    E --> F[Verify readiness, throughput and latency]
```

- **For recoverable batch workloads:** Save progress with checkpointing and idempotent identifiers; retry incomplete items.
- **For live streaming inference:** Define client retry/restart behavior. Seamless continuation of a partial generation is **not guaranteed**.
- **Architecture implication:** Put baseline capacity on appropriately provisioned On-Demand resources, with optional Spot burst capacity and graceful eviction behavior.

### Fault isolation quick reference

| Observation | First hypothesis | Next evidence |
| --- | --- | --- |
| Host `nvidia-smi` fails | Host driver or missing GPU assignment | Driver, kernel logs, device inventory |
| Host works; container fails | NVIDIA runtime integration | Toolkit/daemon configuration, runtime logs |
| Container works; model OOM | VRAM pressure | Weights, KV cache, max context, concurrency |
| Low GPU, high CPU, poor latency | CPU-bound preprocessing/tokenization | CPU profiles, request breakdown |
| High GPU + growing queue | Effective service capacity shortfall | Arrival vs completion rates, batching, TTFT |
| One GPU idle; another hot | Distribution or readiness issue | Routing policy, per-replica request logs |
| Costs increase; traffic decreases | Excess running instance-hours | Bills, replica counts, idle time |

## Production architecture exercise

**Design prompt:** Deploy a quantized 7B model for an interactive API with 20 requests/sec peak traffic, p95 TTFT ≤ 1.5 seconds, and a 99.9% monthly availability objective. Optimize operational cost without violating reliability.

**Important:** The request rate alone cannot specify the required GPU count. Determine prompt/output lengths, token throughput, service time, concurrency, and benchmark results before sizing baseline/Spot capacity.

```mermaid
flowchart TB
    Users[Authenticated API clients] --> LB[Load balancer / request router]
    LB --> A[AZ A: On-Demand GPU + vLLM]
    LB --> B[AZ B: On-Demand GPU + vLLM]
    LB --> S[Optional Spot burst pool]
    Storage[(Private object storage / model artifacts)] -. versioned model load .-> A
    Storage -. versioned model load .-> B
    Storage -. versioned model load .-> S
    A --> O[GPU + vLLM metrics / logs / SLOs]
    B --> O
    S --> O
    O --> Control[Autoscaling + incident alerts + cost review]
    Control -. capacity changes .-> S
```

**Design rationale:**

- A multi-zone On-Demand baseline removes a single **GPU VM** as the only capacity source; the remaining zone must be able to handle the required failover load.
- Load balancing should route only to ready replicas and avoid persistent imbalance.
- Spot capacity may absorb bursts, but interruption handling and cold-start/model-loading delays must be modeled.
- Private model storage and version identifiers support repeatable deployment.
- Telemetry includes `GPU memory`, `GPU activity`, `queue depth`, `output tokens/sec`, `TTFT p95`, and `cost per 1M output tokens`.
- In a 30-day month, a 99.9% availability target allows **43.2 minutes** of unavailability. On-Demand purchasing alone does not guarantee this SLO.

### Suggested evaluation methodology

1. Fix model ID/revision, dtype/quantization, prompt length distribution, output lengths, vLLM version, and GPU instance type.
2. Test multiple arrival rates/concurrency levels; report throughput, TTFT p50/p95, inter-token latency, error rate, and peak VRAM.
3. Compare single-GPU vs. multi-replica routing; validate no significant imbalance or queue growth.
4. Re-run under controlled fault/Spot scenarios; document client-visible errors and recovery time.
5. Compute full cost (including idle hours, storage, traffic, monitoring, and recovery) per successful request/output token.
6. Select the lowest-cost design that still meets the availability and latency objectives.

## Hands-on acceptance checklist

The checklist intentionally separates **completed learning** from **execution evidence still to be captured**.

- [x] Explain cloud GPU execution and provisioning layers.
- [x] Calculate weight memory, KV cache, and GPU memory headroom.
- [x] Distinguish quota, regional offering, actual capacity, and compatibility.
- [x] Solve example instance-hour, Spot, and cost-per-token calculations.
- [x] Reason through overload, imbalance, and Spot interruption incidents.
- [x] Complete five section assessments: **50/50**.
- [ ] Capture actual `aws ec2 describe-instance-types` output (optional).
- [ ] Capture actual local/cloud `nvidia-smi` host test for this day.
- [ ] Capture actual NVIDIA Docker runtime validation for this day.
- [ ] Record a vLLM model + environment fingerprint and `/metrics` sample for this day.
- [ ] Benchmark a real workload with explicit prompt/output distributions and measured p95 TTFT.
- [ ] Capture real cloud billing data if a GPU instance is intentionally provisioned.
- [ ] Create a reproducible cost/throughput comparison from observed measurements.
- [ ] Document two verified break/fix cases, each with before/after evidence.

**Suggested evidence file naming:** `evidence/host-gpu-YYYYMMDD.txt`, `evidence/docker-gpu-YYYYMMDD.txt`, `evidence/vllm-metrics-YYYYMMDD.txt`, `evidence/benchmark-methodology.md`, and `evidence/incident-01.md` (created only when real evidence exists). Sanitize infrastructure IDs and secrets before publishing.

## Interview preparation

<details>
<summary><strong>Q1. A 7B FP16 model is ~14 GB in weights. Why might it OOM on a 16 GB GPU?</strong></summary>

KV cache, activations, runtime buffers, allocator reservations and fragmentation require additional VRAM. The raw weight estimate is not the serving footprint; test context length and concurrency under load.
</details>

<details>
<summary><strong>Q2. Why can't two 24 GB GPUs automatically host one 40 GB model?</strong></summary>

Their device memories are separate. A compatible serving framework must partition tensors/model computation across GPUs (or use offload/quantization). Communication topology affects performance.
</details>

<details>
<summary><strong>Q3. The EC2 catalog shows G6 in a zone, but launch fails. What would you inspect?</strong></summary>

Account quota, IAM authorization, actual GPU allocation capacity, chosen subnet/zone, AMI compatibility, and the exact EC2 error. An instance offering is not an allocation guarantee.
</details>

<details>
<summary><strong>Q4. `nvidia-smi` works on the host but fails inside Docker. Where is the problem likely located?</strong></summary>

At the NVIDIA Container Toolkit / Docker runtime GPU exposure boundary. Verify toolkit installation, runtime configuration, and image-driver compatibility before changing model code.
</details>

<details>
<summary><strong>Q5. Why can an L40S cost more per hour but less per token than an L4?</strong></summary>

A proportionally larger gain in sustained useful output can outweigh the hourly rate difference. Validate with identical workloads and ensure latency and availability still meet targets.
</details>

<details>
<summary><strong>Q6. The fleet has low average utilization but a long queue on one replica. What should you do?</strong></summary>

Inspect load distribution, connection pinning, replica readiness/configuration, input mix, and per-replica processing capability. Do not scale until balanced capacity is assessed.
</details>

<details>
<summary><strong>Q7. How would you handle Spot for production inference?</strong></summary>

Use appropriately redundant baseline capacity, optional Spot burst replicas, readiness/drain logic, replacement/warmup, and explicit client retry semantics. Prefer recoverable batch jobs when interruption cannot be tolerated.
</details>

<details>
<summary><strong>Q8. What measurements belong in a GPU instance comparison?</strong></summary>

Exact model/software versions, prompt/output distributions, concurrency, successful requests/sec, output tokens/sec, TTFT, inter-token latency, errors, VRAM, instance-hours, and all-in cost. Never compare hourly prices alone.
</details>

## Learning outcome and evidence

| Module | Knowledge-check result |
| --- | ---: |
| Section 1 — Cloud GPU architecture | 10/10 |
| Section 2 — GPU selection and capacity planning | 10/10 |
| Section 3 — Provisioning and verification | 10/10 |
| Section 4 — GPU economics | 10/10 |
| Section 5 — Production troubleshooting/system design | 10/10 |
| **Total** | **50/50 (100%)** |

**What the score demonstrates:** Consistent conceptual understanding and correct numerical reasoning across the five quizzes. **What it does not establish:** Verified cloud provisioning, completed live benchmark, production SLA/SLO attainment, or incident experience from an actual AWS fleet.

### Project organization

```text
day74-cloud-gpu-instances/
├── README.md                             # GitHub landing page (this document)
└── docs/
    ├── Day74_Cloud_GPU_Instances_Study_Notes.pdf
    └── Day74_Cloud_GPU_Instances_Study_Notes.tex
```

Additional `evidence/`, `scripts/`, or `benchmarks/` folders can be added once corresponding experiments have been executed.

### Detailed notes

- [Illustrated study notes — PDF](docs/Day74_Cloud_GPU_Instances_Study_Notes.pdf)
- [Editable diagrams, formulas and notes — LaTeX](docs/Day74_Cloud_GPU_Instances_Study_Notes.tex)

To compile the LaTeX document locally with an appropriate TeX Live installation:

```bash
latexmk -pdf -interaction=nonstopmode docs/Day74_Cloud_GPU_Instances_Study_Notes.tex
```

- **Parts:** `latexmk` = LaTeX build manager; `-pdf` = produce PDF; `-interaction=nonstopmode` = continue compilation while reporting errors.
- **Purpose:** Regenerate the PDF from the editable `.tex` source.
- **Alternative:** `pdflatex` may be used repeatedly, but bibliography/references and TikZ requirements must still be satisfied.

## Reference material and next steps

### Official documentation

- [AWS EC2 accelerated computing instance specifications](https://docs.aws.amazon.com/ec2/latest/instancetypes/ac.html)
- [AWS Service Quotas](https://docs.aws.amazon.com/servicequotas/latest/userguide/intro.html)
- [AWS EC2 pricing](https://aws.amazon.com/ec2/pricing/)
- [AWS EBS pricing](https://aws.amazon.com/ebs/pricing/)
- [AWS Spot interruption notices](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/spot-instance-termination-notices.html)
- [Google Cloud: GPU offerings](https://docs.cloud.google.com/compute/docs/gpus)
- [NVIDIA Container Toolkit — sample workload](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/sample-workload.html)
- [vLLM metrics documentation](https://docs.vllm.ai/en/latest/design/metrics/)

Cloud provider APIs, instance availability, prices, image names, and vLLM metric names can change; verify them against your account and installed versions before running a paid experiment.

### Position in the broader AI Infrastructure roadmap

- **Days 1–35:** Linux, containers, Kubernetes, GPU foundations.
- **Days 36–55:** Production-style inference, Triton/vLLM, batching, and benchmarking.
- **Days 56–70:** Observability, GPU telemetry, logs, SLOs.
- **Days 71–74:** Cloud architecture, networking, compute, and **GPU instances (this module)**.
- **Day 75:** Object storage for models, checkpoints, artifacts and lifecycle policies.
- **Days 76–85:** IAM, VPC/subnets, load balancing, managed Kubernetes, and Terraform.

> **Key takeaway:** Cloud GPU engineering is the combination of *correct sizing, verifiable provisioning, layered troubleshooting, SLO-aware service design, and measurable cost efficiency*. The best GPU is not automatically the fastest or cheapest GPU-hour; it is the system configuration that delivers required useful work reliably and affordably.
