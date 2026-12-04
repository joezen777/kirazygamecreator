# PDLC pipeline (Kiro Crew Workflow `pdlc-pipeline`)

Product owner -> architect -> visual designer -> coder + test writer (parallel) -> integrate/fix loop -> reviewer -> localhost deploy -> QA player.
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
 [implementer: prepare] git: task branch, commit design/, worktrees <wt>/<slug>-impl and <wt>/<slug>-qa
            ▼                         ctx.parallel
 [implementer] app/ code (impl wt)  ‖  [qa-verifier] app/**/*.test.ts from AC map only (qa wt)
            ▼
 [implementer: integrate] merge both, npm ci && npm run build && npm test ─▶ <spec>/progress/verify.md
     FAIL ─▶ [qa-verifier] disputed tests (only if disputes) ─▶ [implementer] fix ─▶ max 3 rounds, then BLOCKED
            ▼
 [reviewer] git diff main...<branch> ─▶ <spec>/progress/review.md   REQUEST_CHANGES ─▶ 1 implementer fix round
            ▼
 [qa-player] refresh harness to categorysolitaire origin/main, npm run build, vite preview 127.0.0.1:<port>,
             npm run qa:evaluate --observer dom --games 1 ─▶ <spec>/progress/qa-report.md, qa-player/, metrics/results.md row
            ▼
 READY_FOR_RELEASE (release to a public subdomain = manual human step, below)
```
`<spec>` = the TASK.md's folder (default `game-spec/<slug>`). `<wt>` = `~/workplace/kirazy-pipeline-wt`.

## Install (no container restart)
- AWS: `scripts/aws-crew.sh push && scripts/aws-crew.sh personas && scripts/aws-crew.sh workflow`
- Local: `scripts/local-pipeline.sh`

`workflow` does the following:
- Copies the roles into the container.
- Seeds `~/workplace/kirazy-pipeline`.
- Keeps `~/workplace/qa-harness` as a separate public clone of categorysolitaire **main**.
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

**C. QA any installed version only:** `/workflow pdlc-pipeline play <slug> <url>`. The URL can be localhost or a deployed subdomain. Optional `out=<dir>`.

Progress: the sidebar's **Workflows** page (`/workflows`) shows the phase, each agent step with its label (`architect`, `coder`, `unit-tests`, `integrate`, `fix:2`, `review`, `qa-player`), its last tool, and the final JSON result: `READY_FOR_RELEASE` / `BLOCKED` (stage + reason + next) / `AWAITING_G1`. Credits: `kirocrew usage --by session` (steps are `wf:<run>:<n>` sessions).

## Gates
- **G1 spec**: only a human launch with `approve` (or the PO chat on an explicit "approve") records it. The architect refuses unapproved specs.
- **BLOCKED**: any stage returns BLOCKED and the run ends with a reason and the next command. Fix loop: at most 3 build/test rounds, plus 1 review-fix round.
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
- Per play: `metrics/results.md` row in the target repo (date, slug, target, outcome, findings, harness SHA, verify rounds, review).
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
  - Background `vite preview` inside a step session.
  - The AWS run.
  - Release.

## Known limits
- No in-run human prompt or notifications (ports not wired). Watch `/workflows`.
- The QA harness DOM observer is a supplemental smoke (`--games 1`), not the 10-game benchmark.
- Worktrees live in `~/workplace/kirazy-pipeline-wt/` and are reused per slug (`git worktree remove --force` on rerun).
