# PDLC evaluation: can our Kiro Crew roles take a business idea to shipped, verified software?

Date: 2026-12-04. Scope: `.kiro/agents/*.json` (5 roles), `.kiro/steering/*.md` (3 files), `game-spec/TASK.md`, and how they map onto Kiro Crew features. Proposals are in `docs/pdlc-proposed/`. Nothing under `.kiro/` was changed.

## Verdict
**Not coherent today.** The five roles are good role names with one-line prompts. They are not a lifecycle:

1. **The roles are never invoked.** `kirocrew run` (Task Runner) runs each plan step with the default `kirocrew` agent and checks it with its own built-in reviewer session. `kirocrew agent list` in the container shows only `default` and `mate`. The five JSONs copied into `~/.kiro/agents` and `~/.kiro/crew/agents` do nothing during a Task Runner run. Of our files, only the steering files reach the build sessions.
2. **Nobody talks to the business user.** Compose's "Refine into Spec" is a single LLM call with no tools and no clarifying questions (Task Runner docs). No role owns intake, clarification, spec sign-off, or acceptance.
3. **There are no handoff contracts.** No role says what artifact it reads, what it produces, in what format, or what "done" means.
4. **Tools contradict jobs.** The architect is told to write specs but has no write tool. The reviewer is told to inspect git diffs but has no shell. The QA role may only fix test code but can write anywhere. The ops-keeper must "propose changes as branches" but has no write tool.
5. **There are no human gates.** `TASK.md` has no `force_approval` step, and nothing records the user's approval of the spec or the release.
6. **Nobody owns metrics**, which is the project's purpose. `workflow-rules.md` points to `game-spec/progress/metrics.md`. The scripts actually write `metrics/results.md`, and Task Runner writes `game-spec/TASK_PROGRESS.md`.

What does work: `TASK.md` itself is a strong engineering spec. It has the verbatim request, constraints, and fully deterministic acceptance criteria. Task Runner supplies the build-test-review-retry loop. This is a solid core for the build stage. What's missing is everything before and after it.

## Lifecycle coverage

| Stage | Today | Gap | Proposed owner and artifact |
|---|---|---|---|
| Intake and clarification | None. Refine into Spec asks no questions. | Ambiguity gets resolved silently by the LLM. | product-owner: `ask_question`, at most 5 questions per round, at most 2 rounds, with defaults. |
| Requirements / spec | Hand-written `TASK.md` | No FR to AC traceability, no out-of-scope or assumptions section, no sign-off | product-owner: `TASK.md` built from the template (FR-n, AC-n, Assumptions, Sign-off) |
| Design | architect prompt (can't write) | No design artifact | architect: TASK.md `## Design` |
| Planning / decomposition | Task Runner LLM plans 19-22 steps by itself | Plan is invisible until the run, has no AC coverage check, and no gates | architect: TASK.md `## Plan` (at most 25 steps, each with files, depends, covers AC, verify). Task Runner follows it. |
| Build | Default agent plus steering | Role prompt unused | implementer: one step, one session, one commit |
| Test | Runner's test pass | No AC-by-AC evidence | qa-verifier: `progress/qa-report.md` ending in `QA: PASS/FAIL` |
| Review | Runner's built-in reviewer; per the docs, review exceptions are non-fatal and count as passed | Silent pass on reviewer error. Our reviewer can't run `git diff`. | reviewer: allowed only `git diff/log/show`; ends in `REVIEW: APPROVE/REQUEST_CHANGES` |
| Release | None | No PR step, no gate | ops-keeper: PR (never merges), gated by `force_approval: true` |
| Ops / feedback | ops-keeper one-liner | Feedback has nowhere to go | ops-keeper health checks feed `CR-n` change requests to product-owner |
| Metrics | Script appends wall minutes; tokens copied by hand | No owner; paths conflict | ops-keeper: one `metrics/results.md` row per run (tokens from TASK_PROGRESS / `kirocrew usage`, never estimated; AC pass count; findings; human interventions) |

Light Summit mapping, for orientation only: Discover/Define is stages 1-2, Solution is 3, Deliver is 4-6, Launch is 7, Operate is 8. Summit's phase-exit "risk gates" correspond to G1 and G3.

## Handoff contracts (proposed)
The artifact is the interface. Every role reads the previous artifact, not chat history. Task Runner starts each step as a fresh session, so chat history isn't available anyway.

| From → To | Artifact | Format / contract | Definition of done |
|---|---|---|---|
| User → product-owner | Chat request | Free text, kept verbatim | - |
| product-owner → architect | `game-spec/<slug>/TASK.md` business sections | Template headings; FR-n; AC-n tied to FR | G1 recorded in `## Sign-off` |
| architect → implementer | `## Design`, `## Plan` | `<title> - files - depends - covers AC - verify` | Every AC covered; `PLAN: READY` |
| implementer → qa-verifier | Commits on task branch | `A: <type>: <summary> [crew:<role>]` | Build and tests green per step |
| qa-verifier → reviewer / ops | `progress/qa-report.md` | AC / FR / check / result / evidence table, plus a defects list | `QA: PASS` |
| reviewer → ops-keeper | Final message | `file:line - severity - issue - fix`; final verdict line | `REVIEW: APPROVE` |
| ops-keeper → user (via PO) | PR plus metrics row | PR body carries the FR/AC table | G3 approved in dashboard |
| Any role → PO | `BLOCKED:` line | `BLOCKED: <reason> | options: a/b | default: a` | - |

Fixed verdict lines (`QA: PASS`, `REVIEW: APPROVE`, `PLAN: READY`) let Workflow `stopCondition.containsText` and humans scan results without reading transcripts.

## Tool and permission scoping
**Tool naming uses three vocabularies, and they don't match:**
- Agent JSON `tools`: our files use CLI 2.x names (`fs_read`, `fs_write`, `execute_bash`, `grep`). The validator accepts them, and Crew's own built-in specs (`kirocrew-worker.json`, `kirocrew-conductor.json`) use the same names, so they are fine in `tools`. Current docs call them `read`/`write`/`shell` (`/upgrade-agent` converts).
- Runtime (KAS engine): tools surface as `shell`/`read`/`write`/`str_replace`, and the auto-approve hook matches tool titles ("Write File") and command text. That's why `scripts/local-up.sh` lists both. Any agent hook `matcher` written as `^(execute_bash)$` (the docs' own example) would likely **not fire** under KAS. Use `^(shell|execute_bash)$`.
- `permissions.rules[].capability` uses a third set (`fs_read`, `fs_write`, `shell`, ...). The proposed JSONs use only this set for scoping.

**The scoping problem today:** our roles have no `permissions` or `allowedTools`. The only gate is the gateway-wide `hooks.auto_approve_tools` list. It is the same for every role, so role boundaries ("reviewer is read-only", "QA edits tests only") are prompt-only. The proposals add per-role `permissions` rules: a path allowlist for `fs_write`, a command-prefix allowlist for `shell`, and a shared deny list (push/merge to `main`, `infra/**`, `.env*`, `*.tfvars`, `aws`, `terraform`, `sudo`). Deny wins in every scope. *Unverified:* whether Task Runner sessions apply a per-agent `permissions` block. That only matters once the roles are wired (next section).

| Role | Today's tools | Job needs | Proposed |
|---|---|---|---|
| architect | fs_read, grep | Write the design and plan | + fs_write limited to `game-spec/**`, + glob |
| implementer | read, write, bash, grep | Same, scoped | write `app/**` and progress only; shell npm/node/git (no push) |
| qa-verifier | read, write, bash, grep | Write tests only | write `*.test.ts(x)`, `app/e2e/**`, progress; shell npm/curl 127.0.0.1 |
| reviewer | fs_read, grep | Read diffs | + execute_bash limited to `git diff/log/show/status`; `fs_write` denied |
| ops-keeper | read, bash, grep | PR plus metrics | write `metrics/**`; `git push origin kirocrew/*`, `gh pr create`; `gh pr merge` denied |
| product-owner (new) | - | Ask, write spec | read; write `game-spec/**`; `@kirocrew-core` (for `ask_question` / `send_message`); shell denied |

## Making the roles real (wiring options)
1. **Workflows** (`.kiro/workflows/*.workflow.json`): each `step` names an `agent`, with `repeat` loops and `{{artifacts.x}}` handoffs. This is the only documented primitive that binds a named custom agent to a lifecycle stage. A draft is in `docs/pdlc-proposed/workflows/pdlc-build.workflow.json`. It is **unvalidated**: there was no recipe validator, and Workflows is documented as a Kiro CLI/IDE feature, so Crew support is unconfirmed.
2. **Task Runner plus steering (works today):** keep `kirocrew run`. Put the PDLC contract in steering, which build sessions do load, and put role instructions in each plan step's text (the architect writes "act as qa-verifier: ..."). This is the cheapest and most comparable option, but role prompts and permissions don't apply.
3. **Crew members / Conductor-Worker:** `kirocrew agent create` accepts only the `kirocrew` template; other abilities are added in the dashboard editor. The built-in `kirocrew-team-lead` and `kirocrew-conductor` already do decompose, dispatch, `accept_eval`, and asks limited to cases (a)-(e). They are heavy, though: the conductor prompt is about 31.5k chars (about 8k tokens) per session.

Recommendation: for the benchmark, use option 2 with the proposed steering, and pre-author `TASK.md` with the product-owner. Try option 1 as a separate experiment and record its metrics separately.

## Approval gates
- `force_approval: true` is a **Task Runner step marker in the spec**, not an agent JSON field (the schema has no such key). It blocks the step even when per-run auto-approve or YOLO is on. The documentation does not show the exact markdown syntax, so the template's `- force_approval: true` under the step is a best guess. Check the first run's plan in the dashboard.
- Gates belong at:
  - **G1** spec sign-off: before any run; the business user approves in product-owner chat.
  - **G3** release PR: the last plan step with `force_approval: true`.
  - **G4** acceptance: product-owner chat.
  - Any delete/deploy/publish step.
- Gates do **not** belong on build steps. The headless failures we saw (5 attempts, about 600 tokens, step 1 refused) were tool-approval refusals, not gates. Use the dashboard's per-run auto-approve toggle (TTL-bound, the documented unattended path); `force_approval` gates still hold while it is on.
- G2 (design) passes automatically when `## Open questions` is empty. That keeps the run unattended for well-specified work.

## Failure and retry behavior
- Task Runner provides: 3 retries per step, 2 crash recoveries, 2 replans, a 50-task cap, loop detection (3 identical errors leads to FAILED), and a revert on review failure.
- Gaps:
  - Reviewer exceptions count as "passed".
  - Our prompts have no blocked protocol, so an agent either guesses or burns retries.
  - Nothing distinguishes "spec is wrong" from "code is wrong".
- Proposed:
  - The `BLOCKED:` line, with options and a default.
  - The implementer must retry with a *different* fix and may never weaken tests or ACs.
  - QA marks flaky results as FAIL.
  - A final deterministic QA step re-runs every AC, so a silent reviewer pass can't ship.
  - Spec conflicts go to the architect's `## Open questions`, then product-owner, then the user. Code defects go to QA's `D-n`, then the implementer, inside the runner's retries.

## How a business user's request flows (proposed)
1. The user opens the product-owner chat (dashboard chat with that agent, or a Crewmate bot whose goal is "ship <product>"). Crewmate goal and milestone cards are a natural fit for gates, because the user confirms each card.
2. The PO restates the request, reads the repo, and asks **one batch of at most 5 multiple-choice questions** with a recommended default. There are at most 2 rounds; "you decide" means the defaults are used. Only scope, acceptance, cost, or risk questions are allowed (the same discipline as the conductor's ask cases (a)-(e)).
3. The PO writes `game-spec/<slug>/TASK.md` and shows the **G1 gate card**: what you get, what's not included, how we'll prove it, assumptions, cost so far, and Approve / Change / Stop.
4. Approve, then the architect writes the design and plan, then Task Runner runs (`kirocrew run` or dashboard From Spec). Compose's Refine into Spec is only a shortcut for trivial requests; its output headings match the template.
5. The user sees one-line stage updates. They see a blocker only if it changes scope or cost.
6. **G3** shows as an Approve/Deny button in the dashboard on the release step.
7. **G4**: the PO shows each AC as PASS/FAIL with evidence. The user accepts or raises `CR-n`.

## Role scorecard (0-5)

| Role | Mission | I/O contract | DoD | Tool fit | Escalation | Used at runtime | Proposed fixes |
|---|---|---|---|---|---|---|---|
| architect | 3 | 1 | 0 | 1 (can't write) | 0 | 0 | Design/Plan sections, traceability, Open questions |
| implementer | 3 | 1 | 2 (build+test) | 3 (unscoped) | 0 | 0 | One-step scope, TDD for rules, BLOCKED, no test weakening |
| qa-verifier | 3 | 1 | 1 | 2 (writes anywhere) | 1 | 0 | AC evidence report, verdict line, test-only writes |
| reviewer | 3 | 1 | 0 | 1 (no git) | 0 | 0 (runner uses its own) | Ordered checklist, severity, verdict line, git read-only |
| ops-keeper | 2 | 0 | 0 | 1 (no write) | 0 | 0 | Owns release PR, metrics row, health, CRs |
| steering (3 files) | 4 | - | 2 | - | 0 | 5 (loaded) | Fix metrics path and commit format; add PDLC and DoD |
| product-owner | missing | | | | | | New front door |

## Recommendation: add a product-owner / business-liaison front door
**Yes.** Make it the *only* role that talks to the user, so one voice owns the clarifying questions, the gates, and plain-language status. Keep it thin:
- It doesn't orchestrate. Task Runner (or a Workflow) does.
- It has no shell, and it writes only to `game-spec/**`.
- It loads `business-user-communication.md` through its own `resources`. That file stays out of `.kiro/steering/` so the 40+ build sessions don't pay for it. Target path when adopted: `.kiro/pdlc/business-user-communication.md`, and the template goes to `game-spec/TASK.template.md`.

Don't make the PO a conductor: that would cost about 8k-token conductor-class prompts on every turn.

**Benchmark fairness:** the comparison runs in categorysolitaire start from the verbatim prompt. Run the PO once to produce `TASK.md`, then log its tokens and the human turns (G1) **as a separate line** from the build run. Don't let intake answers change the verbatim request; they go in Assumptions and Constraints only.

## Token-cost impact
Estimate: about 4 characters per token.

| Item | Today | Proposed | Delta |
|---|---|---|---|
| Steering loaded into every session | 1,133 chars (~280 tok) | 4,111 chars (~1,030 tok): existing two files, revised workflow-rules, pdlc-workflow, definition-of-done | about +750 tok per session |
| Role prompt (when wired) | ~75 tok each | ~270-470 tok each | about +200-400 tok per session |
| PO intake | 0 | One-off, roughly 3-6 turns, likely 10-30k tok in total (unmeasured) | Record separately |

A 21-step run uses about 42+ sessions (step plus review, more with retries). The added steering is roughly 30-35k input tokens per run before prompt caching, and caching lowers the effective cost. That is small next to the default agent's own system prompt and the tool output. The bigger expected effect is fewer retries and replans because the plan and DoD are explicit, but that is a hypothesis. Measure it by A/B: the current steering against the proposed steering, same `TASK.md`, comparing `tokens_used`, wall minutes, retries, and AC pass count.

## Conversation script (sample, proposed roles)
```
User: I want a solitaire game where players match categories instead of suits. Phone-friendly.
PO:   Here's what I heard:
      - A solitaire-style game played in the browser, phone and desktop
      - Cards belong to categories (e.g. "Pirate": Rum, Parrot...), players group them
      - Easy to swap in new card decks later
      Four quick questions (pick a letter, or say "you decide"):
      1. Scoring: (a) 100 points per completed category (recommended) (b) none
      2. Sound: (a) simple built-in beeps, mutable (recommended) (b) silent
      3. Moving cards: (a) drag AND tap-to-move (recommended) (b) drag only
      4. First deck: (a) the 15-category starter list you gave (recommended) (b) I'll send one
User: You decide.
PO:   [writes game-spec/category-solitaire/TASK.md]
      Spec approval - your decision needed
      What you'll get: playable game in the browser; 15-category starter deck; win screen + score
      Not included: accounts, online leaderboard, hosting on the internet
      How we'll prove it works: 9 automatic checks, e.g. "deal is 4/5/6/7/8 cards",
        "finishing a category gives exactly 100 points"
      Assumptions I made: the 4 recommended answers above
      Cost/time so far: ~12k tokens, 3 min
      Reply: Approve / Change <what> / Stop
User: Approve.
PO:   Approved and recorded. Handing to the build crew. I'll update you at each stage.
      [architect: PLAN: READY (21 steps)]  [operator: kirocrew run game-spec/category-solitaire/TASK.md]
PO:   Stage 4/8 Build: 8 of 21 steps done, all checks green. Next: game screen.
PO:   Stage 5/8 Verify: 8 of 9 checks pass. One fix in progress (deck file check). No action needed.
PO:   Stage 6/8 Review: approved, 2 minor notes logged.
      [Dashboard] Release step "Open PR" waiting: Approve / Deny
User: [clicks Approve]
PO:   Acceptance - your decision needed
      9/9 checks passed (report: progress/qa-report.md). PR is open for your team to merge.
      Run: 47 min, tokens per TASK_PROGRESS.md. Try it: npm run dev in app/.
      Reply: Accept / Change <what>
User: Cards are too small on my phone.
PO:   Logged as CR-1 "larger cards on narrow screens" (affects FR-layout, adds 1 check).
      Want me to plan it as v1.1? Approve / Not now
```

## Validation results
`docker exec kirocrew kirocrew agent validate <file or dir>` returned "0 problem(s)" for all six proposed JSONs (`docs/pdlc-proposed/agents/`) and for the five live JSONs. The validator checks schema shape only: unknown fields and value types. It does not check that tool names, MCP servers (`@kirocrew-core`), or permission capabilities resolve at runtime. The workflow recipe was not validated.

## Proposed files
- `docs/pdlc-proposed/agents/{product-owner,architect,implementer,qa-verifier,reviewer,ops-keeper}.json`
- `docs/pdlc-proposed/steering/{pdlc-workflow,definition-of-done,workflow-rules}.md`: copy to `.kiro/steering/`. `workflow-rules.md` replaces the live file.
- `docs/pdlc-proposed/context/business-user-communication.md`: goes to `.kiro/pdlc/` (PO only).
- `docs/pdlc-proposed/templates/TASK.template.md`: goes to `game-spec/`.
- `docs/pdlc-proposed/workflows/pdlc-build.workflow.json`: optional experiment, unvalidated.

Open decisions for the user:
- Commit format for crew commits. AGENTS.md requires `[~Nk tokens]`, which an agent can't know per step. The proposal is `[crew:<role>]`, with tokens recorded once in metrics.
- Whether to run the PO in the benchmark or only for pre-authoring.
