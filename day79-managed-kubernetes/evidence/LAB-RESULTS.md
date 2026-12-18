# Day 79 Lab Evidence (sanitized)

**Date:** 2026-12-18. The following facts are taken from terminal results shown during the session. Cloud account IDs, assumed-role session IDs, and organization policy IDs are intentionally omitted. No actual EKS cluster was provisioned.

## AWS tools and identity

- `aws --version` -> `aws-cli/2.36.10 ...`
- `kubectl version --client` -> client `v1.36.3`.
- `aws sts get-caller-identity --output json` -> **success**, assumed IAM role (IDs omitted).
- `aws configure get region` -> `us-east-2`.
- `aws eks list-clusters --region us-east-1` -> `AccessDeniedException`, explicit AWS Organizations service control policy **Deny** for `eks:ListClusters`.
- `aws eks list-clusters --region us-east-2` -> success, empty cluster list.

## AWS network observations

| Resource | Observed value |
|---|---|
| Default VPC | `172.31.0.0/16`, available |
| Public AZ a | `172.31.0.0/20`, map public IP True, 4,091 available IPv4 addresses |
| Public AZ b | `172.31.16.0/20`, map public IP True, 4,091 available IPv4 addresses |
| Public AZ c | `172.31.32.0/20`, map public IP True, 4,091 available IPv4 addresses |
| Isolated private AZ a | `172.31.48.0/24`, map public IP False, 251 available IPv4 addresses |
| Main route table | VPC-local route, plus `0.0.0.0/0` -> internet gateway |
| Private subnet route table | VPC-local route **only**, no NAT/default route |
| VPC endpoints | no rows returned for the VPC |

**Interpretation:** AZ a/b/c public subnets inherit the main table; the extra AZ a subnet has an explicit local-only route table. Public-IP assignment is distinct from public routing. The observed VPC does **not** yet provide two suitably connected private worker subnets across AZs.

## AWS GPU offerings

`aws ec2 describe-instance-type-offerings --region us-east-2 --location-type availability-zone` reported:

| EC2 type | 2a | 2b | 2c |
|---|---|---|---|
| `g5.xlarge` | offered | offered | offered |
| `g6.xlarge` | offered | offered | offered |

**Limit:** offerings are **not** a capacity reservation or quota approval; no instance was launched.

## eksctl dry run

- `eksctl version` -> `0.234.0`.
- `eksctl create cluster -f cluster-design.yaml --dry-run` -> interpreted config printed; no AWS resources created.
- Node group `cpu-workers`: `t3.large`, min 2, desired 2, max 4.
- Node group `gpu-workers`: `g5.xlarge`, min 0, desired 0, max 2, label `workload=inference`, taint `dedicated=gpu:NoSchedule`.
- EKS version printed: `1.37`; endpoint private enabled, public disabled; `vpc.nat.gateway: Disable`.
- Original output had `az: private-a`/`public-a` instead of real AZ identifiers. A subsequent Python command printed `Availability Zone mappings updated.` **No output of a second corrected dry run was supplied**, so the corrected generated fields were not verified in the session.
- A second private subnet was only a placeholder; it was not created.

## Checksum and tooling

- Archive checksum: `eksctl_Linux_amd64.tar.gz: OK`.
- Checksum helper also attempted to verify the matching `.tar.gz.sbom.json` line because of overbroad `grep`; that separate file was not downloaded. The archive checksum itself passed.

## Local Minikube checks

- Active context: `gpu-lab`; node `gpu-lab`, Ready, Kubernetes `v1.35.1`.
- `kubectl get node -o jsonpath=...` -> `gpu-lab GPU=1`.
- NVIDIA device-plugin DaemonSet Pod: `Running`, `1/1`.
- Node label `workload=inference`, taints none.
- Node allocatable CPU: `16`; memory: `32611024Ki`; GPU: `1`.
- Node allocated requests: CPU `1050m`, RAM `370Mi`, GPU `0` at time checked.
- Host GPU: NVIDIA GeForce RTX 3070 Laptop GPU; total `8192 MiB`, free `7469 MiB` at time checked.
- `kubectl create --dry-run=client --validate=strict -f gpu-inference.yaml -o name` returned Namespace `inference`, Deployment `qwen-vllm`, Service `qwen-vllm`.


