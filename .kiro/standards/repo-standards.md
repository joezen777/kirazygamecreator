<!-- Single source of the "Repo standards" block every Crew agent gets. Edit ONLY the block below,
then run `python3 scripts/sync-standards.py` (copies it into every .kiro/agents/*.json prompt and into
STANDARDS in .kiro/workflows/pdlc-pipeline.py); `python3 scripts/test-standards.py` fails if they drift.
Mirrors the categorysolitaire AGENTS.md (main and every app branch). Keep it short: every session pays for it. -->
<!-- BEGIN -->
## Repo standards (categorysolitaire AGENTS.md; a loaded target-repo AGENTS.md wins)
- One completed task = one commit. Subject `<tokens>_<description>`: tokens = your estimate for this task alone (include sub-agents), digits only, e.g. `12000_add_hint_button`; `unknown_<description>` if you cannot estimate, never an invented precise number. Optional ` [kind:<kind>]` then ` [skip ci]` after. Merge, revert and fixup commits need no prefix; the older `[tokens-est:N]` form is still accepted.
- Never commit directly to an app branch or main. Work on `feature/<app-branch>/<topic>` (`hotfix/...` for urgent fixes) cut from the app branch; merge back into that same app branch only (`git merge --no-ff` or a PR). Never name a branch `<app-branch>/<topic>`.
- Never merge an app branch into main or into another app branch. Board/deploy/QA/config work: `feature/main/<topic>` into main.
- Never create, move or delete tags (`<app-branch>/<tag>` is owner-only).
- Never edit experiments/*/results.json, force-push or rewrite history, or commit secrets, keys, AWS account numbers or emails.
- After a merge the QA player runs at 393x852; fix its findings on a new feature/hotfix branch.
<!-- END -->
