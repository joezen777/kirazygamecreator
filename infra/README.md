# AWS deployment (free tier only)

Stack: EC2 t3.micro (Docker: kirocrew + oauth2-proxy) behind CloudFront (free HTTPS domain), Cognito user pool for
username/password sign-in (admin-created users), SSM Parameter Store for secrets, SSM Session Manager (no SSH).

Request path: browser → CloudFront → oauth2-proxy (Cognito OIDC) → kirocrew gateway (:5476, not published).

## Deploy from CI
1. One-time: `terraform -chdir=infra/bootstrap apply -var github_repo=OWNER/REPO -var aws_profile=PROFILE` (local state).
2. Set GitHub repo variables from its outputs: `AWS_ROLE_ARN`, `TF_STATE_BUCKET`, plus `AWS_REGION` and `TF_USERS_JSON` (`{"you@example.com":"Name"}`). Create a GitHub environment `aws` with required reviewers.
3. Run the `terraform` workflow (`apply` / `destroy`), or merge to main.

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
