#!/usr/bin/env bash
# Day 76 IAM: read-only AWS policy simulations. No IAM roles or cloud resources created.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
P="$ROOT/policies"

printf '\n[1] Inference: actions on model weights\n'
aws iam simulate-custom-policy \
  --policy-input-list "$(cat "$P/inference-policy.json")" \
  --action-names s3:GetObject s3:PutObject s3:DeleteObject \
  --resource-arns arn:aws:s3:::ai-infra-models/models/qwen/model.safetensors \
  --query 'EvaluationResults[].{Action:EvalActionName,Decision:EvalDecision}' \
  --output table

printf '\n[2] Inference: resource-level isolation\n'
aws iam simulate-custom-policy \
  --policy-input-list "$(cat "$P/inference-policy.json")" \
  --action-names s3:GetObject \
  --resource-arns \
    arn:aws:s3:::ai-infra-models/models/qwen/model.safetensors \
    arn:aws:s3:::ai-infra-models/training-data/dataset.csv \
    arn:aws:s3:::ai-infra-models/checkpoints/epoch-10.pt \
    arn:aws:s3:::ai-infra-models/logs/inference.log \
  --query 'EvaluationResults[].ResourceSpecificResults[].{Resource:EvalResourceName,Decision:EvalResourceDecision}' \
  --output table

printf '\n[3] Training: nine action/resource decisions\n'
for resource in models/qwen/model.safetensors training-data/dataset.csv checkpoints/epoch-10.pt; do
  printf 'Resource: %s\n' "$resource"
  aws iam simulate-custom-policy \
    --policy-input-list "$(cat "$P/training-policy.json")" \
    --action-names s3:GetObject s3:PutObject s3:DeleteObject \
    --resource-arns "arn:aws:s3:::ai-infra-models/$resource" \
    --query 'EvaluationResults[].{Action:EvalActionName,Decision:EvalDecision}' \
    --output table
done

printf '\n[4] Monitoring: allowed and denied namespaces\n'
for ns in AIInfrastructure OtherApplication; do
  printf 'Namespace: %s\n' "$ns"
  aws iam simulate-custom-policy \
    --policy-input-list "$(cat "$P/monitoring-policy.json")" \
    --action-names cloudwatch:PutMetricData \
    --resource-arns '*' \
    --context-entries "ContextKeyName=cloudwatch:namespace,ContextKeyValues=$ns,ContextKeyType=string" \
    --query 'EvaluationResults[].{Action:EvalActionName,Decision:EvalDecision}' \
    --output table
done

printf '\n[5] Conflict: explicit deny overrides allow\n'
aws iam simulate-custom-policy \
  --policy-input-list "$(cat "$P/inference-policy.json")" "$(cat "$P/explicit-deny-policy.json")" \
  --action-names s3:GetObject \
  --resource-arns \
    arn:aws:s3:::ai-infra-models/models/qwen/model.safetensors \
    arn:aws:s3:::ai-infra-models/models/qwen/config.json \
  --query 'EvaluationResults[].ResourceSpecificResults[].{Resource:EvalResourceName,Decision:EvalResourceDecision}' \
  --output table

printf '\n[6] Broken ARN: bucket vs object\n'
aws iam simulate-custom-policy \
  --policy-input-list "$(cat "$P/broken-resource-policy.json")" \
  --action-names s3:GetObject \
  --resource-arns arn:aws:s3:::ai-infra-models/models/qwen/model.safetensors \
  --query 'EvaluationResults[].{Action:EvalActionName,Decision:EvalDecision}' \
  --output table
