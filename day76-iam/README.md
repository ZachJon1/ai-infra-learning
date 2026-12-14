# Day 76 — AWS IAM for AI Infrastructure

> **220-day AI Infrastructure / ML Systems roadmap · Phase 5: Cloud & Infrastructure as Code**  
> **Study date:** December 13, 2026 · **Topic:** Identity and Access Management (IAM)  
> **Status:** Completed hands-on exercises (policy simulation and static validation); **no production IAM roles, EKS clusters, or S3 objects were deployed**.

## Executive summary

This lab designs least-privilege IAM permissions for a production-style AI platform with three independent workloads: **GPU inference**, **model training**, and **monitoring**. We created JSON policies, used the real AWS IAM simulation API to test authorized and unauthorized requests, and used IAM Access Analyzer to validate a sample EKS Pod Identity trust policy. We also intentionally broke two permission policies and one trust policy to practice incident diagnosis.

**Verified hands-on evidence (supplied from the study session):** 21 simulated authorization decisions matched expected results: 18 in the core tests plus 3 in the break/fix tests. A valid example trust policy produced no reported Access Analyzer findings; an invalid `Principal: "*"` trust policy produced an `ERROR` finding. These were **simulated or static validation results**, not real workload authorization tests.

## Learning objectives

1. Explain principals, IAM users/groups/roles, STS sessions, authentication, and authorization.
2. Read `Effect`, `Action`, `Resource`, `Condition`, and `Principal` in IAM policies.
3. Apply least privilege to model weights, datasets, checkpoints, and monitoring metrics.
4. Predict `allowed`, `implicitDeny`, and `explicitDeny` under appropriate assumptions.
5. Contrast EC2 instance profiles, IRSA, EKS Pod Identity, and Kubernetes RBAC.
6. Troubleshoot API parameter formatting, S3 ARN scope, IAM simulator response nesting, and invalid role trust principals.

## Conceptual architecture

```mermaid
flowchart TD
  subgraph EKS[Illustrative GPU / ML platform]
    I[Inference pod<br/>ServiceAccount: model-reader]
    T[Training pod<br/>ServiceAccount: trainer]
    M[Monitoring pod<br/>ServiceAccount: metrics-agent]
  end
  I --> PI[EKS Pod Identity association]
  T --> PT[Workload-specific role association]
  M --> PM[Workload-specific role association]
  PI --> IR[Inference IAM role]
  PT --> TR[Training IAM role]
  PM --> MR[Monitoring IAM role]
  IR -->|GetObject: models/*| S3[(S3 model files)]
  TR -->|GetObject: models/*, training-data/*| S3
  TR -->|PutObject: checkpoints/*| CK[(S3 checkpoints)]
  MR -->|PutMetricData: AIInfrastructure| CW[(CloudWatch)]
```

**Trust policy:** determines whether a principal may assume a role. **Permissions policy:** determines operations permitted once a role session is established. **Kubernetes RBAC:** controls Kubernetes API operations and does not substitute for AWS IAM authorization.

### Security boundaries in this exercise

| Operation / Resource | Inference | Training | Monitoring |
|---|:---:|:---:|:---:|
| `GetObject` on `models/*` | Allow | Allow | Deny |
| `GetObject` on `training-data/*` | Deny | Allow | Deny |
| `PutObject` on `checkpoints/*` | Deny | Allow | Deny |
| `DeleteObject` on model weights | Deny | Deny | Deny |
| `cloudwatch:PutMetricData` for `AIInfrastructure` | Deny | Deny | Allow |
| Administrative IAM actions | Deny | Deny | Deny |

“Deny” in this table ordinarily means **implicit deny** from the isolated policy unless an explicit `Deny` statement is present. Actual AWS outcomes also depend on applicable resource policies, organizational controls, session policies, KMS, and other restrictions.

## Repository layout

```text
day76-iam/
├── README.md
├── policies/
│   ├── inference-policy.json
│   ├── training-policy.json
│   ├── monitoring-policy.json
│   ├── explicit-deny-policy.json
│   ├── broken-resource-policy.json
│   ├── pod-identity-trust.json
│   └── broken-trust.json
├── scripts/
│   ├── run-simulations.sh
│   └── validate-trust.sh
├── notes/
│   ├── Day76_IAM_Illustrated_Notes.tex
│   └── Day76_IAM_Illustrated_Notes.pdf
└── evidence/           # Selected session screenshots, review before publishing
```

The original lab was run with policy files directly under `~/ai-infra/day76-iam/`. This downloadable package places them under `policies/` for organization; the supplied scripts resolve that folder automatically. Existing files in your local working directory are **not** automatically replaced.

## Environment and safety

- **Observed:** AWS CLI `2.36.10`; Linux/Ubuntu workstation; `aws sts get-caller-identity` succeeded and identified an **assumed-role session**. Account ID and session identifier are intentionally omitted from this README.
- **Permissions:** the caller requires `iam:SimulateCustomPolicy` and `access-analyzer:ValidatePolicy` for the respective tests.
- **Cost:** no EKS/EC2/GPU/S3 resources were provisioned. Simulator and static-policy validation were used instead of running live workloads. Check current AWS service pricing and usage policies independently.
- **Security:** never commit keys, session tokens, your account identifiers, or sensitive terminal output. **Do not attach the intentionally broken policies to real roles.**
- **Scope:** `ai-infra-models` is an illustrative bucket name; no claim is made that it exists or contains model data.

## Reproduce the lab

From the package root:

### 1. Verify local policy syntax

```bash
for f in policies/*.json; do python3 -m json.tool "$f" >/dev/null || exit 1; done
echo 'All JSON policy documents parsed successfully'
```

**Parts:** `for ... in` loops over policy files; `python3 -m json.tool` parses JSON; `>/dev/null` suppresses normal output; `|| exit 1` stops on failure; `echo` confirms success.  
**Does:** verifies JSON syntax only, not IAM authorization or trust-policy semantics.  
**Alternative:** `python3 -m json.tool policies/inference-policy.json` prints a formatted version of one policy.

### 2. Identify the authenticated principal

```bash
aws sts get-caller-identity
```

**Parts:** `aws` invokes the AWS CLI; `sts` selects AWS Security Token Service; `get-caller-identity` reports the active identity.  
**Does:** shows which principal the AWS CLI is using (not which principal a hypothetical policy simulates).  
**Alternative:** `aws sts get-caller-identity --query Arn --output text` prints the ARN only.

### 3. Run policy simulations

```bash
bash scripts/run-simulations.sh
```

**Parts:** `bash` runs the shell script; `scripts/run-simulations.sh` contains six read-only IAM simulation experiments.  
**Does:** invokes the real AWS IAM simulator; does **not** execute the simulated S3/CloudWatch operations.  
**Alternative:** run any command from the script individually for more focused debugging.

**Key CLI patterns:**

```bash
# String-list input: send one complete policy string, not a raw JSON object via file://
aws iam simulate-custom-policy \
  --policy-input-list "$(cat policies/inference-policy.json)" \
  --action-names s3:GetObject s3:PutObject s3:DeleteObject \
  --resource-arns arn:aws:s3:::ai-infra-models/models/qwen/model.safetensors \
  --query 'EvaluationResults[].{Action:EvalActionName,Decision:EvalDecision}' \
  --output table
```

**Parts:** `--policy-input-list` supplies policy strings; `$(cat ...)` reads one file into one string; `--action-names` lists operations; `--resource-arns` lists targets; `--query` extracts selected response fields; `--output table` formats them.  
**Does:** evaluates three actions on one model object.  
**Alternative:** `--output json` without `--query` exposes the full response for diagnosis.

```bash
# For multiple resources use the nested, resource-specific result list.
aws iam simulate-custom-policy \
  --policy-input-list "$(cat policies/inference-policy.json)" \
  --action-names s3:GetObject \
  --resource-arns \
    arn:aws:s3:::ai-infra-models/models/qwen/model.safetensors \
    arn:aws:s3:::ai-infra-models/training-data/dataset.csv \
    arn:aws:s3:::ai-infra-models/checkpoints/epoch-10.pt \
    arn:aws:s3:::ai-infra-models/logs/inference.log \
  --query 'EvaluationResults[].ResourceSpecificResults[].{Resource:EvalResourceName,Decision:EvalResourceDecision}' \
  --output table
```

**Parts:** the commands are as above; `ResourceSpecificResults[]` iterates per-resource evaluations, and `EvalResourceDecision` is each resource's result.  
**Does:** checks whether a read permission is limited to the `models/` prefix.  
**Alternative:** evaluate one resource ARN per call and use top-level `EvalDecision`.

### 4. Validate trust policies

```bash
bash scripts/validate-trust.sh
```

**Parts:** `bash` runs the script; `scripts/validate-trust.sh` submits the valid and intentionally broken trust policies to IAM Access Analyzer.  
**Does:** validates policy structure and emits findings; does not create or modify a role.  
**Alternative:** run the `aws accessanalyzer validate-policy` command inside the script against one file.

## Actual lab results — December 13, 2026

### Experiment 1: action-level inference controls (3/3 matched)

| Action on model weights | Observed |
|---|---|
| `s3:GetObject` | `allowed` |
| `s3:PutObject` | `implicitDeny` |
| `s3:DeleteObject` | `implicitDeny` |

### Experiment 2: resource-level inference controls (4/4 matched)

| Resource under `ai-infra-models` | Observed `s3:GetObject` |
|---|---|
| `models/qwen/model.safetensors` | `allowed` |
| `training-data/dataset.csv` | `implicitDeny` |
| `checkpoints/epoch-10.pt` | `implicitDeny` |
| `logs/inference.log` | `implicitDeny` |

### Experiment 3: training isolation (9/9 matched)

| Action | Model weights | Training data | Checkpoints |
|---|---|---|---|
| `s3:GetObject` | `allowed` | `allowed` | `implicitDeny` |
| `s3:PutObject` | `implicitDeny` | `implicitDeny` | `allowed` |
| `s3:DeleteObject` | `implicitDeny` | `implicitDeny` | `implicitDeny` |

### Experiment 4: monitoring namespace condition (2/2 matched)

| `cloudwatch:namespace` supplied as request context | Observed |
|---|---|
| `AIInfrastructure` | `allowed` |
| `OtherApplication` | `implicitDeny` |

`cloudwatch:PutMetricData` uses `Resource: "*"` because this action does not support resource-level ARN scoping. The `cloudwatch:namespace` condition narrows authorization.

### Experiment 5: explicit deny precedence (2/2 matched)

| Resource | Observed `s3:GetObject` |
|---|---|
| `models/qwen/model.safetensors` | `explicitDeny` |
| `models/qwen/config.json` | `allowed` |

### Experiment 6: incorrect resource type (1/1 matched)

`GetObject` with `Resource: arn:aws:s3:::ai-infra-models` (bucket only) returned `implicitDeny` against the model object. The resource must be an **object ARN**, e.g., `arn:aws:s3:::ai-infra-models/models/*`. Adding `s3:ListBucket` would not repair `GetObject` access.

### Experiment 7: IAM Access Analyzer — trust validation

- `pod-identity-trust.json`: no findings shown by the user's filtered query (consistent with `findings: []`).
- `broken-trust.json`: **ERROR** with issue code `ROLE_TRUST_POLICY_UNSUPPORTED_WILDCARD_IN_PRINCIPAL` because the role trust policy used `"Principal": "*"`.
- A policy with no findings may still be *operationally wrong*: an incorrect namespace, ServiceAccount, association, node agent, or runtime credential provider can prevent role assumption. Static checking cannot know the workload you intended to authorize.

## Evidence snapshots (from the study session)

These are original screenshots of the provided AWS CLI outputs. They are supplied as supporting evidence, **not** as proof of a live deployment. Review usernames, terminal paths, and other metadata before publishing a public repository.

| Evidence file | What it shows |
|---|---|
| [`evidence/01_inference_actions.png`](evidence/01_inference_actions.png) | Allowed model read; denied write/delete. |
| [`evidence/02_wrong_result_level.png`](evidence/02_wrong_result_level.png) | Initial misleading multi-resource result extraction. |
| [`evidence/03_cloudwatch_namespace.png`](evidence/03_cloudwatch_namespace.png) | Namespace allow/implicit-deny condition tests. |
| [`evidence/04_inference_resource_isolation.png`](evidence/04_inference_resource_isolation.png) | Correct nested resource-specific decision extraction. |
| [`evidence/05_training_matrix.png`](evidence/05_training_matrix.png) | All nine training-policy decisions. |
| [`evidence/06_explicit_deny_and_bad_arn.png`](evidence/06_explicit_deny_and_bad_arn.png) | Explicit denial wins; broken bucket ARN causes implicit deny. |
| [`evidence/07_invalid_trust_principal.png`](evidence/07_invalid_trust_principal.png) | Access Analyzer role trust-policy wildcard finding. |

## Two integration bugs encountered and fixed

### Incident A: `InvalidInput` on `simulate-custom-policy`

**Symptom:** `Policy input list item 1 has invalid content`.  
**Initial cause:** passed `--policy-input-list file://inference-policy.json`, which provided a raw JSON object for a parameter expecting a list of policy strings.  
**Fix:** `--policy-input-list "$(cat inference-policy.json)"`.  
**Lesson:** valid JSON syntax is separate from correct CLI parameter serialization.

### Incident B: false-looking S3 `implicitDeny` output

**Symptom:** multi-resource simulations displayed only `arn:aws:s3:::${BucketName}/${KeyName}` and a top-level `implicitDeny`, rather than the supplied object ARNs.  
**Cause:** queried `EvaluationResults[].EvalDecision`, not nested `EvaluationResults[].ResourceSpecificResults[]`.  
**Fix:** query `EvalResourceName` and `EvalResourceDecision` inside `ResourceSpecificResults` or simulate one resource at a time.  
**Lesson:** read the AWS API response schema before interpreting authorization outcomes. The top-level result is not a substitute for every resource-specific result.

## IAM role identity for AI workloads

**EC2:** applications normally obtain temporary credentials for the attached instance-profile role through the Instance Metadata Service (prefer IMDSv2).  
**IRSA:** Kubernetes ServiceAccount OIDC token → STS `AssumeRoleWithWebIdentity` → temporary role credentials.  
**EKS Pod Identity:** association (cluster + namespace + ServiceAccount + IAM role) → Pod Identity Agent/EKS Auth API → temporary role credentials. The role trust policy uses service principal `pods.eks.amazonaws.com`, actions `sts:AssumeRole` and `sts:TagSession`; optional request-tag conditions can narrow workload identity.

**Important boundaries:** Kubernetes RBAC concerns Kubernetes API authorization, while AWS IAM governs AWS API access. Pod identities alone are not a substitute for node-level credential isolation. In production, consider restricting the EKS cluster ARN in role trust conditions as well as namespace and ServiceAccount.

## Operational runbook: S3 `AccessDenied`

1. In the **workload's own environment**, check `aws sts get-caller-identity` or the SDK identity. Verify the expected assumed role, not a broad worker-node role.
2. Confirm ServiceAccount name/namespace and IRSA annotation **or** EKS Pod Identity association (these are distinct mechanisms).
3. Confirm credentials are being issued, refreshed, and selected by the intended SDK provider chain.
4. Check the operation and exact ARN scope: `s3:GetObject` → object ARN; `s3:ListBucket` → bucket ARN.
5. Check explicit denies, bucket policies, SCPs, permissions boundaries, session policy, and endpoint policy as applicable.
6. If using SSE-KMS, verify relevant `kms:Decrypt` authorization and key policy.
7. Re-test with a safe, narrow operation; do not give `AdministratorAccess` just to make the error disappear.

## Interview-ready discussion points

1. **Why role-based credentials rather than keys?** Temporary, automatically refreshed credentials reduce exposure from embedded long-term secrets.
2. **Why would valid JSON still fail?** IAM policy semantics, API parameter shape, or permission evaluation can fail independently of JSON parsing.
3. **What overrides a policy allow?** Any applicable explicit deny; other applicable permission ceilings can also prevent access.
4. **What if Access Analyzer reports no findings?** Check the actual trust relationship, associations, and runtime identity flow; static validation is not an end-to-end test.
5. **What if a simulator shows a placeholder ARN?** Inspect `ResourceSpecificResults` for the individual resource decisions.
6. **How would you isolate AI workloads?** Give inference, training, and monitoring separate identities and least-privilege permissions for their respective data and APIs.

## Limitations and next iteration

- No live S3 object download, CloudWatch publish, actual role assumption, IRSA association, EKS Pod Identity Agent test, or cross-account access was performed.
- No GPU performance result or security benchmark is claimed.
- The simulated policies do not model all combinations of resource-based grants, boundaries, RCPs, SCPs, KMS, and network endpoint controls. Use real deployment testing before claiming production security.
- Next portfolio increment: add these policies as reviewed Terraform infrastructure code in the cloud-capstone phase, restrict the trust conditions to the intended EKS cluster, and validate in a disposable test environment.

**Final retention paragraph:** IAM authorizes cloud operations by evaluating the caller, requested action, resource ARN, conditions, and applicable policies. A role's trust policy controls who may assume it; a permissions policy controls what the resulting role session may do. In isolated identity-policy tests, missing allows lead to `implicitDeny`, while applicable explicit denies take precedence. On an AI platform, isolate inference, training, and monitoring through narrowly scoped workload identities, then validate at four distinct layers: JSON syntax, policy grammar, simulated decisions, and actual runtime behavior.

## Authoritative references

- [AWS IAM policy evaluation logic](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_evaluation-logic.html)
- [AWS `SimulateCustomPolicy` CLI reference](https://docs.aws.amazon.com/cli/latest/reference/iam/simulate-custom-policy.html)
- [AWS `EvaluationResult` API documentation](https://docs.aws.amazon.com/IAM/latest/APIReference/API_EvaluationResult.html)
- [AWS IAM Access Analyzer policy checks](https://docs.aws.amazon.com/IAM/latest/UserGuide/access-analyzer-reference-policy-checks.html)
- [Amazon EKS Pod Identity trust policies](https://docs.aws.amazon.com/eks/latest/userguide/pod-id-role.html)
- [Amazon EKS Pod Identity overview](https://docs.aws.amazon.com/eks/latest/userguide/pod-identities.html)
- [AWS IAM troubleshooting `AccessDenied`](https://docs.aws.amazon.com/IAM/latest/UserGuide/troubleshoot_access-denied.html)

---
