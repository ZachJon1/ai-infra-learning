# Day 77 — AWS VPCs, Subnets & Secure AI-Infrastructure Networking

> **220-Day AI Infrastructure & ML Systems Roadmap · Phase 5: Cloud & Infrastructure as Code**  
> **Lab environment:** AWS `us-east-2` (Ohio) · **Status:** Completed (configuration inspected, isolated subnet created and verified)  
> **Next topic:** Day 78 — Load Balancers

## Overview

This lab explores the network foundations needed to serve machine-learning models in AWS: VPC address planning, public versus private/isolated subnets, route tables, internet and NAT gateways, security groups, network ACLs, and S3 gateway endpoints.

The hands-on outcome was an **isolated `/24` subnet** in an existing default VPC, attached to a **dedicated local-only route table**. AWS CLI output confirmed the route-table association, that automatic public IPv4 assignment is disabled, and that the subnet uses the default network ACL. We did **not** launch a GPU instance, inference service, NAT gateway, load balancer, or S3 endpoint; those appear only in conceptual designs.

**Core engineering principle:** *A firewall rule can permit traffic without providing a route to its destination; a valid route can exist while firewall rules still deny the traffic.*

## Learning objectives

By completing this day, a learner should be able to:

1. Describe VPCs, AZ-specific subnets, IPv4 CIDR notation, and AWS subnet reservations.
2. Differentiate **public**, **private with outbound egress**, and **isolated** subnet designs.
3. Trace packets using local routes, default routes, and longest-prefix matching.
4. Explain internet gateway, public NAT gateway, and S3 gateway endpoint roles.
5. Compare **stateful security groups** against **stateless network ACLs**, including ephemeral return ports.
6. Inspect and provision a dedicated isolated subnet through AWS CLI.
7. Troubleshoot inference connectivity by testing **routing → security controls → service health**.

## Architecture

### Verified Day 77 lab topology

```mermaid
flowchart TD
    Internet((Internet)) <--> IGW[Internet gateway]
    subgraph VPC["AWS default VPC · 172.31.0.0/16 · us-east-2"]
        direction TB
        MAIN["Main route table<br/>172.31.0.0/16 → local<br/>0.0.0.0/0 → IGW"]
        PUBA["Public subnet A<br/>172.31.0.0/20<br/>us-east-2a"]
        PUBB["Public subnet B<br/>172.31.16.0/20<br/>us-east-2b"]
        PUBC["Public subnet C<br/>172.31.32.0/20<br/>us-east-2c"]
        PRIVATE_RT["Dedicated route table<br/>172.31.0.0/16 → local only"]
        ISOLATED["Isolated subnet<br/>172.31.48.0/24<br/>us-east-2a<br/>Public IPv4 auto-assignment: false"]
        MAIN --> PUBA
        MAIN --> PUBB
        MAIN --> PUBC
        PRIVATE_RT --> ISOLATED
    end
    IGW <--> MAIN
```

> This is a **routing diagram**, not a deployed application diagram. It intentionally contains no EC2 instance or live inference endpoint. The isolated subnet can still communicate with appropriately permitted destinations **inside the VPC**, through the local route.

### Future production-style AI inference design (not deployed)

```mermaid
flowchart TD
    Users([Inference clients]) -->|HTTPS 443| ALB["Internet-facing ALB<br/>Public subnets in two AZs"]
    ALB -->|TCP 8000, SG reference| GPUS["vLLM GPU workers<br/>Private subnets"]
    GPUS -->|Model artifacts| S3EP[S3 gateway VPC endpoint]
    S3EP --> S3[(Amazon S3)]
    GPUS -.->|Optional HTTPS egress| NAT[Public NAT gateway]
    NAT -.->|via IGW| Repos[External model repositories]
```

For a resilient production design, place public ALB subnets and private GPU worker subnets across multiple Availability Zones, with appropriate per-zone egress and capacity planning. This future design was **not** created in Day 77.

## Verified AWS findings

| Component | Observed result | Meaning |
|---|---|---|
| Region | `us-east-2` | All lab queries and changes used the Ohio Region. |
| VPC CIDR | `172.31.0.0/16` | Default regional VPC. |
| Public subnet A | `172.31.0.0/20`, `us-east-2a` | Automatic public IPv4 assignment enabled; inherited public main route table. |
| Public subnet B | `172.31.16.0/20`, `us-east-2b` | Same public routing. |
| Public subnet C | `172.31.32.0/20`, `us-east-2c` | Same public routing. |
| Main route table | `172.31.0.0/16 → local`; `0.0.0.0/0 → IGW` | Existing three subnets have public routing. |
| Dedicated lab subnet | `172.31.48.0/24`, `us-east-2a` | Newly created, non-overlapping IPv4 range. |
| Dedicated route table | `172.31.0.0/16 → local` only | No route to the public internet or NAT. |
| Explicit association | `associated`, `Main: false` | Lab subnet no longer inherits the public main table. |
| Lab subnet public-IP setting | `MapPublicIpOnLaunch: False` | Does not automatically request public IPv4 addresses. |
| NACL | Default, inbound and outbound IPv4 allow-all (rule 100) | NACL is **not** the source of isolation. |
| Default security group | Inbound allowed from same SG; outbound IPv4 allow-all | An SG self-reference is **not** public inbound access. |

A `/24` has **256** IPv4 addresses, of which **251** are assignable in AWS because AWS reserves five per subnet. A `/20` has **4,096** addresses, **4,091** assignable. Public-versus-isolated subnet classification here comes from the associated route table, **not** the SG or NACL.

> **Public-repository hygiene:** AWS account numbers, principal identifiers, and exact resource IDs have been omitted. Substitute identifiers from your own environment; never publish access keys, session tokens, or browser authorization URLs.

## Prerequisites

- AWS CLI installed, with an AWS identity authorized for the required EC2 `Describe*` operations. Creation steps additionally require the corresponding EC2 write permissions.
- An explicitly chosen AWS Region (`us-east-2` for the recorded lab).
- Existing VPC with a free, non-overlapping subnet CIDR range.
- Awareness of your account's permissions, resource quotas, and billing settings.

**Safety:** Commands under **Inspect** are read-only. Commands under **Reproduce** create resources and must not be blindly rerun against the original VPC. No NAT gateway, ALB, EC2 instance, Elastic IP, or public IPv4 allocation is needed for this lab.

## Inspect: Read-only AWS CLI commands

### 1. Check the configured identity and login session

```bash
aws configure list
aws sts get-caller-identity
aws configure list-profiles
```

- `aws configure list`: `aws` invokes the CLI; `configure list` shows effective credential source and Region without printing the secret key.
- `aws sts get-caller-identity`: `sts` invokes Security Token Service; `get-caller-identity` returns the active AWS principal.
- `aws configure list-profiles`: lists available locally configured profile names.
- **Purpose:** Verify the CLI identity and Region before changing infrastructure.
- **Alternative:** Add `--profile <name>` to test a named profile explicitly.

**Observed incident:** Several EC2 `Describe*` calls initially returned `AuthFailure`, although STS succeeded and NAT queries returned empty lists. The source of credentials was `login`. Running the following browser-based refresh restored successful VPC queries:

```bash
aws login --profile default
```

- `login` refreshes AWS CLI's browser-authenticated session; `--profile default` selects that profile.
- **Purpose:** Recover from an invalid/stale CLI login session.
- **Alternative:** `aws login` uses the default profile if no other profile is selected.
- **Caution:** The outputs do not establish the precise AWS internal reason for the earlier inconsistent responses.

### 2. Inspect VPCs and subnets

```bash
aws ec2 describe-vpcs --region us-east-2 --output table
aws ec2 describe-subnets \
  --filters "Name=vpc-id,Values=<YOUR_VPC_ID>" \
  --query 'Subnets[].{ID:SubnetId,CIDR:CidrBlock,AZ:AvailabilityZone,PublicIP:MapPublicIpOnLaunch}' \
  --output table
```

- `ec2 describe-vpcs` / `ec2 describe-subnets`: retrieve VPC or subnet records without modifying them.
- `--region`: explicitly selects AWS Region; `--filters`: limits returned subnets to one VPC.
- `--query`: JMESPath projection of IDs, ranges, AZs, and auto-public-IP settings; `--output table`: readable display.
- **Purpose:** Inventory existing CIDRs and verify that a proposed `/24` does not overlap any existing subnet.
- **Alternative:** Use `--output json` without `--query` for complete raw responses.

### 3. Inspect routing and security

```bash
aws ec2 describe-internet-gateways \
  --filters "Name=attachment.vpc-id,Values=<YOUR_VPC_ID>" \
  --output table

aws ec2 describe-route-tables \
  --filters "Name=vpc-id,Values=<YOUR_VPC_ID>" \
  --query 'RouteTables[].{ID:RouteTableId,Routes:Routes,Associations:Associations}' \
  --output json

aws ec2 describe-security-groups \
  --filters "Name=vpc-id,Values=<YOUR_VPC_ID>" \
  --query 'SecurityGroups[].{Name:GroupName,Inbound:IpPermissions,Outbound:IpPermissionsEgress}' \
  --output json

aws ec2 describe-network-acls \
  --filters "Name=vpc-id,Values=<YOUR_VPC_ID>" \
  --query 'NetworkAcls[].{Default:IsDefault,Subnets:Associations[].SubnetId,Rules:Entries}' \
  --output json
```

- `describe-internet-gateways`: reports IGWs and attachments; its filter limits results to one VPC.
- `describe-route-tables`: reports forwarding destinations, targets, and explicit/implicit association details.
- `describe-security-groups`: reports resource-level inbound and outbound **allow** rules.
- `describe-network-acls`: reports subnet-level ordered **allow/deny** rules and associations.
- `--query` selects relevant result fields; `--output` specifies JSON/table presentation.
- **Purpose:** Determine routing behavior and whether security controls admit the desired packet flow.
- **Alternative:** Use `--route-table-ids`, `--group-ids`, or `--network-acl-ids` to inspect a single known resource.

## Reproduce: Isolated subnet creation

> **Already completed in the original Day 77 account.** Treat the commands below as reproducibility examples for a *new* lab environment, not instructions to create duplicate resources in the original VPC. Ensure `172.31.48.0/24` is actually unused in the chosen VPC.

First define the VPC ID and chosen Region for your own environment:

```bash
export AWS_DEFAULT_REGION=us-east-2
export VPC_ID="<YOUR_VPC_ID>"
```

- `export` places variables into the environment; `AWS_DEFAULT_REGION` chooses a Region; `VPC_ID` identifies the VPC.
- **Purpose:** Keep the following commands portable across accounts.
- **Alternative:** Use `--region us-east-2` on individual commands instead of `AWS_DEFAULT_REGION`.

### 1. Create a dedicated route table

```bash
PRIVATE_RTB_ID=$(aws ec2 create-route-table \
  --vpc-id "$VPC_ID" \
  --tag-specifications 'ResourceType=route-table,Tags=[{Key=Name,Value=ai-infra-private-rt}]' \
  --query 'RouteTable.RouteTableId' --output text)
printf 'Private route table: %s\n' "$PRIVATE_RTB_ID"
```

- `create-route-table`: creates a route table in the specified VPC; `--vpc-id`: identifies that VPC.
- `--tag-specifications`: applies a `Name` tag; `--query` / `--output text`: return only the new ID.
- `$(...)`: captures command output in `PRIVATE_RTB_ID`; `printf`: prints it.
- **Purpose:** Create a table initially containing only the VPC local route; do **not** change the public main table.
- **Alternative:** Omit `--query` for the full creation response.

### 2. Create a subnet in one Availability Zone

```bash
PRIVATE_SUBNET_ID=$(aws ec2 create-subnet \
  --vpc-id "$VPC_ID" \
  --cidr-block 172.31.48.0/24 \
  --availability-zone us-east-2a \
  --tag-specifications 'ResourceType=subnet,Tags=[{Key=Name,Value=ai-infra-private-a}]' \
  --query 'Subnet.SubnetId' --output text)
printf 'Private subnet: %s\n' "$PRIVATE_SUBNET_ID"
```

- `create-subnet`: allocates an IPv4 subnet; `--cidr-block`: requested non-overlapping range.
- `--availability-zone`: binds the subnet to one AZ; `--tag-specifications`: names it.
- `--query` / `--output text`: capture its ID in `PRIVATE_SUBNET_ID`.
- **Purpose:** Create the `/24` subnet; **at creation it still inherits the VPC main route table** until we explicitly associate the private table.
- **Alternative:** Replace the CIDR and AZ to match a different non-overlapping network plan.

### 3. Explicitly associate the local-only route table

```bash
aws ec2 associate-route-table \
  --route-table-id "$PRIVATE_RTB_ID" \
  --subnet-id "$PRIVATE_SUBNET_ID"
```

- `associate-route-table`: sets a subnet's effective route table; `--route-table-id` selects the local-only table; `--subnet-id` selects the lab subnet.
- **Purpose:** Override implicit inheritance of the public main route table.
- **Alternative:** `describe-route-tables --route-table-ids "$PRIVATE_RTB_ID"` confirms the association.

### 4. Verify the result (read-only)

```bash
aws ec2 describe-route-tables \
  --route-table-ids "$PRIVATE_RTB_ID" \
  --query 'RouteTables[].{Routes:Routes,Associations:Associations}' --output json

aws ec2 describe-subnets \
  --subnet-ids "$PRIVATE_SUBNET_ID" \
  --query 'Subnets[].{CIDR:CidrBlock,PublicIP:MapPublicIpOnLaunch,State:State}' --output table

aws ec2 describe-network-acls \
  --filters "Name=association.subnet-id,Values=$PRIVATE_SUBNET_ID" \
  --query 'NetworkAcls[].{Default:IsDefault,Rules:Entries}' --output json
```

- `--route-table-ids` and `--subnet-ids`: restrict the lookup to resources just created.
- `association.subnet-id` filter: finds the NACL currently associated with the new subnet.
- **Purpose:** Confirm one `local` route, explicit association, `PublicIP=False`, `State=available`, and NACL association.
- **Alternative:** Remove `--query` to view the full AWS response.

If automatic public IPv4 assignment is unexpectedly enabled, **only after checking** run:

```bash
aws ec2 modify-subnet-attribute \
  --subnet-id "$PRIVATE_SUBNET_ID" \
  --no-map-public-ip-on-launch
```

- `modify-subnet-attribute`: changes subnet settings; `--no-map-public-ip-on-launch`: disables automatic public IPv4 assignment for future launches.
- **Purpose:** Align future instance-launch behavior with the isolated-subnet design.
- **Alternative:** Inspect using `describe-subnets` first; no write is necessary when `PublicIP=False` already.

### Expected success criteria

- [x] Original lab created a dedicated route table with **only** `172.31.0.0/16 → local`.
- [x] Original lab created subnet `172.31.48.0/24` in `us-east-2a`.
- [x] The subnet was explicitly associated with the custom table (`Main: false`, `associated`).
- [x] Subnet reported `available` and `MapPublicIpOnLaunch: False`.
- [x] The associated NACL was the default allow-all IPv4 NACL.
- [ ] A running GPU instance, actual packet flows, NAT, ALB, or endpoint was **not tested in this lab**.

## Troubleshooting playbook

| Symptom | Likely layer | What to inspect |
|---|---|---|
| `AuthFailure` for some AWS CLI EC2 APIs | Authentication/session | `aws configure list`, `aws sts get-caller-identity`; refresh CLI login if appropriate. |
| Private workload cannot reach Hugging Face | Routing | Is there a default IPv4 route to suitable egress (e.g., NAT)? An SG allow rule alone is insufficient. |
| ALB marks vLLM target unhealthy | SG/NACL/application | ALB SG egress, GPU SG ingress from ALB SG on port 8000, health path/port, listener, logs. |
| Request reaches GPU but response times out | Stateless NACL filtering | Verify return path and destination ephemeral ports, e.g., response to the ALB's chosen source port. |
| New subnet unexpectedly has public routing | Route-table association | Check whether it inherited the VPC main route table and explicitly associate the intended table. |
| GPU needs only S3 model artifacts | Service access design | Consider an S3 gateway endpoint associated with the route table; apply endpoint, bucket, and IAM permissions. |

### Security groups vs. network ACLs

| Security group | Network ACL |
|---|---|
| Attached to supported resources/interfaces | Associated with a subnet |
| Stateful for tracked traffic | Stateless |
| Allow rules | Allow and deny rules |
| Response packets generally automatically permitted for tracked flows | Return traffic must match separate directional rules |
| Useful for least-privilege ALB-to-GPU connections | Useful for subnet-wide filtering and explicit denials |

**Packet-flow example:** ALB `10.42.1.10:52000` → GPU `10.42.48.20:8000`. The response goes to ALB **port 52000**, not port 8000. A custom NACL must allow that return flow; a stateful SG normally recognizes it as a response to the permitted connection. The IPs/instance are illustrative; no GPU was actually launched.

**Interview takeaway:** When an inference worker cannot download a model, do not immediately widen its security group. First trace the destination and route table, then the intended egress path, security group rules, NACL rules (including return traffic), DNS, and finally application health.

## Cleanup (optional — only for a disposable lab)

The existing Day 77 subnet and route table can be retained as portfolio evidence and for Day 78. **Do not run cleanup if a workload, network interface, endpoint, or another resource depends on them.** Never delete the main route table or default VPC.

For a fresh throwaway copy, after verifying the resource IDs and dependencies:

```bash
aws ec2 delete-subnet --subnet-id "$PRIVATE_SUBNET_ID"
aws ec2 delete-route-table --route-table-id "$PRIVATE_RTB_ID"
```

- `delete-subnet --subnet-id`: deletes the specified empty lab subnet; dependent resources must be removed first.
- `delete-route-table --route-table-id`: deletes the custom table after subnet associations are gone.
- **Purpose:** Remove only the resources created for a disposable reproduction.
- **Alternative:** Keep the subnet/route table for the next networking exercise and delete them after the portfolio is complete.

These resources alone do not require a paid NAT gateway or instance. Future EC2, ALB, public IPv4, and NAT deployments can generate charges; inspect pricing before provisioning them.

## Files and references

The companion study notes contain expanded theory, diagrams, worked questions, command annotations, and incident explanations:

- [AWS VPC fundamentals](https://docs.aws.amazon.com/vpc/latest/userguide/how-it-works.html)
- [AWS subnet route tables](https://docs.aws.amazon.com/vpc/latest/userguide/subnet-route-tables.html)
- [Internet gateways](https://docs.aws.amazon.com/vpc/latest/userguide/VPC_Internet_Gateway.html)
- [NAT gateways](https://docs.aws.amazon.com/vpc/latest/userguide/vpc-nat-gateway.html)
- [Security groups](https://docs.aws.amazon.com/vpc/latest/userguide/vpc-security-groups.html)
- [Network ACLs](https://docs.aws.amazon.com/vpc/latest/userguide/vpc-network-acls.html)
- [Gateway endpoints for Amazon S3](https://docs.aws.amazon.com/vpc/latest/privatelink/vpc-endpoints-s3.html)

## One-paragraph memory anchor

A VPC is a regional, logically isolated network; every subnet belongs to one Availability Zone. CIDR blocks define address ranges, route tables choose the next hop, and the most-specific matching destination normally wins. Public subnets have routes to an internet gateway; private subnets can use a NAT gateway for general outbound IPv4 internet access; isolated subnets have no such internet route. Security groups are stateful resource-level allow lists, while NACLs are stateless subnet-level allow/deny lists that require explicit return-path permissions. An S3 gateway endpoint offers service-specific private access to S3. In Day 77, we created and verified an isolated `/24` subnet with a local-only route table and disabled automatic public IPv4 assignment: **permission is not reachability, and reachability is not permission.**

---

**Next:** Day 78 — Load Balancers: ALB listeners, target groups, health checks, ingress to private inference workers, and high availability.
