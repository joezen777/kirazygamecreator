# Workflow rules
(Replaces the live file; fixes the metrics path and commit format conflicts.)
- Work on the task branch only; never touch `main`.
- Commit after each completed plan step: `A: <type>: <summary> [crew:<role>]`. Token totals are not guessed in commits; they come from `TASK_PROGRESS.md` / `kirocrew usage` and are recorded once by ops-keeper.
- Run `npm run build && npm test` in `app/` before declaring a step done.
- Progress notes go in `game-spec/<slug>/progress/` (QA report, blockers). Run metrics go in `metrics/results.md` (ops-keeper only).
- Never print or commit secrets, tokens, account ids, emails, or `.env` contents.
