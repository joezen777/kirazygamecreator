# AGENTS.md

Standards for anyone (human or AI) working in this repo. Update this file as lessons are learned.

## Goal
Build a repo that can run a Kiro multi-agent ("swarm"/"crew") setup either:
- **Locally** on macOS in a Colima container, or
- **On AWS**, deployed via Terraform + GitHub Actions, with users signing in through Cognito (basic username/password auth).

Done when the Kiro crew instance can automatically build the first version of the game described in
https://github.com/joezen777/categorysolitaire.

Purpose: compare multi-agent autonomous coding against the other methods in categorysolitaire (vibe, steering, spec-driven) on **token usage, speed, and accuracy**. Record metrics as you go.

## Constraints
- AWS cost policy (updated 2026-12-04 by the user): spend on the `opensearchdev` account is NOT a concern (instance size, Bedrock/Nova Act/AgentCore usage are all fine there). Charges on the `categorysolitaire` account DO matter: keep anything that runs or is deployed on that account free-tier-light and don't add paid services to it without asking. Still note new paid services in the commit.
- **NEVER commit secrets, AWS account numbers, or email addresses** (anyone's, including the user's) — not in code, docs, tfvars, state, logs, commit messages, or examples. This covers access keys, tokens, passwords, client secrets, ARNs/IDs containing a 12-digit account number, and real emails.
  - Use env vars, GitHub Actions secrets/variables, or SSM Parameter Store. Terraform state, `*.tfvars` (except `example.tfvars`) and `.env` stay untracked.
  - Placeholders only: `you@example.com`, `123456789012`.
  - Enforced by `.githooks/pre-commit` (runs `scripts/check-secrets.sh`). Enable with `git config core.hooksPath .githooks`. Never bypass with `--no-verify`.
  - If something leaks: stop, tell the user, rotate the secret, and scrub history before pushing.

## AWS profiles
- `opensearchdev`: the ONLY profile for the Kiro Crew instance/infra in this repo and for any AI/model needs.
- `categorysolitaire`: only for updating the account that hosts the solitaire.cardbrdbx.com app. Never use it for Kiro Crew infra or AI; never deploy this repo's Terraform to it. Confirm with the user before changing anything there.
- 2026-12-04: the user allowed MCP servers that genuinely need AWS credentials to use the Kiro Crew secrets `CATEGORYSOLITAIRE_AWS_ACCOUNT_ID` (access key id) and `CATEGORY_SOLITAIRE_AWS_ACCOUNT_SECRET` (note the different spelling). None need them yet, so they are NOT wired. Prefer a separate least-privilege IAM user for MCP tools over these keys (they appear to be long-lived admin-level keys for the production-hosting account). Never print their values.
- Don't print the caller identity (it contains an email/account number).

## Commit standards
- Commit after **each completed task**.
- Format: `<L>: <type>: <summary> [~<N>k tokens]`
  - `L` is the authorship letter:
    - `A` — Claude did it autonomously
    - `V` — the user typed in a manual change
    - `S` — feedback/interaction between Claude and the user was required
  - `type` is a conventional-commit type (`feat`, `fix`, `docs`, `chore`, `ci`, `infra`, `test`, `refactor`).
  - `[~Nk tokens]` is the estimated tokens used for that task (rough estimate, including subagents).
- Example: `A: docs: add AGENTS.md conventions [~35k tokens]`
- Keep the Claude `Co-Authored-By` trailer when committing via Claude.

## Lessons learned
- Gemini share links (gemini.google.com/share/...) cannot be fetched by WebFetch ("Header overflow"). Paste the conversation into a local file instead.
- No `docker compose` plugin on this Mac; use plain `docker run` (see `scripts/local-up.sh`).
- zsh doesn't word-split unquoted vars; wrap loops in `bash -c`.
- Colima's Ubuntu 24.04 VM blocks user namespaces (AppArmor), so Kiro Crew's sandbox probe fails. Changing VM sysctls was denied by the auto-mode classifier — ask the user.
- Don't use `/tmp`; use the session scratchpad.
- Terraform local test: use a gitignored `backend_override.tf` with a local backend; always `terraform destroy` afterwards (CloudFront takes ~9 min to create, ~3 to destroy).
- AWS profile tokens expire hourly; re-check `aws sts get-caller-identity` before long applies.
- Pre-commit scanner ignores `.terraform.lock.hcl` and images (hash/binary false positives).
- `kirocrew run` is unattended: tool calls are refused unless allowlisted via `kirocrew config set hooks '{"auto_approve_tools":[...]}'` (see `scripts/local-up.sh`). The KAS engine names tools `shell`/`read`/`write`/`str_replace`, NOT kiro-cli names (`execute_bash` etc.) — list both. Restart the container after changing it.
- Stock Kiro Crew image lacks Node; use `local/Dockerfile` (kirocrew-node:local).
- Crew auto-approves a program *name* only if it resolves in a trusted system dir (/usr/bin etc.); `/usr/local/bin` programs (node/npm) need a human-witnessed approval, so install them under /usr in `local/Dockerfile`. Allowlist entries match tool *titles* ("Write File") and shell command text (`npm *`).
- `game-spec/TASK_PROGRESS.md` is written by Task Runner and contains tokens/elapsed; keep it for metrics.
- Headless `kirocrew run` keeps declining compound shell commands (`cd x && ...`, loops) via `name_grant` even with allowlist globs. Don't keep loosening the allowlist by trial and error; use the dashboard's per-run auto-approve toggle (TTL-bound, the documented unattended path) or ask the user to choose `gateway --approval yolo`.
- categorysolitaire QA on card branches: `schedule`/`workflow_dispatch`/`workflow_run` workflows are read from the default branch only, `pull_request` from the PR merge ref (so it would need the file on every card branch). Use main's `qa-card-branches.yml` (15-min ls-remote watcher + dispatch, state in `qa/card-qa-state.json`), not a branch-local job. Merge main changes with a `[skip ci]` subject or the board deploy fires.
- CI AWS access follows the OSSD pattern (`~/OSSD/infrastructure/iam`): `infra/iam/setup-github-actions-role.sh` + templated least-privilege policy JSONs with `<ACCOUNT>`/`<REPO>` placeholders. No AdministratorAccess. Never print or commit the resolved account id.
- AWS instance memory: idle Kiro Crew on t3.micro already uses ~740 MB RAM+swap; use t3.small (free-tier eligible on post-Jul-2025 accounts; check `describe-instance-types --filters Name=free-tier-eligible,Values=true`). `instance_type` change is in-place (stop/start, EIP kept).
- Don't use SSM Run Command for secrets (dashboard tokens): output is kept in SSM command history. Use an interactive session (`scripts/aws-crew.sh token`).
- Repo content reaches the instance via `scripts/aws-crew.sh push` (tarball inline in SSM Run Command, from git HEAD — commit first). Whole-repo archives (~500 KB, images) are too big for inline; push only `.kiro/` + `game-spec/TASK.md`.
- `aws sts get-caller-identity` output contains the account id and the user's email in the ARN; always pipe through a mask (or `>/dev/null`) instead of printing.
- Local Mac lacks `session-manager-plugin` by default (`brew install --cask session-manager-plugin`); Run Command works without it, interactive sessions don't.
- Product-owner role adopted (`.kiro/agents/product-owner.json`). Its support docs live in `.kiro/pdlc/` (NOT `.kiro/steering/`) so build sessions don't pay their token cost; keep the benchmark's always-loaded steering unchanged unless deliberately testing it.
- In zsh, `P="--profile x"; aws $P ...` passes one arg ("Unknown options"); use `AWS_PROFILE=x` inside `bash -c`.
- Deleting the GitHub OIDC identity provider silently breaks every OIDC deploy role (trust still references its ARN). Re-creating it with the same URL restores the same ARN; check `aws iam list-open-id-connect-providers` first when Actions cannot assume a role.
- Kiro Crew gateway auth (0.14.1): only its own token; `kirocrew token` works only inside the kirocrew container (local secret + peer check), and links are re-usable within their 5-min window. Behind a proxy, the cookie is `Secure` only if the proxy is a loopback peer: run proxies in the gateway's network namespace (pause-container pattern, `infra/terraform/files/auth-up.sh.tftpl`).
- Containers joined with `--network container:X` keep a dead namespace when X is recreated; give the namespace to a pause container and recreate the joiners if it changes.
- `user_data_replace_on_change = true` would replace the instance (Kiro login + workspace lost) on any boot-script edit. Use `false` + a multipart `scripts-user always` script (idempotent), and delete stale `/var/lib/cloud/instance/scripts/*` (cloud-init re-runs old parts).
- EC2 user_data is capped at 16 KB; gzip the embedded files, not the whole user_data (`user_data_base64` + gzip gives a perpetual plan diff).
- Never `set -x` in boot scripts that read secrets; pass secrets to containers via root-only config files, not flags/env (`docker inspect` shows both). Verify with a grep of logs/journal/inspect/console for the actual values.
- oauth2-proxy + Cognito sessions are ~8 KB of split cookies: nginx in front needs `large_client_header_buffers`/`proxy_buffer_size` 32k, and `absolute_redirect off` behind CloudFront.
- This AWS account auto-tags resources with `CreatorName` (an email): provider `ignore_tags` keeps it out of plans/CI logs. Mask `terraform plan` output anyway.
- Self-sign-up domain gating: reject in a pre-sign-up Lambda but never auto-verify; the emailed code is the proof of inbox ownership.
- `aws_instance.ami` comes from the "latest AL2023" SSM parameter: keep `lifecycle { ignore_changes = [ami] }` or a new AMI release silently plans an instance replacement. Always read the plan for `must be replaced` before applying to the live stack.
- Per-repo GitHub deploy keys live in the container (`scripts/aws-crew.sh deploy-key <repo>`); clone via host alias `git@github.com-<repo>:OWNER/<repo>.git` into `~/workplace/<repo>`. Default project for Crew chats: `kirocrew config set dashboard.default_project <path>` (set on the instance to the categorysolitaire clone). Branch naming in categorysolitaire is `<tool>.<model>.<style>` (ours: `kirocrew.auto.spec`).
- 2026-12-04: instance resized to c5.2xlarge (8 vCPU/16 GB, ~$0.34/h, NOT free tier) at the user's explicit request for a deadline; revert with `terraform apply -var instance_type=t3.small` (in-place stop/start, ~2 min) when done. Keep the tfvars/backend_override local files.
- MCP servers are declared in `local/crew-mcp.json` (pinned, standard `mcpServers` format) and installed with `scripts/aws-crew.sh mcp` into the container's `~/.kiro/crew/mcp.json`. `awslabs.terraform-mcp-server@1.0.18` breaks on mcp 2.x unless run with `--with "mcp<2"`, and is yanked on PyPI in favor of HashiCorp's terraform-mcp-server. Smoke-test MCP servers by piping an `initialize` JSON-RPC line into `uvx <pkg>`.
- categorysolitaire deploy builds each listed branch at its root with `npm run build` and aborts everything on one failure; Kiro Crew's branch is added with `buildDir: 'app', optional: true` (main commit 93e443e). Deploy runs only on push to main/gemini.antigravity.vibe or manual dispatch; use `[skip ci]` on main commits that must not deploy. Push to that repo from the Mac with `git -c credential.helper='!gh auth git-credential' push` (user's own gh login; don't change global git config).
- Kiro Crew 0.14.1 Workflows: Python `META` + `async def workflow(ctx)`; `ctx.agent(..., agent=<role>, cwd=, schema=)` picks the role per step; `ctx.parallel` fans out. `ctx.approve`/`ctx.send_message` ports are NOT wired (gates = run boundaries). Steps run AUTO_APPROVE (deny floor only), so `name_grant` no longer blocks compound shell commands there. No CLI: install via `WorkflowDefinitionLibrary` (scripts/pipeline-setup.sh), launch with `/workflow <name> …` in chat. See docs/pipeline.md.
- Workflow step sessions have no git identity: commit with `git -c user.name=kirocrew -c user.email=kirocrew@example.invalid commit`.
- Files `docker cp`'d into `~/.kiro/agents` keep the host uid; overwrite with `cp --remove-destination`.
- The qa-player harness always runs from a separate clone of categorysolitaire `origin/main` (`~/workplace/qa-harness`), never pinned, never from a crew branch.
- Instance role has `bedrock:*`, `nova-act:*`, `bedrock-agentcore:*` (policy `ai-services-full`, user-requested, billed when used). Verified from the host; the kirocrew container CANNOT reach the instance role (IMDS blocked, no aws cli), so Crew agents/MCP tools need other credentials. Never plan/apply `infra/terraform` without `instance_type = "c5.2xlarge"` in the untracked terraform.tfvars (default is t3.small) and prefer `-target` for IAM-only changes; `user_data` is now ignored by Terraform to avoid accidental instance stop/start.
- Crew container now has AWS CLI v2 + boto3 and can use the instance role (metadata hop limit raised to 2, user-requested; verified: bedrock/nova-act/agentcore calls work inside the container). Instance role also has `iam:PassRole` limited to bedrock/bedrock-agentcore. Consequence: every container (and any agent) can use that role AND read the login proxy's SSM secrets. To close later: set hop limit back to 1 and give the AgentCore MCP its own scoped keys. The live installs are in the container layer; `local/Dockerfile` has them for the next rebuild. Not yet verified: calls from inside Crew's sandboxed agent shell (test in a chat).
- pdlc-pipeline `approve`/`build` now run a read-only preflight (default repo = ~/workplace/categorysolitaire; spec chosen by slug or the only spec; branch = repo's current non-main branch) and stop with paste-ready commands instead of failing deep in the run. Workflow scripts have no file/shell primitive (only `ctx.agent`), so checks must be agent steps. After editing `.kiro/workflows/pdlc-pipeline.py`: commit, `scripts/aws-crew.sh push`, then `scripts/aws-crew.sh workflow` to re-save it into the Crew library.
- 2026-12-04: instance back to t3.small (free-tier eligible) at the user's request; `terraform.tfvars` (untracked) pins `instance_type = "t3.small"`. Use a regex/python (not `sed 's/^instance_type = /'`) to edit it: the file uses aligned spacing. Bedrock/Nova Act/AgentCore policy and IMDS hop limit 2 are unchanged.
- Product-owner can now start jobs: on an explicit "approve" in chat it records `- G1 spec: approved ...` and calls the Crew MCP tool `workflow_run` (workflow `pdlc-pipeline`, input `build <slug> repo=... task=... branch=...`), then tracks it with `workflow_status`. Only `@kirocrew-core/workflow_run|workflow_status|workflow_library_list` are pre-approved. `workflow_run` can also run arbitrary `source`/`intent`; that restriction is prompt-level only (not enforced), so review if roles get broader access. Untested end to end until the first chat-launched run.
- 2026-12-07: instance resized to m7i-flex.large (2 vCPU/8 GB, API reports FreeTierEligible=true) at the user's request; cheaper alternatives checked: t3a.large (~$0.075/h), c7i-flex.xlarge (4 vCPU/8 GB, not free tier). All in-place stop/start, ~1-3 min, Kiro login survives. `terraform.tfvars` (untracked) pins the type.
- GitHub pushes that touch `.github/workflows/*` need the `workflow` scope on the user's gh token (`gh auth refresh -h github.com -s workflow`, interactive). git may still send a cached older token: push with `git -c credential.helper= -c credential.helper='!gh auth git-credential' push ...` (empty value resets the helper list). Fast-forward the Crew clone afterwards (`git merge --ff-only`) so its next push doesn't diverge.
- categorysolitaire board: a card that CI should no longer build stays on the board as a *frozen* card (`experiments/kirocrew-auto-spec/results.json`, `frozen: true`, `liveUrl`). Its domain mapping survives because `mergeDomainSettings` keeps existing sub-domains. Collect its stats once with `scripts/measure-frozen-card.mjs`. Card screenshots: `npm run screenshots` → `screenshots/cards/` (commit them).
- categorysolitaire now has AGENTS.md on main and on all 12 app branches (2026-12-07) with the branching rules: change branches `change/<app-branch>/<topic>` (never `<app-branch>/<topic>`, which collides with the branch ref), merged back into the SAME app branch via PR, never an app branch into main or another app branch; board/deploy/QA work via `change/main/<topic>`. Our Kiro pipeline still names worktree branches `<branch>-impl`/`-qa`; align it if the user wants. Pushing AGENTS.md to a branch moves its tip (frozen cards are pinned by resultSha so evidence is unaffected).
- categorysolitaire board v2 (PR #10, 2026-12-08): `config/app-branches.json` is the only app-branch list (deploy board, QA watcher/planner, screenshots, tests read it via `scripts/lib/app-config.mjs`); add an app = one config entry + a `<branch>/first` tag. Card backs have one row per `<app-branch>/*` tag, range (prevTag..tag] (first: `merge-base(tag, origin/main)..tag`), cached in `state/cards-state.json` by tag+sha+range start. The deploy is incremental: frozen apps never build, an unchanged tip reuses its cache, a docs-only tip move (`*.md`, `.github/`, outside appDir) doesn't redeploy, and only a code change rebuilds and redeploys that Amplify branch. The deploy workflow commits the state back with `[skip ci]`. Merge board PRs with `gh pr merge --merge --subject "... [skip ci]"` so the merge doesn't auto-deploy.
- Writing a CRLF file with Python text mode silently converts it to LF (a 1000-line diff); re-encode with `newline=''`. Theme colours are WCAG-AA tested; Claude terracotta #C15F3C with white fails (4.2:1), so use #B4532F.
