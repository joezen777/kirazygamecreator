# AWS deployment (free tier only)

Stack: EC2 t3.micro (Docker: kirocrew + oauth2-proxy) behind CloudFront (free HTTPS domain), Cognito user pool for
username/password sign-in (admin-created users), SSM Parameter Store for secrets, SSM Session Manager (no SSH).

Request path: browser → CloudFront → oauth2-proxy (Cognito OIDC) → kirocrew gateway (:5476, not published).

## Deploy from CI
1. One-time, from a machine with admin-ish AWS access (idempotent; re-run to update policies):
   ```bash
   infra/iam/setup-github-actions-role.sh --profile <aws-profile> --repo OWNER/REPO --dry-run   # review
   infra/iam/setup-github-actions-role.sh --profile <aws-profile> --repo OWNER/REPO --set-gh-vars  # needs `gh auth login`
   ```
   It creates: GitHub OIDC provider, versioned/encrypted S3 state bucket, role `kirazy-github-actions-deploy`
   (trust limited to `repo:OWNER/REPO:*`), and three least-privilege policies (`kirazy-deploy-state|compute|edge-auth`,
   templated in `infra/iam/*.json`; account id is substituted at run time, never committed).
   Without `--set-gh-vars` it prints `AWS_ROLE_ARN`, `TF_STATE_BUCKET`, `AWS_REGION` to paste into GitHub repo variables.
2. Also set repo variable `TF_USERS_JSON` (`{"you@example.com":"Name"}`) and create a GitHub environment `aws` with required reviewers.
3. Run the `terraform` workflow (`apply` / `destroy`), or merge to main.
   If a step fails with AccessDenied, add the action to the matching `infra/iam/*.json` and re-run the script.

## Deploy locally (test)
```bash
cd infra/terraform
printf 'terraform {\n  backend "local" {}\n}\n' > backend_override.tf   # gitignored
terraform init -reconfigure && terraform apply -var aws_profile=PROFILE -var 'users={"you@example.com"="Name"}'
# ... test ...
terraform destroy -var aws_profile=PROFILE     # always tear down when done
```
Then sign Kiro in once: `aws ssm start-session --target <instance_id>` → `sudo docker exec -it kirocrew kiro-cli login`.

## Verified (2026-12-03)
Apply (16 resources, ~9 min, CloudFront is the slow part), `/ping` 200, `/` → 302 to Cognito hosted UI, containers healthy,
inner sandbox active on Amazon Linux, destroy clean.

## Known limitations / caveats
- The kirocrew gateway has its own token (`kirocrew token`); Cognito gates network access but doesn't yet inject that token. Admins mint a link via SSM.
- t3.micro (1 GB + 2 GB swap) is tight for the embedding model; free-tier eligibility depends on account age (new accounts use credits).
- CloudFront 1 TB/mo, Cognito 10k MAU, EBS 30 GB, SSM standard params are free-tier; EIP is free only while attached.
