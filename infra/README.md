# AWS deployment (free tier only)

Stack: EC2 t3.small (`instance_type`) (Docker: kirocrew + nginx + oauth2-proxy in one network namespace) behind
CloudFront (free HTTPS domain), a Cognito user pool with **self-sign-up limited to `@allowed_email_domain`** (pre-sign-up
Lambda + emailed verification code), SSM Parameter Store for secrets, SSM Session Manager (no SSH).

Request path: browser → CloudFront (+ origin-secret header) → nginx → oauth2-proxy (Cognito OIDC) → kirocrew gateway
(127.0.0.1:5476). A login broker turns the Cognito login into a Crew session, so users never handle a Crew token.
Details, tests, risks: [docs/auth-proxy.md](../docs/auth-proxy.md).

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
2. Also set repo variable `ALLOWED_EMAIL_DOMAIN` (e.g. `example.com`; becomes `TF_VAR_allowed_email_domain`) and create
   a GitHub environment `aws` with required reviewers. Users are **not** in Terraform; see `scripts/crew-users.sh`.
   Re-run the setup script after pulling policy changes (the auth proxy added Lambda, log-group, Cognito-group and
   EC2 stop/start permissions, all scoped to `kirazy-*`).
3. Run the `terraform` workflow (`apply` / `destroy`), or merge to main.
   If a step fails with AccessDenied, add the action to the matching `infra/iam/*.json` and re-run the script.

## Deploy locally (test)
```bash
cd infra/terraform
printf 'terraform {\n  backend "local" {}\n}\n' > backend_override.tf   # gitignored
cp example.tfvars terraform.tfvars   # gitignored: set aws_profile and allowed_email_domain
terraform init -reconfigure && terraform apply
# ... test ...
terraform destroy     # always tear down test stacks when done
```

## Operating the instance (`scripts/aws-crew.sh`, all over SSM)
The bootstrap builds `local/Dockerfile` on the instance (Node 24 under `/usr`) and applies the same Task Runner
allowlist as local runs (`local/crew-hooks.json`, shared with `scripts/local-up.sh`). Nothing beyond that is auto-approved.
```bash
brew install --cask session-manager-plugin   # once, for shell/login/token
scripts/aws-crew.sh push      # copy .kiro/ + game-spec/TASK.md (git HEAD) to /workspace/repo, git-init it, install agents
scripts/aws-crew.sh login     # one-time interactive Kiro sign-in (= sudo docker exec -it kirocrew kiro-cli login)
scripts/aws-crew.sh status    # containers, free -m, docker stats, kirocrew doctor
scripts/aws-crew.sh reload    # re-run the auth layer (after changing allowed_email_domain)
scripts/aws-crew.sh auth-logs # broker / oauth2-proxy / nginx logs (contain emails: don't paste them)
scripts/aws-crew.sh shell     # plain SSM shell
scripts/crew-users.sh add|disable|delete|reset|show|list ...   # Cognito users (email as a runtime argument)
```
Workspace delivery: the GitHub remote isn't pushed yet, so `push` sends a ~15 KB tarball inline in an SSM Run Command
(no S3 bucket, no extra IAM). The token is minted over an interactive session, not Run Command, so it isn't stored in
SSM command history. Pull results back with `scripts/aws-crew.sh shell` + `git -C /opt/kirazy/repo log` (or a git bundle).

## Verified (2026-12-04, auth proxy)
Applied in place on the running stack (no instance replacement): self-sign-up + pre-sign-up Lambda, TOTP optional,
origin secret, nginx/oauth2-proxy/broker in one namespace, Secure Crew cookies, WebSocket through CloudFront, secrets
rotated and absent from logs/inspect/console. Results table in docs/auth-proxy.md.

## Verified (2026-12-04)
Apply 16 resources; Node 24 image built on boot; `kirocrew doctor` sandbox backend `namespace`, ready; allowlist applied;
`push` git-inits /workspace/repo and installs 5 agents; t3.micro -> t3.small resize in place (~2 min).

## Verified (2026-12-03)
Apply (16 resources, ~9 min, CloudFront is the slow part), `/ping` 200, `/` → 302 to Cognito hosted UI, containers healthy,
inner sandbox active on Amazon Linux, destroy clean.

## Known limitations / caveats
- Every admitted user is the Crew owner and shares one Kiro sign-in (Crew has no roles yet); see docs/auth-proxy.md.
- CloudFront→EC2 is plain HTTP (origin secret header, not encryption); CloudFront VPC origins would fix it (spike).
- A `user_data` change stops/starts the instance (no replacement); the boot script is idempotent and runs every boot.
- t3.micro (1 GB) swaps at idle (~740 MB RAM+swap before any session); t3.small (2 GB) idles at ~940 MB with no swap. Free-tier eligibility depends on account age (new accounts: credit-based Free plan, t3.small eligible; older accounts: t3.micro only, set `-var instance_type=t3.micro -var swap_gb=4`).
- Public IPv4 (the EIP) is billed $0.005/h even while attached, unless covered by free-tier/credits.
- CloudFront 1 TB/mo, Cognito 10k MAU, EBS 30 GB, SSM standard params are free-tier; EIP is free only while attached.
