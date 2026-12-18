# Day 79 — Managed Kubernetes: EKS, GKE, AKS

**AI Infrastructure & ML Systems · 220-Day Roadmap · Phase 5: Cloud & Infrastructure as Code**  
**Completed:** 2026-12-18 · **AWS region studied:** `us-east-2` (Ohio)

> **Scope and honesty:** This is a **design and validation** lab, not an EKS deployment. I did **not** create an EKS cluster, launch cloud GPU instances, deploy the vLLM Pod, or measure cloud inference performance. The AWS account identifiers have been omitted from this public repository example.

## What I learned

- How **managed Kubernetes** separates cloud-provider control-plane responsibilities from customer responsibilities for workload correctness, security, operations, and costs.
- Architectural and operational differences between **Amazon EKS**, **Google Kubernetes Engine (GKE)**, and **Azure Kubernetes Service (AKS)**.
- How **VPC routing, private/public subnets, availability zones, private API endpoints, IAM, node groups, and GPU capacity** determine whether an EKS platform can operate successfully.
- Why **IAM role permissions** cannot override an **explicit AWS Organizations SCP deny**; the same EKS listing action was denied in `us-east-1` and allowed in `us-east-2`.
- How to inspect real AWS infrastructure with **read-only AWS CLI** commands and validate an `eksctl` cluster design without provisioning resources.
- How cloud GPU node groups map to Kubernetes **node selectors, taints/tolerations, resource requests, probes, and Services**.
- Why **`--dry-run` is not proof of deployability** or evidence of a functioning production workload.

## Key outcomes — evidence, not estimates

| Check | Observed result |
|---|---|
| AWS CLI | `2.36.10` |
| Local kubectl | `v1.36.3` |
| eksctl | `0.234.0` |
| AWS default Region | `us-east-2` |
| EKS listing in `us-east-1` | **AccessDeniedException** due to explicit SCP deny |
| EKS listing in `us-east-2` | Successful; **no EKS clusters listed** |
| Existing VPC in Ohio | One default VPC, `172.31.0.0/16` |
| Existing subnets | Three public subnets across `2a`/`2b`/`2c` and one isolated private subnet in `2a` |
| Public subnet available IPs | `4,091` per subnet |
| Isolated private subnet available IPs | `251` |
| Private subnet default route | None; only VPC-local route |
| VPC endpoints | No endpoints listed |
| EC2 offerings | `g5.xlarge` and `g6.xlarge` offered in all three Ohio AZs; **capacity is not guaranteed** |
| `eksctl create cluster --dry-run` | Generated interpreted cluster configuration; **no AWS resources created** |
| Minikube | `gpu-lab`, Kubernetes `v1.35.1`, node Ready |
| NVIDIA resource exposed by local node | `nvidia.com/gpu: 1` |
| Host GPU | NVIDIA GeForce RTX 3070 Laptop GPU, 8,192 MiB total, 7,469 MiB free when measured |
| Kubernetes manifest | Namespace, Deployment, Service passed `kubectl create --dry-run=client --validate=strict` |

See [evidence/LAB-RESULTS.md](evidence/LAB-RESULTS.md) for interpretations and the limits of each observation.

## Architecture — what we designed, not deployed

```text
HTTPS clients
     |
     v
Public ALB (public subnets: at least two AZs)
     |
     v
Private EKS worker nodes (CPU pool + GPU pool across AZs)
     |       |                 |
     |       +--> vLLM Pod(s) + NVIDIA GPU
     |                     |
     +--> Kubernetes Service / endpoint targets
                       |
           Model artifacts from S3 / images from ECR

EKS-managed control plane: Kubernetes API, scheduler, controllers, etcd
  (managed separately; not in the inference HTTP request path)

PRIVATE EKS API ENDPOINT -> administrative access requires private network connectivity
GPU nodes scale from zero ONLY if an autoscaler is configured and cloud capacity is available
```

**Observed network blocker:** The existing private subnet is only in AZ `2a`, has no NAT default route, and the VPC has no endpoints. This is **not** ready for a resilient, isolated multi-AZ EKS GPU service. Add properly routed private subnets in more AZs, service access (NAT or appropriate endpoints), endpoint access, IAM policies, and scaling capacity *before* provisioning.

## Repository layout

```text
day79-managed-kubernetes/
├── README.md
├
├── manifests/
│   ├── cluster-design.yaml           # Annotated sample; placeholders; NOT deploy-ready
│   └── gpu-inference.yaml            # Kubernetes example; NOT deployed
├── evidence/
│   └── LAB-RESULTS.md                # Sanitized observed results vs assumptions
└── .gitignore
```

## Reproduce the *safe* validation workflow

Prerequisites: AWS CLI v2, `kubectl`, `eksctl`, an appropriately authorized AWS identity, and optionally a Minikube cluster. **The commands below do not create AWS resources.** The `eksctl` design contains placeholders and MUST NOT be used with a non-dry-run create command.

```bash
# List EKS clusters in the Region (read-only; region explicitly provided)
aws eks list-clusters --region us-east-2 --output table

# Inspect VPC and route topology (read-only)
aws ec2 describe-vpcs --region us-east-2 --output table
aws ec2 describe-subnets --region us-east-2 --output table
aws ec2 describe-route-tables --region us-east-2 --output json

# Parse the illustrative EKS design; does NOT create a cluster
eksctl create cluster -f manifests/cluster-design.yaml --dry-run

# Validate basic Kubernetes resources without applying them
kubectl create --dry-run=client --validate=strict \
  -f manifests/gpu-inference.yaml -o name
```

**How to read these commands:** `--region` selects the AWS region; `--output` controls CLI rendering; `-f` reads a local configuration; `--dry-run` avoids provisioning; `--dry-run=client` avoids Kubernetes object creation; `--validate=strict` requests Kubernetes schema validation. The detailed notes include more command annotations, expected interpretations, and useful alternatives. Strict validation may require contacting the selected Kubernetes API server for schema information.

### Cost and safety boundaries

- **Never run** `eksctl create cluster -f manifests/cluster-design.yaml` without `--dry-run` on this example.
- This design deliberately contains unfilled VPC and subnet IDs. It needs real subnet provisioning, connectivity, permissions, quotas, and a security review.
- EKS control planes, EC2/GPU nodes, NAT gateways, load balancers, endpoints, and storage can be billable when created.
- Avoid committing AWS credentials, kubeconfig secrets, identity tokens, private account identifiers, or raw organization policy identifiers to public GitHub.
- The example image tag and vLLM configuration were not exercised here; validate compatibility, availability, and resource sizing before deployment.

## Operational lessons / break-fix cards

1. **SCP deny for EKS `ListClusters`:** an account-level IAM role cannot override an AWS Organizations explicit deny. Inspect organization policy with authorized administrators; select a permitted region, never attempt bypasses.
2. **Workers fail to join private EKS:** check control-plane connectivity, VPC DNS, routing, security groups, node IAM/bootstrap, and service endpoints. `ACTIVE` control plane does not imply healthy worker nodes.
3. **GPU Pod Pending:** `nvidia.com/gpu: 1` must be allocatable on a schedulable node; verify selector/taints, requested CPU/RAM, GPU quota/availability, and autoscaling from zero.
4. **Private Pod cannot pull model/image:** investigate ECR and S3 access paths, image repository authentication, VPC endpoints/NAT, IAM permissions, and endpoint DNS policies.
5. **Private-only EKS API unreachable from laptop:** valid AWS credentials are insufficient without private network connectivity and EKS API authorization.

## Portfolio talking point

> "I designed and validated a managed Kubernetes architecture for GPU inference, inspected a real AWS Ohio VPC and its route/subnet constraints, identified an Organizations SCP denial in a different Region, validated an `eksctl` control-plane/node-group specification, and checked a GPU-aware vLLM Kubernetes manifest against a real Minikube API. 

## Next steps

- **Day 80 — Terraform fundamentals:** model network, IAM, private subnets, and node-group resources in Infrastructure as Code.
- **Day 81 — Terraform state:** manage remote state, locking, and sensitive outputs.
- **Days 83–85:** provision only after budget, permission, connectivity, observability, and teardown checks are approved.

## References

- [Amazon EKS Kubernetes version lifecycle](https://docs.aws.amazon.com/eks/latest/userguide/kubernetes-versions.html)
- [EKS private clusters with limited internet access](https://docs.aws.amazon.com/eks/latest/userguide/private-clusters.html)
- [EKS subnet networking requirements](https://docs.aws.amazon.com/eks/latest/userguide/network-reqs.html)
- [eksctl VPC subnet settings](https://docs.aws.amazon.com/eks/latest/eksctl/vpc-subnet-settings.html)
- [eksctl dry run](https://docs.aws.amazon.com/eks/latest/eksctl/dry-run.html)
- [vLLM Docker deployment](https://docs.vllm.ai/en/latest/deployment/docker/)
- [Kubernetes scheduling concepts](https://kubernetes.io/docs/concepts/scheduling-eviction/assign-pod-node/)
