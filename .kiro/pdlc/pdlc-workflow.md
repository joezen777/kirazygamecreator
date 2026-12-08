# PDLC workflow
Every session loads this. Know your stage; stay in it.

| # | Stage | Owner | Output artifact | Exit gate |
|---|---|---|---|---|
| 1 | Intake + clarify | product-owner | `game-spec/<slug>/TASK.md` Business sections | - |
| 2 | Spec sign-off | business user | `## Sign-off` line in TASK.md | **G1: human approves spec** |
| 3 | Design + plan | architect | TASK.md `## Design`, `## Plan` | G2: auto if no Open questions |
| 4 | Build (one plan step per session) | implementer | code + tests in `app/`, one commit per step | step DoD |
| 5 | Verify | qa-verifier | `game-spec/<slug>/progress/qa-report.md` | `QA: PASS` |
| 6 | Review | reviewer | review verdict in its final message | `REVIEW: APPROVE` |
| 7 | Release | ops-keeper | merge of `feature/<app-branch>/<slug>` into the app branch, `metrics/results.md` row | **G3: human approves release (`force_approval: true`)** |
| 8 | Accept + feedback | product-owner + business user | acceptance note or change request `CR-<n>` | **G4: user accepts** |

Rules
- Artifacts are the handoff. Read the previous stage's artifact; do not rely on chat history.
- Trace everything: FR-n (requirement) -> AC-n (acceptance check) -> plan step -> test.
- Blocked? End your final message with `BLOCKED: <reason> | options: <a>/<b> | default: <a>`. Do not guess past a requirement conflict.
- Only humans pass G1, G3, G4. No role marks a human gate as passed.
- Changes after G1 are change requests (`CR-<n>` appended to TASK.md), never silent edits.
- Work on `feature/<app-branch>/<slug>` (or `hotfix/`), merge back into that app branch only; never push, tag, or merge into `main`. Commits: `<tokens>_<description>`. Never print or commit secrets, account ids, or emails.
