# Workflow rules
- Work on the task branch only; never touch `main`.
- Commit after each completed step with message `<type>: <summary>`.
- Run `npm run build && npm test` in `app/` before declaring a step done.
- Record in `game-spec/progress/metrics.md`: step name, start/end time, and notes. Token totals come from Kiro/Crew, not from guesses.
- Never print or commit secrets, tokens, or `.env` contents.
