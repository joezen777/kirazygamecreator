#!/usr/bin/env bash
# One-time (idempotent) setup so GitHub Actions can deploy infra/terraform via OIDC with least-privilege policies.
# Modeled on the OSSD setup-github-actions-role.sh pattern: OIDC provider + repo-scoped role + templated managed policies.
#
# Usage: infra/iam/setup-github-actions-role.sh [--profile NAME] [--repo OWNER/REPO] [--region R] [--prefix kirazy] [--set-gh-vars] [--dry-run]
#   --profile      AWS CLI profile (default: $AWS_PROFILE or opensearchdev)
#   --repo         GitHub repo allowed to assume the role (default: from `git remote origin`)
#   --set-gh-vars  also write AWS_ROLE_ARN / TF_STATE_BUCKET / AWS_REGION as GitHub repo variables via `gh`
#   --dry-run      resolve everything and print the plan, change nothing
# Nothing account-specific is stored in git: <ACCOUNT>/<REPO> placeholders are substituted into temp files at run time.
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROFILE="${AWS_PROFILE:-opensearchdev}"; REPO=""; REGION=""; PREFIX="kirazy"; SETGH=0; DRY=0
while [ $# -gt 0 ]; do case "$1" in
  --profile) PROFILE="$2"; shift 2;; --repo) REPO="$2"; shift 2;; --region) REGION="$2"; shift 2;;
  --prefix) PREFIX="$2"; shift 2;; --set-gh-vars) SETGH=1; shift;; --dry-run) DRY=1; shift;;
  -h|--help) sed -n 2,11p "$0"; exit 0;; *) echo "Unknown option: $1"; exit 1;; esac; done
[ "$PREFIX" = "kirazy" ] || { echo "Policy files are written for prefix 'kirazy'; edit them before changing --prefix."; exit 1; }

if [ -z "$REPO" ]; then
  REPO=$(git -C "$DIR" remote get-url origin | sed -E 's#^(git@github.com:|https://github.com/)##; s#\.git$##')
fi
[ -n "$REGION" ] || REGION=$(aws configure get region --profile "$PROFILE" 2>/dev/null || echo us-east-1)
ACCOUNT=$(aws sts get-caller-identity --profile "$PROFILE" --query Account --output text)
ROLE="${PREFIX}-github-actions-deploy"; BUCKET="${PREFIX}-tfstate-${ACCOUNT}"
OIDC_URL="token.actions.githubusercontent.com"; OIDC_ARN="arn:aws:iam::${ACCOUNT}:oidc-provider/${OIDC_URL}"
POLICIES=(kirazy-deploy-state kirazy-deploy-compute kirazy-deploy-edge-auth)
A=(--profile "$PROFILE" --region "$REGION")

echo "Profile=$PROFILE Region=$REGION Repo=$REPO Role=$ROLE StateBucket=${BUCKET/$ACCOUNT/<account>}"
[ $DRY -eq 1 ] && { echo "[dry-run] would: ensure OIDC provider, state bucket, role, policies: ${POLICIES[*]}"; exit 0; }
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
sub() { sed "s/<ACCOUNT>/${ACCOUNT}/g; s#<REPO>#${REPO}#g" "$1"; }

echo "[1/4] OIDC provider"
if aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$OIDC_ARN" "${A[@]}" >/dev/null 2>&1; then echo "  exists"
else aws iam create-open-id-connect-provider --url "https://${OIDC_URL}" --client-id-list sts.amazonaws.com \
       --thumbprint-list 2b18947a6a9fc7764fd8b5fb18a863b0c6dac24f "${A[@]}" >/dev/null && echo "  created"; fi

echo "[2/4] Terraform state bucket"
if aws s3api head-bucket --bucket "$BUCKET" "${A[@]}" 2>/dev/null; then echo "  exists"; else
  if [ "$REGION" = us-east-1 ]; then aws s3api create-bucket --bucket "$BUCKET" "${A[@]}" >/dev/null
  else aws s3api create-bucket --bucket "$BUCKET" --create-bucket-configuration LocationConstraint="$REGION" "${A[@]}" >/dev/null; fi
  echo "  created"; fi
aws s3api put-bucket-versioning --bucket "$BUCKET" --versioning-configuration Status=Enabled "${A[@]}"
aws s3api put-public-access-block --bucket "$BUCKET" "${A[@]}" \
  --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-encryption --bucket "$BUCKET" "${A[@]}" \
  --server-side-encryption-configuration '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'

echo "[3/4] Role $ROLE (trust limited to repo:$REPO:*)"
sub "$DIR/trust-policy.json" > "$TMP/trust.json"
if aws iam get-role --role-name "$ROLE" "${A[@]}" >/dev/null 2>&1; then
  aws iam update-assume-role-policy --role-name "$ROLE" --policy-document "file://$TMP/trust.json" "${A[@]}"; echo "  trust updated"
else aws iam create-role --role-name "$ROLE" --assume-role-policy-document "file://$TMP/trust.json" \
       --description "GitHub Actions OIDC deploy role for ${PREFIX}" --tags Key=Project,Value="$PREFIX" Key=ManagedBy,Value=manual "${A[@]}" >/dev/null; echo "  created"; fi

echo "[4/4] Managed policies"
for P in "${POLICIES[@]}"; do
  sub "$DIR/$P.json" > "$TMP/$P.json"; ARN="arn:aws:iam::${ACCOUNT}:policy/${P}"
  if aws iam get-policy --policy-arn "$ARN" "${A[@]}" >/dev/null 2>&1; then
    OLD=$(aws iam list-policy-versions --policy-arn "$ARN" "${A[@]}" --query 'Versions[?IsDefaultVersion==`false`]|sort_by(@,&CreateDate)[0].VersionId' --output text)
    [ -n "$OLD" ] && [ "$OLD" != None ] && aws iam delete-policy-version --policy-arn "$ARN" --version-id "$OLD" "${A[@]}" || true
    aws iam create-policy-version --policy-arn "$ARN" --policy-document "file://$TMP/$P.json" --set-as-default "${A[@]}" >/dev/null; echo "  $P updated"
  else aws iam create-policy --policy-name "$P" --policy-document "file://$TMP/$P.json" "${A[@]}" >/dev/null; echo "  $P created"; fi
  aws iam attach-role-policy --role-name "$ROLE" --policy-arn "$ARN" "${A[@]}"
done

ROLE_ARN="arn:aws:iam::${ACCOUNT}:role/${ROLE}"
if [ $SETGH -eq 1 ]; then
  gh variable set AWS_ROLE_ARN --body "$ROLE_ARN" --repo "$REPO"; gh variable set TF_STATE_BUCKET --body "$BUCKET" --repo "$REPO"
  gh variable set AWS_REGION --body "$REGION" --repo "$REPO"; echo "GitHub repo variables set on $REPO"
else
  echo; echo "Set these GitHub repo variables (Settings > Secrets and variables > Actions > Variables) — do NOT commit them:"
  echo "  AWS_ROLE_ARN=$ROLE_ARN"; echo "  TF_STATE_BUCKET=$BUCKET"; echo "  AWS_REGION=$REGION"   # values contain the account id: paste into GitHub only
fi
echo "Also set repo variable ALLOWED_EMAIL_DOMAIN (e.g. example.com) and create a GitHub environment named 'aws' with required reviewers."
