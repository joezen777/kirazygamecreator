# PDLC pipeline (Kiro Crew Workflow `pdlc-pipeline`)

Product owner -> architect -> visual designer -> coder + test writer (parallel) -> integrate/fix loop -> reviewer -> build -> Nova Act QA player.
Each hop hands over **files**. The workflow script only passes paths and status values between steps (structured `schema=` replies).
Source: `.kiro/workflows/pdlc-pipeline.py`. Roles: `.kiro/agents/*.json`.

```
 user ──/workflow … spec──▶ [product-owner] ─▶ <spec>/TASK.md ──▶ STOP: G1 (human types `approve`)
                                                            │
 user ──/workflow … approve─▶ [product-owner] records G1 ───┘
            ▼
 [architect] ─▶ <spec>/design/architecture.md (Components, Interfaces, Plan, AC map)   BLOCKED if no G1 / open questions
            ▼
 [visual-designer] ─▶ <spec>/design/visual/ (tokens.json, theme.md, layout.md, a11y.md, *.svg)
            ▼
 [implementer: prepare] git: cut <work> = feature/<app>/<slug> from the app branch, commit spec+design,
             core.hooksPath scripts/hooks if the target has scripts/hooks/commit-msg,
             worktrees <wt>/<slug>-impl (branch <work>-impl) and <wt>/<slug>-qa (branch <work>-qa)
            ▼                         ctx.parallel
 [implementer] app/ code (impl wt)  ‖  [qa-verifier] app/**/*.test.ts from AC map only (qa wt)
            ▼
 [implementer: integrate] git merge --no-ff <work>-impl, then <work>-qa (on <work>), npm ci && npm run build && npm test ─▶ <spec>/progress/verify.md
     FAIL ─▶ [qa-verifier] disputed tests (only if disputes) ─▶ [implementer] fix ─▶ max 3 rounds, then BLOCKED
            ▼
 [reviewer] git diff <app>...<work> ─▶ <spec>/progress/review.md   REQUEST_CHANGES ─▶ 1 implementer fix round
            ▼
 [qa-player] npm ci && npm run build, then ONE command: python3 /workspace/repo/scripts/nova-qa/run.py --dist app/dist
             (hosts dist in-process on 127.0.0.1; Amazon Nova Act plays at iPhone 15 Pro size, instance role auth)
             ─▶ <spec>/progress/qa-report.md, report.json, screens/, nova-act-logs/, metrics/results.md row
             BUILD_FAILED ─▶ BLOCKED (not merged); INCOMPLETE is a valid result and does not block
            ▼
 [qa-player] commits qa-report on <work> (only on feature/ or hotfix/ branches)   (play=skip skips this stage)
            ▼
 [implementer: merge] commit leftover progress files on <work>, git checkout <app>, git merge --no-ff <work>
            ▼
 MERGED_LOCALLY (not pushed; push/PR and release to a public subdomain = human steps, below)
```
`<spec>` = the TASK.md's folder (default `game-spec/<slug>`). `<wt>` = `~/workplace/kirazy-pipeline-wt`.
`<app>` = the app branch (`branch=`, else the repo's current branch, or `<app>` of a current `feature/<app>/<topic>`); main/master stop the run at preflight. `<work>` = `feature/<app>/<slug>` (`type=hotfix` gives `hotfix/<app>/<slug>`).

## Repo standards (branches, commits, tags)
Crew agents follow the categorysolitaire AGENTS.md. One block, `.kiro/standards/repo-standards.md`, is the source; `python3 scripts/sync-standards.py` copies it into every role prompt (plus a one-line role limit) and into `STANDARDS`, which starts the workflow's `CONTRACT` (every step). Every role also lists `file://AGENTS.md`, so the target repo's own AGENTS.md is loaded when it exists. `python3 scripts/test-standards.py` (no credits) checks the sync and drives the workflow with a fake ctx to check branch names, `--no-ff` merges and commit subjects.
- Commits made by steps: `<tokens>_<description>` (the step's own estimate, or `unknown_`). Scripted commits: prepare = sum of the po:g1/architect/visual-designer estimates (`unknown_` with `from=build`), merge = the reviewer's estimate.
- Merges: git's default `Merge branch 'feature/<app>/<slug>...'` subjects, always `--no-ff`. Never main, never push, never tags.
- Enforced in code: no main/master target, slug/app-branch/type validation, the exact git commands of prepare/merge. Instructed only: the agents' own commit subjects and token estimates (unless the target repo's commit-msg hook rejects them).

Extra args: `type=hotfix`, `from=build` (reuse an existing design/, skip architect + visual designer), `play=skip` (skip the Nova Act QA play; the categorysolitaire QA player still runs after the merge is pushed), `max_acts=`, `max_seconds=` (QA budgets).

## Install (no container restart)
- AWS: `scripts/aws-crew.sh push && scripts/aws-crew.sh personas && scripts/aws-crew.sh workflow`
- Local: `scripts/local-pipeline.sh`

`workflow` does the following:
- Copies the roles into the container.
- Seeds `~/workplace/kirazy-pipeline`.
- Keeps `~/workplace/qa-harness` as a separate public clone of categorysolitaire **main** (its Playwright version pins the Nova Act venv's Playwright, so both share one Chromium build).
- Creates/updates the Nova Act venv `~/.venvs/nova-act` (pinned `nova-act` SDK; isolated from Kiro Crew's own Python packages).
- Installs Chromium and its libraries. The libraries go in live as root; `local/Dockerfile` bakes them in on the next rebuild.
- Enables the Workflows app.
- Saves the script to the Crew library.

## Launch: business user, end to end
Type in any dashboard chat (Crew dashboard → new chat):

**A. Run the existing spec in the user's clone (branch `kirocrew.auto.spec`):**
```
/workflow pdlc-pipeline approve auto-spec repo=/home/kirocrew/workplace/categorysolitaire task=experiments/kirocrew-auto-spec/TASK.md branch=kirocrew.auto.spec
```
- `approve` is the human G1 decision. It adds the `## Sign-off` line, then runs every stage.
- Use `build` instead of `approve` once G1 is already recorded.

**B. New idea from scratch:**
1. Either chat with persona **Product Owner** (`crew-product-owner`, interactive questions), or type `/workflow pdlc-pipeline spec <slug> <request in plain words>`.
2. Read the gate card and `<repo>/game-spec/<slug>/TASK.md`.
3. Type `/workflow pdlc-pipeline approve <slug>`. For another repo, add `repo=… branch=…`.

**C. QA any installed version only:** `/workflow pdlc-pipeline play <slug> <url>`. The URL can be localhost or a deployed subdomain. Optional `out=<dir>`, `max_acts=<n>` (25), `max_seconds=<s>` (900).

Progress: the sidebar's **Workflows** page (`/workflows`) shows the phase, each agent step with its label (`architect`, `coder`, `unit-tests`, `integrate`, `fix:2`, `review`, `qa-player`), its last tool, and the final JSON result: `MERGED_LOCALLY` / `BLOCKED` (stage + reason + next) / `AWAITING_G1`. Credits: `kirocrew usage --by session` (steps are `wf:<run>:<n>` sessions).

## QA player: Amazon Nova Act (scripts/nova-qa/run.py)
The first Crew QA run (2026-12-04) played nothing: the step's shell tool refused `vite preview` ("appears to start a
server"). The QA stage now runs ONE foreground command. That command hosts `app/dist` inside its own process on
127.0.0.1 and plays the game with **Amazon Nova Act**, the AWS browser-agent service: us-east-1 only, workflow definition
`kirazy-qa-player`, model `nova-act-latest`. It authenticates with the EC2 instance role, so no keys are involved.
- **Device:** iPhone 15 Pro, 393x852 at DPR 3, mobile, touch emulation, iOS Safari user agent. The SDK sets window size and
  UA; CDP emulation on the SDK's page adds DPR, mobile and touch. See `scripts/nova-qa/README.md`.
- **Harness (game rules) vs runner (platform):** the rules, act prompts, reply schemas, evidence patterns, device,
  budgets and report format live in categorysolitaire `qa-harness-nova-act/`. That folder is the Nova Act variant of its
  QA harness; the Playwright harness in `qa/` is a separate, independent variant. This repo keeps only the runner,
  which owns the AWS account (opensearchdev), the browser and the host. The runner reads the harness from
  `~/workplace/qa-harness/qa-harness-nova-act` (origin/main clone, refreshed by pipeline-setup) and records
  `harness <version>@<commit>` in every report. A missing or invalid harness is BLOCKED before any AWS call.
- **Acts:** one orientation act, then one act per legal move, following the harness rules (tap-to-move). After each act
  the runner reads the DOM for the win text, the score, and console errors.
- **Outcomes:** WIN / INCOMPLETE / BLOCKED / BUILD_FAILED. Confirmed findings need DOM or console evidence; the agent's
  anomaly notes are *suspected* findings.
- **Cost:** $4.75 per agent hour. No token counts are returned. The report records acts, steps, agent seconds and the
  estimated cost.
- **By hand:**
  - In the container (`scripts/aws-crew.sh shell`, then `sudo docker exec -it kirocrew bash`):
    `python3 /workspace/repo/scripts/nova-qa/run.py --dist <repo>/app/dist --slug <slug> --out ~/workplace/nova-qa-runs/<slug> --max-acts 25 --timeout 900`
    (or `--url https://...`; `--smoke` runs a 1-act self-test).
  - From a Crew chat: `/workflow pdlc-pipeline play <slug> <url>`. The full pipeline runs the same command on the
    freshly built `app/dist`.
- **Tested 2026-12-08 in the AWS container (runner run directly, not through a workflow step):**
  - Smoke: SMOKE_OK, 1 act, 2 steps, about 13 s, about $0.01. Viewport 393x852, DPR 3, 5 touch points, iPhone UA.
  - Real run on a copy of the Kiro Crew build (`kirocrew.auto.spec`, dist from 2026-12-04, `--max-acts 25 --timeout 900`):
    - Outcome **INCOMPLETE**: 25 acts, 113 steps, 598 s, about 592 agent-seconds (about $0.78). DOM score 0 at the end
      (no category completed).
    - Two acts hit the 15-step cap. The agent often misnamed item cards as "title" cards.
    - Four suspected findings: title cards refused by foundation slots, and a category not completing.
    - Two console 404s.
    - The page's layout viewport was 402x870, not 393x852: content overflows the iPhone width, so mobile Chrome zooms
      out. The runner now reports this as a confirmed finding and logs the URLs of failed HTTP responses.
- **Not tested:** the qa-player step itself inside a Crew workflow session (the runner was tested directly in the
  container). If the step's tool policy refuses the command, the step reports BLOCKED with the refusal; nobody works
  around it.

## QA harness variant: AgentCore Browser (scripts/agentcore-qa/)
A third QA variant, independent of the pipeline's Nova Act stage. It runs the categorysolitaire Playwright evaluator
loop (code lists, chooses and judges every move, with rule IDs, and stops on `POLICY_EXHAUSTED`) entirely in AWS:
- **Runtime:** AgentCore Runtime `kirazy_qa_runtime` hosts the loop.
- **Browser:** AgentCore Browser plays the live card URL.
- **Eyes:** a Bedrock vision model (default `qwen.qwen3-vl-235b-a22b`) reads each screenshot.

Game half: categorysolitaire `qa-harness-agentcore-browser/`. Platform half: `scripts/agentcore-qa/` and
`infra/agentcore-qa/` (its own Terraform stack, opensearchdev only). Usage, infrastructure and cost are in
`scripts/agentcore-qa/README.md`. Bedrock returns token counts, so these runs record vision tokens per game.

## Gates
- **G1 spec**: only a human launch with `approve` (or the PO chat on an explicit "approve") records it. The architect refuses unapproved specs.
- **BLOCKED**: any stage returns BLOCKED and the run ends with a reason and the next command. Fix loop: at most 3 build/test rounds, plus 1 review-fix round.
- **Push / PR**: never executed here. A human pushes the app branch (or opens a PR from `feature/<app>/<slug>`); the categorysolitaire QA player then runs at 393x852.
- **Release (G3, force_approval)**: never executed here. To publish `<branch>-solitaire.cardbrdbx.com`, a human adds `{ sourceRef: 'origin/<branch>', deployBranch: '<branch-with-dashes>', label: '…' }` to `config.branches` in categorysolitaire `scripts/deploy-amplify-board.mjs` and pushes to `main` (GitHub Actions deploys). This touches production; do it only by hand.

Kiro Crew 0.14.1 does not wire `ctx.approve` / `ctx.send_message` for workflows. That is why each gate is a run boundary, not an in-run prompt.

## Mechanism (why a Workflow)
- `ctx.agent(prompt, agent=<role>, cwd=…, schema=…)` runs each step with the named role spec, in a fresh isolated session.
- `ctx.parallel` provides the fan-out.
- The script is static-validated (`kiro_crew.workflows.validate`) and saved in the versioned library.
- The Task Runner + personas fallback was not needed.

Approvals: workflow steps run with `ToolApprovalPolicy.AUTO_APPROVE`. Only the deny floor applies (builtin deny patterns, sensitive paths, `hooks` deny rules). So compound shell commands are **not** stopped by the `name_grant` / allowlist prompt that blocked headless `kirocrew run`; the dry run's `git … && …` commands ran. The allowlist was not widened and yolo was not enabled. The consequence: role `permissions` and the instructions in prompts are the only per-role scope. Whether KAS enforces the `permissions.rules` in a workflow step is **untested**.

## Metrics and tokens
- Per step: credits via `kirocrew usage --by session` and the run events (elapsed per step).
- Per play: `metrics/results.md` row in the target repo (date, slug, target, outcome, findings, player = Nova Act model, acts/steps/seconds/~$ and workflow run id).
- Token cost: about 8-10 sessions per run, plus 2 for each extra fix round. Each session pays its role prompt (~300-600 tokens) and the step prompt (~150-400 tokens). The prepare step is a small fixed-overhead session (~1 turn). The visual-designer adds one session per run.

## Tested vs not tested (2026-12-04, local Colima container, toy spec `footer-dryrun`)
- Tested:
  - Script and agent validators pass (8 specs, 0 problems).
  - Library install and API launch work.
  - **spec**: the PO wrote TASK.md (5 ACs) and the run stopped at G1.
  - **approve**: G1 recorded → architect wrote architecture.md → visual-designer wrote tokens/theme/layout/a11y → prepare created branch + 2 worktrees.
  - The commit then failed (no git identity) and the run ended **BLOCKED with the correct reason**. Fixed by making commits pass `-c user.name/email`.
  - Headless Chromium launches in the container (outside the agent sandbox).
- Not tested:
  - The parallel build, integrate/fix loop, reviewer and qa-player stages end to end.
  - Chromium inside a Crew-sandboxed step.
  - Whether role `permissions` are enforced.
  - The Nova Act qa-player step inside a workflow session (the runner itself was tested in the container, 2026-12-08).
  - The AWS run.
  - Release.

## Known limits
- No in-run human prompt or notifications (ports not wired). Watch `/workflows`.
- The Nova Act QA play is a bounded smoke play-through (25 acts by default; a full game needs far more moves), so INCOMPLETE is the expected outcome. It is supplemental evidence, not the categorysolitaire 10-game benchmark.
- Worktrees live in `~/workplace/kirazy-pipeline-wt/` and are reused per slug (`git worktree remove --force` on rerun).
