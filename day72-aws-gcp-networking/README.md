# Day 72 — AWS/GCP Networking for AI Inference

> Phase 5: Cloud & Infrastructure as Code · 220-day AI Infrastructure / ML Systems roadmap  
> **Status:** AWS read-only network discovery completed; production topology **proposed, not deployed**.  
> **Cost posture:** read-only AWS CLI commands; no EC2, NAT gateway, or ALB provisioned for this lab.

## Objectives

1. Explain VPCs, regional vs global network scope, subnets, CIDR, and route selection.
2. Trace internet-bound and VPC-local packet paths through routing, internet gateways, and NAT.
3. Compare AWS security groups (stateful) to subnet network ACLs (stateless) and GCP firewall rules.
4. Assess real AWS configuration and propose a private-backend inference design.
5. Diagnose route, security, port-binding, and health-check failures.

## TL;DR: What we actually verified

Read-only AWS CLI inspection in **`us-east-2` (Ohio)** returned the following. Cloud resource identifiers and account identifiers are intentionally omitted from this public-facing README.

| Observed resource | Verified setting | Meaning |
| --- | --- | --- |
| VPC | `172.31.0.0/16` | One default-style regional AWS VPC |
| Subnet A | `172.31.0.0/20`, `us-east-2a` | Public routing; public IPv4 auto-assignment enabled |
| Subnet B | `172.31.16.0/20`, `us-east-2b` | Public routing; public IPv4 auto-assignment enabled |
| Subnet C | `172.31.32.0/20`, `us-east-2c` | Public routing; public IPv4 auto-assignment enabled |
| Free addresses | `4091` in each `/20` subnet | 4,096 total addresses; AWS reserves five per subnet |
| Main route | `172.31.0.0/16 → local` | East-west traffic stays inside the VPC |
| Default route | `0.0.0.0/0 → Internet Gateway` | Nonlocal IPv4 destinations can use the IGW path |
| Internet Gateway | `available`, attached to the VPC | Required part of public subnet connectivity |
| Default security group | Inbound from itself; all IPv4 outbound | Not open to arbitrary external inbound traffic by default |
| Default NACL | IPv4 allow-all in both directions | Rule 100 permits IPv4; fallback rule 32767 denies otherwise |
| EC2 instances | None returned in `us-east-2` | No instances found in this regional inventory |
| NAT gateways | None returned for inspected VPC | No existing NAT egress in this VPC |

**Important:** A subnet with an IGW default route is *public in routing terms*, but a VM needs public addressing and permitted security rules to communicate directly with internet clients. `MapPublicIpOnLaunch=True` is a subnet default, not proof that any instance is actually running.

## Diagram A — Observed AWS environment

```mermaid
flowchart TB
    Internet((Internet)) <--> IGW[Internet Gateway]
    IGW <--> RT[Main route table<br/>172.31.0.0/16 → local<br/>0.0.0.0/0 → IGW]
    subgraph VPC[Regional VPC — 172.31.0.0/16]
       RT --> A[Public subnet A<br/>172.31.0.0/20<br/>us-east-2a]
       RT --> B[Public subnet B<br/>172.31.16.0/20<br/>us-east-2b]
       RT --> C[Public subnet C<br/>172.31.32.0/20<br/>us-east-2c]
    end
```

These arrows describe **routing associations**, not evidence that EC2 instances are present. Three existing subnets implicitly use the main table, based on the reported route-table associations.

## Diagram B — Proposed AI-inference topology (not deployed)

```mermaid
flowchart TB
    Client[Authorized API client] -->|HTTPS TCP 443| ALB[Public Application Load Balancer]
    subgraph VPC[Existing AWS VPC 172.31.0.0/16]
      subgraph Public[Existing public subnets in at least two AZs]
        ALB
        NAT[Optional paid NAT egress service]
      end
      subgraph Private[Proposed private subnets]
        A[172.31.48.0/24 — us-east-2a<br/>Private GPU / vLLM]
        B[172.31.49.0/24 — us-east-2b<br/>Future GPU capacity]
      end
      ALB -->|TCP 8000; backend SG allows ALB SG only| A
      ALB -->|TCP 8000; backend SG allows ALB SG only| B
      A -. optional outbound HTTPS .-> NAT
      B -. optional outbound HTTPS .-> NAT
    end
    NAT -. via IGW .-> Internet((Internet))
```

**Crucial design step:** New AWS subnets inherit their VPC's **main** route table unless explicitly associated with another route table. In this VPC, the main table has `0.0.0.0/0 → IGW`. Thus, the two new private subnets would require an **explicit custom private route table**. A *local-only* route table deliberately provides no general internet egress; add controlled egress later only if justified.

## Concept summary

### AWS vs GCP

| Concept | AWS | Google Cloud |
| --- | --- | --- |
| VPC scope | Regional | Global |
| Subnet scope | Single Availability Zone | Regional |
| Internet access | Internet Gateway + eligible addressing / routes | Default-internet-gateway route + eligible addressing |
| Outbound NAT | Public NAT gateway can be a private subnet's route target | Public Cloud NAT uses a default-IGW route; Cloud Router manages configuration, not packet forwarding |
| Primary firewall | Stateful security groups + stateless subnet NACLs | Stateful VPC firewall rules/policies, with allow and deny |
| Rule priority | SGs: no numbered deny; NACLs: lowest matching rule first | Lower numerical priority wins; deny wins for equal-priority conflicting VPC rules |

### CIDR quick reference

- IPv4 address count for `/p`: `2^(32-p)` total.
- `/16` contains 65,536 IPv4 addresses; `/20` contains 4,096; `/24` contains 256.
- AWS ordinarily reserves five IPv4 addresses per subnet, so a `/20` offers 4,091 usable addresses.
- The route `172.31.0.0/16 → local` is more specific than `0.0.0.0/0 → IGW`, so traffic for a `172.31.x.x` destination remains in the VPC.

### NAT does not mean publicly reachable

1. A private GPU instance sends an outbound HTTPS request.
2. The private subnet's appropriate egress route directs that packet toward NAT (AWS example).
3. NAT translates the source and remembers the mapping.
4. The internet response returns through that mapping.
5. NAT alone does not permit arbitrary inbound sessions, replace firewall policy, or supply API authentication.

### Firewall design for an inference service

| Resource | Desired ingress | Desired egress |
| --- | --- | --- |
| Public ALB SG | TCP 443 from appropriate clients | TCP 8000 to GPU SG |
| Private GPU SG | TCP 8000 from ALB SG only | Necessary outbound HTTPS, DNS, metrics/control-plane traffic |
| Custom subnet NACL (only if needed) | Allow backend and return paths as required | Allow response ephemeral ports and needed egress |
| Application | Authenticate, authorize, rate-limit and log calls | Download models via approved endpoints |

## AWS CLI: read-only reproducible lab

> **Prerequisites:** AWS CLI authenticated (`aws login` if available in your CLI setup); permission to use EC2 read APIs. AWS login browser errors do not necessarily mean authentication failed: verify with a read-only API call. Restrictive Service Control Policies (SCPs) can deny operations in particular regions. We observed an explicit SCP deny when querying `us-east-1`, while `us-east-2` networking reads succeeded.
>
> **Publishing safety:** Substitute real IDs only in your local shell. Avoid committing account IDs, access credentials, `~/.aws` files, or screenshots showing account details.

### 1. Set region

```bash
aws configure set region us-east-2
```
- `aws`: AWS CLI.
- `configure set`: write a local CLI configuration value.
- `region us-east-2`: choose Ohio as the profile's default region.
- **What it does:** sets the region for commands that do not explicitly override it.
- **Alternative:** pass `--region us-east-2` per command; this leaves the default unchanged.

### 2. Discover VPCs

```bash
aws ec2 describe-vpcs --region us-east-2 --output table
```
- `ec2 describe-vpcs`: read visible VPC metadata.
- `--region`: choose regional scope.
- `--output table`: tabular formatting.
- **What it does:** identifies actual VPCs before filtering other commands.
- **Alternative:** `--output json` for all fields.

### 3. Inspect subnets, addressing, and availability zones

```bash
aws ec2 describe-subnets \
  --filters "Name=vpc-id,Values=VPC_ID" \
  --region us-east-2 \
  --query 'Subnets[*].{AZ:AvailabilityZone,CIDR:CidrBlock,AutoPublicIP:MapPublicIpOnLaunch,AvailableIPs:AvailableIpAddressCount}' \
  --output table
```
- `describe-subnets`: read subnet attributes.
- `--filters`: limit results to `VPC_ID`.
- `--region`: scope the API request.
- `--query`: select zone, CIDR, automatic public-IP flag, and remaining addresses.
- `--output table`: readable tabular output; `\` joins shell lines.
- **What it does:** reconstructs subnet inventory and IP assignment defaults.
- **Alternative:** omit `--query` to see the full JSON response.

### 4. Inspect route tables

```bash
aws ec2 describe-route-tables \
  --filters "Name=vpc-id,Values=VPC_ID" \
  --region us-east-2 \
  --output json
```
- `describe-route-tables`: return routes and associations.
- `--filters`: select the VPC.
- `--region`: choose Ohio.
- `--output json`: show nested associations and targets.
- **What it does:** reveals whether subnet traffic uses `local`, an IGW, NAT, or another next hop.
- **Alternative:** add `--query 'RouteTables[*].Routes'` for a smaller response.

### 5. Inspect security group rules

```bash
aws ec2 describe-security-group-rules \
  --filters "Name=group-id,Values=SG_ID" \
  --region us-east-2 \
  --output table
```
- `describe-security-group-rules`: list individual SG rules.
- `--filters`: select `SG_ID` rather than a fabricated example ID.
- `--region`: choose Ohio.
- `--output table`: printable view.
- **What it does:** exposes direction (`IsEgress`), protocol, ports, and authorized peers.
- **Alternative:** `aws ec2 describe-security-groups --region us-east-2` discovers group IDs first.

### 6. Inspect subnet NACLs

```bash
aws ec2 describe-network-acls \
  --filters "Name=vpc-id,Values=VPC_ID" \
  --region us-east-2 \
  --output json
```
- `describe-network-acls`: list NACLs and entries.
- `--filters`: constrain to the chosen VPC.
- `--region`: choose Ohio.
- `--output json`: preserve nested rule/association fields.
- **What it does:** shows stateless allow/deny rules and subnet associations.
- **Alternative:** filter by `association.subnet-id` for one actual subnet.

### 7. Verify internet gateway attachment

```bash
aws ec2 describe-internet-gateways \
  --filters "Name=attachment.vpc-id,Values=VPC_ID" \
  --region us-east-2 --output table
```
- `describe-internet-gateways`: read IGW metadata.
- `--filters`: select gateways attached to the VPC.
- `--region`, `--output`: scope and format.
- **What it does:** confirms which IGW is attached and its state.
- **Alternative:** omit filters to list the region's gateways.

### 8. Check running-resource inventory

```bash
aws ec2 describe-instances --region us-east-2 \
  --query 'length(Reservations[].Instances[])' --output text
aws ec2 describe-nat-gateways \
  --filter "Name=vpc-id,Values=VPC_ID" --region us-east-2 \
  --query 'length(NatGateways[])' --output text
```
- `describe-instances`: read instances in the requested region.
- `describe-nat-gateways`: read NAT gateways filtered to the VPC.
- `--query length(...)`: count array entries rather than print blank tables.
- `--output text`: print the count; `--filter`: select one VPC; `--region`: choose Ohio.
- **What it does:** confirms the resource inventory without creating resources.
- **Alternative:** omit `--query` to inspect the instance/NAT metadata.

### 9. Local socket diagnosis

```bash
ss -lntp | grep ':8000'
```
- `ss`: Linux socket inspector.
- `-l`: listeners; `-n`: numeric; `-t`: TCP; `-p`: owning processes where permitted.
- `|`: pipe; `grep ':8000'`: select port 8000.
- **What it does:** checks for a local port-8000 listener, not the health of AWS networking itself.
- **Alternative:** `ss -lnt` displays every local TCP listener.

## GCP CLI comparisons (reference only; not executed in this lab)

```bash
gcloud compute routes list --format='table(name,network,destRange,nextHopGateway,priority)'
gcloud compute firewall-rules list --format='table(name,network,direction,priority,disabled)'
gcloud compute routers nats list --router=ROUTER_NAME --region=us-central1
```

- `compute routes list`: VPC route inventory; `--format` chooses columns. Alternative: omit `--format`.
- `compute firewall-rules list`: VPC firewall rule inventory; `--format` chooses columns. Alternative: describe a specific rule.
- `compute routers nats list`: inspect Public Cloud NAT configurations associated with one regional router; `--router` and `--region` identify it. Alternative: list routers first.
- **What the commands do:** offer read-only GCP equivalents for route, firewall, and NAT inspection. **No GCP resources were verified in Day 72.**

## Break/fix runbook

| Symptom | First hypothesis | Evidence to inspect | Likely correction |
| --- | --- | --- | --- |
| Private VM cannot fetch model weights | No default egress path | Subnet-associated route table, NAT, DNS, outbound rules | Configure approved NAT/endpoint path (not mandatory for an isolated lab) |
| ALB health checks time out | Backend SG blocks ALB / listener wrong | Target health, backend SG, NACL, `ss -lntp`, port/path | Restrictively allow ALB SG to backend port and fix health check |
| Requests reach target, replies disappear | Custom NACL blocks response ephemeral ports | NACL entries and return port range | Allow necessary return traffic in both directions |
| AWS CLI returns empty list | Placeholder resource ID / no resource | Compare ID with `describe-*` inventory | Use discovered IDs; do not infer failure from empty list |
| `UnauthorizedOperation` explicit SCP deny | Organization policy restriction | CLI error context and allowed region | Work in permitted region or ask org administrator; IAM alone cannot override SCP |
| Local `ss` finds no port 8000 | Service stopped, different bind, or in a container | Process, Docker/K8s namespace, target port | Check correct host/namespace before changing cloud rules |

## Interview-style questions

1. Why doesn't a `172.31.x.x` packet take the default route to the IGW? **Longest-prefix match** selects `172.31.0.0/16 → local`.
2. Is a public subnet proof an application is exposed? **No**—public address, route, security permission, and listener all matter.
3. Why does an AWS security group permit replies without an inbound ephemeral rule? **Stateful connection tracking**, subject to tracking behavior.
4. Why can a stateless NACL still break the same flow? **Return traffic is independently evaluated**.
5. What changes between AWS NAT and GCP Public Cloud NAT? **AWS routes private traffic toward NAT; GCP Public NAT works with the default internet gateway route and is configured via Cloud Router**.

## Portfolio evidence and limitations

**Evidence obtained:** actual AWS CLI outputs for SGs, NACLs, subnets, route tables, IGW, EC2 inventory, and NAT inventory; this README documents sanitized findings.  
**Not yet completed:** deployed private subnets, ALB, GPU server, flow logs, benchmark, or end-to-end request testing. These remain designs, not measured deployment claims.  
**Checkpoint:** Sections 1 and 2 knowledge checks were reported as **5/5 each**. No score is recorded here for the later assessments.

## Key takeaways

A VPC defines private address space; subnets subdivide it; route tables decide where traffic goes; Internet Gateways provide direct public connectivity only when instances are otherwise eligible; NAT supports approved private egress. AWS security groups are stateful workload filters; NACLs are stateless subnet filters; GCP uses stateful firewall rules/policies and a different Public NAT routing model. In production inference, separate the public entry point from the private GPU backend, use least-privilege network permissions and application authentication, and verify the entire request and response path before blaming the model server.

## Documentation

- [AWS: Subnet route tables](https://docs.aws.amazon.com/vpc/latest/userguide/subnet-route-tables.html)
- [AWS: Internet gateway connectivity](https://docs.aws.amazon.com/vpc/latest/userguide/VPC_Internet_Gateway.html)
- [AWS: Security groups](https://docs.aws.amazon.com/vpc/latest/userguide/vpc-security-groups.html)
- [AWS: Network ACLs](https://docs.aws.amazon.com/vpc/latest/userguide/vpc-network-acls.html)
- [AWS: Security group connection tracking](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/security-group-connection-tracking.html)
- [GCP: Public Cloud NAT](https://docs.cloud.google.com/nat/docs/public-nat)
- [GCP: Routes](https://docs.cloud.google.com/vpc/docs/routes)

> Last reviewed for the Day 72 learning session: December 2026. Cloud APIs, pricing, and free-tier terms may change.
