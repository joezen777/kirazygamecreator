# AgentCore QA runner (`scripts/agentcore-qa/`)

This folder is the **platform** half of the categorysolitaire **AgentCore Browser** QA harness variant. The **game**
half (loop, move oracle, observer prompt, Bedrock model, budgets) is
[`qa-harness-agentcore-browser/`](https://github.com/joezen777/categorysolitaire/tree/main/qa-harness-agentcore-browser)
in categorysolitaire. It sits beside two other variants there: the Playwright harness (`qa/`) and Nova Act
(`qa-harness-nova-act/`, whose runner is `scripts/nova-qa/`).

Everything runs in AWS, in the **opensearchdev** account only. The runner never uses the categorysolitaire account:

```
run.sh (Mac or Crew instance) ──invoke──▶ AgentCore Runtime: kirazy_qa_runtime (arm64 container, runtime/server.mjs)
                                              │ git fetch categorysolitaire <ref>  → node qa-harness-agentcore-browser/run.mjs
                                              │   ├─ AgentCore Browser (aws.browser.v1) ── plays the live card URL
                                              │   └─ Bedrock Converse (qwen3-vl by default) ── reads each screenshot
                                              └─ results → s3://<results bucket>/runs/<run_id>/ ──▶ run.sh downloads them
```

## Usage
```bash
scripts/agentcore-qa/deploy.sh [categorysolitaire-ref]   # once, and after changing runtime/ (build + push + terraform)
scripts/agentcore-qa/run.sh --url https://kirocrew-auto-spec-solitaire.cardbrdbx.com/ \
    [--games 1] [--max-steps 300] [--max-seconds 1500] [--device iphone-15-pro] [--input tap|drag] \
    [--model <bedrock model id>] [--ref main] [--out DIR] [--poll 30]
node --test scripts/agentcore-qa/runtime/server.test.mjs   # no-cost tests (no AWS, no Docker)
```

- **`--ref`:** the categorysolitaire branch, tag or commit to fetch the harness from (default `main`). The run records
  the resolved commit.
- **Results:** downloaded to `--out` (default `qa-results/agentcore/<run_id>/`):
  - `index.html`, `report.json`, `report.csv`: the evaluator report
  - `harness-run.json`: harness version and commit, model, counts, vision calls and tokens
  - `run.log`, `status.json`
  - `game-NN/`: screenshots, observations, provider replies, `events.jsonl`, `agentcore-session.json`
- **Exit code:** 0 when the run is DONE (any game outcome), 1 when it FAILED (see `run.log`).
- **URL:** the target must be reachable from AWS (a live card site). The in-process `--dist` hosting that Nova Act uses
  can't work here, because the browser runs in AWS.

## How a run works
1. `run.sh` calls `invoke-agent-runtime` with `{"action":"start",...}` and a fresh `runtimeSessionId`. One run uses one
   session, which runs in one microVM.
2. `server.mjs` replies at once with a `run_id` and starts the run in the background. `/ping` answers `HealthyBusy`
   while the run is going, so the session isn't reaped as idle. Limits: 15-minute idle timeout, 8-hour maximum lifetime.
3. The run itself:
   1. `git fetch --depth 1 origin <ref>` in the baked categorysolitaire clone.
   2. `node qa-harness-agentcore-browser/run.mjs ...`, which uses the execution role for AgentCore Browser and Bedrock.
   3. Upload the output folder to S3.
4. `run.sh` polls `{"action":"status"}` on the same session until DONE or FAILED, then downloads `runs/<run_id>/`.

## Infrastructure (`infra/agentcore-qa/`, separate from `infra/terraform/`)
| Resource | Notes |
|---|---|
| ECR `kirazy-qa-runtime` | Immutable tags `<git sha>-<UTC time>`, last 10 kept, scan on push |
| S3 `kirazy-qa-results-*` | Private, bucket-owner-enforced, `runs/` expire after 90 days |
| IAM role `kirazy-qa-runtime` | Trusted by `bedrock-agentcore.amazonaws.com` (this account only). Allows: ECR pull, logs/X-Ray/metrics, Bedrock InvokeModel (this region's models), AgentCore Browser sessions, S3 `runs/*` |
| `aws_bedrockagentcore_agent_runtime` `kirazy_qa_runtime` | Container, PUBLIC network (GitHub and the card sites), HTTP protocol |

- **Provider:** AWS provider 6.x (`aws_bedrockagentcore_agent_runtime`). The Kiro Crew stack stays on 5.x.
- **State:** local and gitignored. Keep a `backend_override.tf` with an absolute `path` outside any worktree; the main
  checkout keeps it at `infra/agentcore-qa/terraform.tfstate`.
- **Plans:** `deploy.sh` stops instead of applying when a plan would replace or destroy anything.
- **Cost (opensearchdev, only while a run is active):**
  - AgentCore Runtime vCPU/GB-seconds
  - AgentCore Browser session time
  - Bedrock tokens: about 1,000 input and 800 output per screenshot with qwen3-vl; two reads per move
  - S3 and ECR storage

  Idle costs nothing beyond storage. Tear down with `terraform -chdir=infra/agentcore-qa destroy`.

## Image (`runtime/Dockerfile`)
- **Base:** `node:22-bookworm-slim`, linux/arm64, which AgentCore Runtime requires. Build it on an arm64 machine or a
  buildx builder.
- **Contents:**
  - categorysolitaire cloned at build time (`CS_REF`, for its dependencies)
  - a Python venv with `qa/requirements-agentcore.txt` (the AgentCore Browser bridge)
  - Playwright at categorysolitaire's locked version. No browser download: the browser is AgentCore Browser over CDP
  - the Bedrock SDK version that `harness.json` pins
  - `server.mjs` and `@aws-sdk/client-s3`
- **Security:** no credentials in the image. It runs as the `node` user.
- **Rebuild when needed:** if a harness ref changes its dependencies (a new Playwright or Bedrock SDK pin), rebuild with
  `deploy.sh <ref>`.
