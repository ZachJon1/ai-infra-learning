# Day 73 / 220 — Cloud Compute Instances: Provisioning, Operations & Recovery

> **Learning pathway:** AI Infrastructure & ML Systems · **Phase 5:** Cloud & Infrastructure as Code  
> **Cloud focus:** AWS EC2, with Google Compute Engine terminology  
> **Status:** Core concept + final assessments completed; Section 5 recovery exercises partially completed  
> **Assessment:** **48/50 (96%)** across Sections 1, 2, 3, 4, and 6.

**Artifacts:** [Detailed teaching notes (PDF)](notes/Day73_Teaching_Notes.pdf) · [Editable LaTeX source](notes/Day73_Teaching_Notes.tex) · [Bootstrap script](lab/user-data.sh) · [Local recovery simulation](lab/cache_recovery_sim.sh)

## 1. Why this day matters

Inference APIs, monitoring stacks, GPU workers, and Kubernetes nodes ultimately need reliable compute capacity. A cloud VM is not merely a machine that can be launched: it has an image, architecture, network placement, identity, firewall rules, bootstrap sequence, storage lifecycle, service state, and running costs. In an **AI Infrastructure Engineer** interview, the objective is to explain these trade-offs and troubleshoot a failed model-serving instance from first principles.

### Learning objectives

- Distinguish **VMs**, hypervisors, vCPUs, guest OSs, and Kubernetes Pods.
- Choose general-purpose, CPU-optimized, memory-optimized, storage-optimized, or accelerated hardware based on observed bottlenecks.
- Provision a small Linux instance using an **AMI, instance type, subnet, security group, key pair, and cloud-init user data**.
- Establish SSH using a restricted source CIDR and connect to a private HTTP service using an **SSH tunnel**.
- Explain `reboot` versus `stop/start` versus `terminate`, including **EBS**, **instance store**, public IPv4, and `DeleteOnTermination`.
- Separate EC2 status checks, systemd process status, HTTP health, and model-inference readiness.
- Diagnose failures using evidence and propose a tested, low-risk recovery action.
- Model cost per hour **and** cost per unit of useful inference work.

## 2. Architecture — running an inference service on cloud compute

```mermaid
flowchart TB
  U[Client requests] --> ALB[Health-aware load balancer]
  subgraph VPC[AWS VPC]
    ALB --> A[Private EC2 node · AZ A]
    ALB --> B[Private EC2 node · AZ B]
    A --> IA[Inference application]
    B --> IB[Inference application]
  end
  S3[(S3 · authoritative versioned model artifacts)] --> A
  S3 --> B
  A --> MET[Metrics, logs, alerts]
  B --> MET
  ASG[Auto Scaling Group] -. maintains desired capacity .-> A
  ASG -. maintains desired capacity .-> B
```

**Architecture rationale:** Use private workload instances, controlled access, durable artifact storage, readiness-based traffic admission, redundant capacity where justified, and observability. Private nodes require authorized outbound access or suitable VPC endpoints for required services. This diagram is a **reference design**, not a deployment completed during this lab.

### A VM is not a Pod

```text
Physical cloud host → virtualization → Linux VM → container runtime → application
                                       └→ may serve as a Kubernetes worker node
Kubernetes schedules Pods *onto nodes*; it does not provision a distinct VM per Pod.
```

## 3. Instance selection: match the workload, not the marketing label

| Family / category | Typical fit | AI inference example | Key metric |
|---|---|---|---|
| General purpose | Balanced CPU/RAM | FastAPI gateway, mixed Kubernetes services | CPU, memory, p95 latency |
| Compute optimized | Sustained CPU | Tokenization, image preprocessing | CPU saturation, input queue |
| Memory optimized | Large working set | CPU model hosting, in-memory cache | RSS, swap, OOM |
| Storage optimized | High local I/O | Reconstructible dataset/model scratch cache | IOPS, throughput, latency |
| Accelerated | GPU/AI hardware | vLLM, deep learning inference/training | VRAM, GPU utilization, throughput |

Examples: AWS `m7i`, `c7i`, `r7i`, `g6` and Google Cloud `n2-standard-8`. Family designations and available machines vary across vendors, generations, regions, and dates. **Measure first**, particularly when a seemingly idle GPU is actually waiting on CPU preprocessing.

### Right-sizing worked example

If a service consumes **8 vCPU-equivalents at peak** and the planning target is **65% CPU utilization**:

```text
minimum vCPU capacity = ceil(8 / 0.65) = 13
```

Select an available instance size meeting the requirement (perhaps 16 vCPUs), then verify actual performance. The calculation assumes linear scaling and does not replace workload benchmarking.

### Cost per useful work

```text
cost / million requests = hourly price × 1,000,000 / (requests/sec × 3,600)
Example: $0.25/hour and 500 requests/s → $0.139 per million requests
```

This is a simplified **compute-only** value. Include disks, snapshots, IPv4, outbound data transfer, monitoring, and model warmup/idle capacity for realistic planning. A higher hourly price can still deliver a lower cost/request.

## 4. The EC2 provisioning chain

```mermaid
flowchart LR
  CLI[AWS CLI] --> API[EC2 API]
  API --> AMI[AMI · OS image]
  API --> HW[Instance type]
  API --> NET[VPC + subnet + routing]
  API --> SG[Security group]
  API --> KEY[Key pair]
  API --> EBS[Root EBS]
  AMI --> VM[Linux VM]
  HW --> VM
  NET --> VM
  SG --> VM
  KEY --> VM
  EBS --> VM
  VM --> INIT[cloud-init · systemd]
  INIT --> APP[Loopback-only HTTP service]
```

**Minimum secure access path:** client public IPv4 → Internet → Internet Gateway / route → subnet and NACL → security group TCP 22 from **your-IP/32** → guest `sshd` → correct username and key. A TCP timeout is not the same failure class as `Permission denied (publickey)`.

### Reproducible EC2 launch recipe — optional, billable

**Do not run these steps merely to read the notes.** A new VM, disk and public IPv4 may incur charges. Run only in an AWS account/Region where you have permission, have reviewed your budget, and have confirmed your default VPC/subnet are publicly routable. This is a **reference recipe**, not something this repository executes automatically.

Run from the repository root on your local Linux workstation:

```bash
export AWS_DEFAULT_REGION=us-east-2
LAB_ID="day73-$(date +%s)"
KEY_NAME="${LAB_ID}-key"
SG_NAME="${LAB_ID}-sg"
umask 077

VPC_ID=$(aws ec2 describe-vpcs --filters 'Name=isDefault,Values=true' \
  --query 'Vpcs[0].VpcId' --output text)
SUBNET_ID=$(aws ec2 describe-subnets \
  --filters "Name=vpc-id,Values=$VPC_ID" 'Name=default-for-az,Values=true' \
  --query 'Subnets[0].SubnetId' --output text)
AMI_ID=$(aws ssm get-parameter \
  --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 \
  --query 'Parameter.Value' --output text)
MY_IP=$(curl -4fsS https://checkip.amazonaws.com | tr -d '\n')
```

`AWS_DEFAULT_REGION` selects the AWS Region; `date +%s` gives a unique lab name; `umask 077` limits new-file permissions. `describe-vpcs`/`describe-subnets` discover a default VPC and subnet (`--filters` narrows the search); `ssm get-parameter` resolves the current x86-64 AMI; `curl -4fsS` reads your public IPv4. **Stop if any discovery result is `None` or invalid; verify the selected subnet has an Internet Gateway route.**

```bash
aws ec2 create-key-pair --key-name "$KEY_NAME" --key-type ed25519 \
  --key-format pem --query KeyMaterial --output text > "$KEY_NAME.pem"
chmod 400 "$KEY_NAME.pem"
SG_ID=$(aws ec2 create-security-group --group-name "$SG_NAME" \
  --description 'Day 73 lab SSH' --vpc-id "$VPC_ID" \
  --query GroupId --output text)
aws ec2 authorize-security-group-ingress --group-id "$SG_ID" \
  --protocol tcp --port 22 --cidr "$MY_IP/32"
```

`create-key-pair` creates Ed25519 credentials (`--key-format pem`); `chmod 400` secures the private key; `create-security-group` makes a scoped firewall group; `authorize-security-group-ingress` allows only SSH/TCP 22 from the current source IP (`/32` = one IPv4 address). Do not add inbound 8080; the health service is loopback-only.

```bash
INSTANCE_ID=$(aws ec2 run-instances --image-id "$AMI_ID" \
  --instance-type t3.micro --count 1 --key-name "$KEY_NAME" \
  --security-group-ids "$SG_ID" --subnet-id "$SUBNET_ID" \
  --associate-public-ip-address \
  --metadata-options 'HttpTokens=required,HttpEndpoint=enabled' \
  --user-data file://lab/user-data.sh \
  --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$LAB_ID}]" \
  --query 'Instances[0].InstanceId' --output text)
aws ec2 wait instance-status-ok --instance-ids "$INSTANCE_ID"
PUBLIC_IP=$(aws ec2 describe-instances --instance-ids "$INSTANCE_ID" \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)
```

`run-instances` launches one AMI-based `t3.micro`; `--metadata-options` requires IMDSv2; `--user-data file://...` supplies our improved first-boot setup; `--tag-specifications` makes cleanup easier; `wait instance-status-ok` checks cloud-level health only. Next SSH to `ec2-user@$PUBLIC_IP` with `-i "$KEY_NAME.pem"`, verify the host key through a trusted method, then run `cloud-init status --wait` and `curl -fsS http://127.0.0.1:8080/health.json` inside the guest. Inspect the systemd journal if initialization fails. This setup is a CPU-only HTTP demo, **not a model server**.

**Clean up when finished (locally, after leaving SSH):**

```bash
aws ec2 terminate-instances --instance-ids "$INSTANCE_ID"
aws ec2 wait instance-terminated --instance-ids "$INSTANCE_ID"
aws ec2 delete-security-group --group-id "$SG_ID"
aws ec2 delete-key-pair --key-name "$KEY_NAME"
rm -f "$KEY_NAME.pem"
```

`terminate-instances` ends the VM; `wait instance-terminated` blocks until termination finishes; `delete-security-group` and `delete-key-pair` remove the two associated resources; `rm -f` removes the local private key. Inspect for leftover billable volumes, snapshots, and allocated public IPs afterward. **Never run cleanup against resources you did not deliberately create for this lab.**

### The main observed lab

The transcript supplied for this day supports these outcomes (identifiers/IPs intentionally not reproduced):

| Operation | Observed result | What it proves / doesn't prove |
|---|---|---|
| AWS identity + Region check | CLI worked in `us-east-2` | Credentials and configured scope available |
| Launch Amazon Linux 2023 `t3.micro` | Instance ID returned | EC2 provisioning succeeded |
| EC2 status checks | System, instance and attached EBS `ok` | EC2 infrastructure passed checks, **not** application readiness |
| SSH login | `ec2-user` login succeeded | TCP connectivity and authentication worked |
| cloud-init | `status: done` | Bootstrap finished; inspect individual service and health too |
| `day73-health.service` | `active (running)` | systemd was supervising Python HTTP server |
| Local HTTP test | `{"status":"ok","service":"day73"}` | HTTP endpoint responded before fault injection |
| SSH port forward | `127.0.0.1:18080/health.json` returned same JSON | Private application could be reached through encrypted SSH tunnel |
| Intentional systemd stop | `curl: (7) ... Could not connect to server` | Service unavailable, not evidence of EC2 failure |
| systemd restart | `is-active` printed `active` | **Process recovery only**; no post-restart HTTP result recorded |
| Cleanup | EC2 termination and key/security-group deletion succeeded | Old IP and deleted key cannot SSH back into terminated VM |

**Accuracy note:** The actual `t3.micro` was EBS-backed and **had no instance-store disk**; instance-store cache loss in Incident 3 is a **simulation**. Multi-AZ auto recovery, full S3 rehydration, and live vLLM on EC2 are **design exercises**, not measured deployments.

### Improved bootstrap script

The original lab ran Python as the shared `nobody` account, and systemd emitted a warning. [`lab/user-data.sh`](lab/user-data.sh) demonstrates a dedicated unprivileged `aihealth` service user and a loopback-only health server. It is an **updated example**, not the exact script tested in the original transcript.

The script sets `Restart=on-failure`. An explicit `systemctl stop` is *not* a process failure and does not trigger automatic restart, even with `Restart=always`.

## 5. Command cookbook (brief anatomy and alternatives)

> **Safety:** Do not copy example IDs or issue launch commands without understanding charges. Use read-only inspection first. These are examples for an authenticated CLI in the correct AWS account and Region.

| Command | Command anatomy / purpose | Useful alternative |
|---|---|---|
| `aws sts get-caller-identity` | `aws` CLI, `sts` identity service, `get-caller-identity` returns active principal | `aws configure list` |
| `aws ec2 describe-instances --instance-ids "$INSTANCE_ID"` | `ec2` service, `describe-instances` reads VM metadata, `--instance-ids` selects VM | `--query 'Reservations[].Instances[].State.Name' --output text` |
| `aws ec2 describe-instance-status --instance-ids "$INSTANCE_ID"` | Reads instance/system status checks for the selected ID | EC2 Console status checks |
| `aws ec2 describe-volumes --filters "Name=attachment.instance-id,Values=$INSTANCE_ID"` | Queries EBS volumes; `--filters` restricts attachments to instance | `--volume-ids vol-...` |
| `ssh -i "$KEY_FILE" ec2-user@"$PUBLIC_IP"` | `-i` identity file, default Amazon Linux `ec2-user` account, target address | SSM Session Manager, where configured |
| `ssh -i "$KEY_FILE" -L 18080:127.0.0.1:8080 -N ec2-user@"$PUBLIC_IP"` | `-L` tunnels a **local** port to remote loopback, `-N` runs no remote command | Different local port if occupied |
| `cloud-init status --wait` | Shows cloud-init progress and waits for completion | Inspect `/var/log/cloud-init-output.log` |
| `systemctl is-active day73-health.service` | Reports whether systemd regards unit as active | `systemctl status ... --no-pager` |
| `journalctl -u day73-health.service -n 30 --no-pager` | `-u` filter service, `-n` latest records, `--no-pager` direct display | `journalctl -u ... -b` current boot |
| `ss -lntp` | `-l` listening, `-n` numeric, `-t` TCP, `-p` processes | `lsof -iTCP -sTCP:LISTEN` |
| `curl -fsS http://127.0.0.1:8080/health.json` | `-f` HTTP errors fail, `-sS` quiet with errors | `curl -i ...` includes headers |
| `lsblk -o NAME,SIZE,MODEL,MOUNTPOINTS` | `-o` selects disk ID, size, model, mounts | `findmnt`, `df -hT` |
| `findmnt -M /mnt/model-cache` | `-M` requires exact mountpoint | `findmnt -T /mnt/model-cache` containing filesystem |

For instance-store troubleshooting, do **not** format a disk based only on `nvmeXnY`; both EBS and instance store can appear as NVMe devices. Confirm device model and backing identity.

## 6. Lifecycle and persistence cheatsheet

| Resource | Reboot | EBS-backed stop/start | Terminate |
|---|---|---|---|
| Guest processes / normal RAM | Lost; restart | Lost; restart | Gone |
| EBS files | Preserved | Preserved | Based on `DeleteOnTermination` |
| Local EC2 instance store | Normally preserved | **Lost** | Lost |
| Automatically assigned public IPv4 | Retained normally | Generally new address | Released |
| Primary private IPv4 | Retained | Retained | Released |
| systemd enabled unit definition on EBS | Retained | Retained | Root volume may be deleted |

**Root EBS volumes typically default to `DeleteOnTermination=true`; additional EBS volumes normally default to false, but always inspect actual volume mappings before termination.** A preserved volume is **not** a substitute for backups and access controls.

**Cost rule:** Stopping an EBS-backed instance generally stops EC2 instance compute usage charges; EBS storage, snapshots, some IP allocations, and other services can continue to incur charges.

## 7. Break/fix incident log

### Incident 1 — SSH stopped working after cleanup

- **Observation:** AWS search returned `[]`; private key missing; SSH to former public IP timed out.
- **Confirmed root cause:** Earlier successful instance was intentionally terminated, and both EC2 key pair and local private key were deleted.
- **Correction:** No SSH/network repair was needed. Reprovision a new authorized instance only for a new live lab.
- **Important nuance:** An empty filtered list is consistent with termination; a prior explicit `terminated` state was also recorded. The client public IPv4 is not the EC2 public IPv4.
- **Verified before cleanup:** successful SSH and HTTP response through local SSH tunnel.

### Incident 2 — Application health unavailable

- **Before:** service `active`; local HTTP 200 with expected health JSON.
- **Injection:** `sudo systemctl stop day73-health.service`.
- **Observed:** `curl` returned connection error; journal said `Deactivated successfully`.
- **Root cause:** deliberate administrative stop; `Restart=on-failure` should **not** override manual stop.
- **Recovery:** `systemctl start`; `systemctl is-active` returned `active`.
- **Verification limitation:** **no HTTP request captured after the restart**, so process recovery is confirmed, full application recovery is not.
- **Security follow-up:** systemd warned against `User=nobody`; prefer a dedicated service user.

### Incident 3 — Model cache lost after stop/start (simulated)

- **Scenario:** authoritative 40-GiB model in S3; working cache on EC2 NVMe instance store.
- **Stop/start consequence:** ephemeral instance-store contents are lost, unlike EBS-backed OS/config.
- **Safety-first diagnosis:** `lsblk` for device identity; `findmnt` for mount; `ls` for files; distinguish lost store from an unmounted EBS volume.
- **Correct recovery:** recreate only verified scratch/cache storage, stage artifact download, verify checksum, atomically publish, then start model server and pass readiness tests.


### Incident 4 & 5 — Further practice (not yet executed)

- Unexpected Auto Scaling replacement: determine health check type, replacement event, instance lifecycle, and missing ephemeral model cache.
- Failure after reboot: inspect cloud-init behavior, mount requirements, `systemd` dependencies, model-loading logs, and HTTP/model readiness.

## 8. Local-only recovery practice

[`lab/cache_recovery_sim.sh`](lab/cache_recovery_sim.sh) makes a tiny **text placeholder**, copies it from a simulated durable repository to a cache, replaces the cache directory with an empty directory, then restores and validates the content before publishing it. It **never** formats, partitions, mounts, or contacts AWS.

Run from repository root:

```bash
bash lab/cache_recovery_sim.sh
```

- `bash` runs the script in Bash; `lab/cache_recovery_sim.sh` is the relative script path.
- **Expected:** `RESTORE_OK` plus an isolated temporary path. This is a local simulation, not proof of vLLM readiness.
- **Alternative:** Open the script and run the commands individually for teaching and inspection.

## 9. Readiness gate for a real model server

```mermaid
flowchart TD
  BOOT[VM boots] --> MOUNT{Expected storage mounted?}
  MOUNT -- no --> WAIT[Block model launch, diagnose mount]
  MOUNT -- yes --> CACHE{Artifact verified?}
  CACHE -- no --> RESTORE[Stage, verify, publish model]
  RESTORE --> CACHE
  CACHE -- yes --> START[Start inference engine]
  START --> LIVE{Process/engine live?}
  LIVE -- no --> DEBUG[Inspect logs / dependencies]
  LIVE -- yes --> READY{Representative inference succeeds?}
  READY -- no --> WARM[Continue initialization / diagnose]
  WARM --> READY
  READY -- yes --> TRAFFIC[Admit production traffic]
```

`systemctl is-active` is a **process/unit status** check; HTTP `/health` is an application endpoint; an actual model inference request is a stronger readiness signal. vLLM version-dependent endpoints such as `/health_generate` should be checked against the version you deploy; do not treat every HTTP 200 as proof that the configured model can answer users.


Additional **Incident 2 checks:** 9/9; **Incident 3 conceptual checks through Stage 2:** 4/4. These are **not added** to the 50-question core assessment. Section 5's hands-on sequence was partially completed.

**Corrected misconceptions:** (1) instance-store contents survive an ordinary reboot but not stop/start; (2) default EBS root volumes are generally deleted when the instance is terminated unless configured otherwise.

### Interview elevator pitch

> I provisioned an Amazon Linux EC2 instance using AWS CLI, an AMI, restricted SSH security group, key pair, and cloud-init. I verified the guest bootstrap, exposed a loopback-only health endpoint through an encrypted SSH tunnel, and induced an intentional systemd service outage. I diagnosed the service failure from `curl` and `journalctl`, restarted it, and distinguished verified process recovery from unverified post-restart HTTP readiness. I then cleaned up the cloud resources and analyzed how EBS, instance store, and durable object storage affect model-cache recovery designs.


`cd` enters the notes directory; `xelatex` compiles the editable source; `-interaction=nonstopmode` avoids interactive prompts; `-halt-on-error` exits on a typesetting error. A second compilation resolves table-of-contents links and total page numbers. The accompanying PDF is already built and checked.

## 11. Further learning and references

- [AWS: EC2 instance lifecycle](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-instance-lifecycle.html)
- [AWS: Stop and start EC2 instances](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/Stop_Start.html)
- [AWS: EC2 user data / cloud-init](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/user-data.html)
- [AWS: Keep EBS root volume after termination](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/configure-root-volume-delete-on-termination.html)
- [AWS: Reboot instances](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-instance-reboot.html)
- [vLLM: Online serving endpoints](https://docs.vllm.ai/en/latest/serving/online_serving/)
- [vLLM: Kubernetes deployment, health and readiness](https://docs.vllm.ai/en/stable/deployment/k8s/)

### Summary to retain

A cloud VM is the foundation for an inference workload, not a guarantee that the application is ready. Select compute using measured bottlenecks; provision networks and access under least privilege; distinguish EC2 lifecycle transitions from application process state; store authoritative models durably, cache them safely, and validate readiness before routing traffic. Reboot usually retains EC2 instance store, stop/start does not; EBS survives stop/start but root EBS is usually deleted on termination unless configured otherwise. Incident reports must state what was **measured**, what was only **simulated**, and what remains **unverified**.
