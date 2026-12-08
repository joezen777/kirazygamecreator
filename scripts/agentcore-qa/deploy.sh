#!/usr/bin/env bash
# Build the AgentCore QA runtime image and (re)deploy infra/agentcore-qa in the opensearchdev account.
#   scripts/agentcore-qa/deploy.sh [categorysolitaire-ref]     (default ref: main; baked for dependencies only,
#                                                              each run fetches its own ref)
# Steps: ECR repo -> docker build (linux/arm64) + push -> terraform plan/apply with the new image tag.
# Prints nothing that contains the account id (ECR URL, ARNs are masked).
set -euo pipefail
cd "$(dirname "$0")/../.."
export AWS_PROFILE="${AWS_PROFILE:-opensearchdev}" AWS_REGION="${AWS_REGION:-us-east-1}"
if [ "$AWS_PROFILE" = categorysolitaire ]; then echo "refusing: the categorysolitaire account never hosts AI/QA infra" >&2; exit 2; fi
CS_REF="${1:-main}"
TF="terraform -chdir=infra/agentcore-qa"
mask() { perl -pe 's/\b\d{12}\b/<ACCOUNT>/g'; }

echo "== terraform init"
$TF init -input=false -no-color >/dev/null
echo "== ECR repository"
$TF apply -input=false -no-color -auto-approve -target=aws_ecr_repository.runtime -target=aws_ecr_lifecycle_policy.runtime \
  -var "image_tag=$($TF output -raw image_tag 2>/dev/null || true)" | grep -E "Apply complete|Error" | mask
REPO=$($TF output -raw ecr_repository_url)
REGISTRY="${REPO%%/*}"

TAG="$(git rev-parse --short HEAD)-$(date -u +%Y%m%d%H%M%S)"
echo "== build image tag $TAG (categorysolitaire ref $CS_REF, linux/arm64)"
docker build --quiet --platform linux/arm64 --build-arg "CS_REF=$CS_REF" -t "$REPO:$TAG" scripts/agentcore-qa/runtime | mask
aws ecr get-login-password | docker login --username AWS --password-stdin "$REGISTRY" 2>&1 | grep -v -i warning | mask
echo "== push"
docker push --quiet "$REPO:$TAG" | mask

echo "== plan (image_tag=$TAG)"
PLAN="$(mktemp -d)/agentcore-qa.plan"
$TF plan -input=false -no-color -var "image_tag=$TAG" -out="$PLAN" | grep -E "will be|must be|Plan:|No changes|Error" | mask
if $TF show -no-color "$PLAN" | grep -q "must be replaced\|will be destroyed"; then
  echo "plan replaces or destroys something (shown above); not applying automatically. Review, then:" >&2
  echo "  terraform -chdir=infra/agentcore-qa apply -var image_tag=$TAG" >&2
  exit 3
fi
echo "== apply"
for attempt in 1 2; do
  if $TF apply -input=false -no-color "$PLAN" 2>&1 | grep -E "Apply complete|Error|error" | mask; then
    [ -n "$($TF output -raw runtime_arn)" ] && break
  fi
  # A brand-new execution role can take a few seconds to become assumable by AgentCore.
  echo "   retrying in 20 s (IAM propagation)"; sleep 20
  $TF plan -input=false -no-color -var "image_tag=$TAG" -out="$PLAN" >/dev/null
done
[ -n "$($TF output -raw runtime_arn)" ] || { echo "runtime not created" >&2; exit 1; }
echo "== deployed: runtime kirazy_qa_runtime, image $TAG (ARN and bucket: terraform -chdir=infra/agentcore-qa output)"
