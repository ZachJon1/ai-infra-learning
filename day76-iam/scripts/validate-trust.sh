#!/usr/bin/env bash
# IAM Access Analyzer policy validation: does not create IAM roles.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
for name in pod-identity-trust broken-trust; do
  printf '\nValidation for %s.json\n' "$name"
  aws accessanalyzer validate-policy \
    --policy-document "file://$ROOT/policies/$name.json" \
    --policy-type RESOURCE_POLICY \
    --validate-policy-resource-type AWS::IAM::AssumeRolePolicyDocument \
    --output json
done
