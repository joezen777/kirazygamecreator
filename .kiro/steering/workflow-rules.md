# Workflow rules
- Work on a `feature/<app-branch>/<topic>` (or `hotfix/...`) branch cut from the app branch; never commit to the app branch or `main` directly, never merge into `main`, never tag.
- Commit after each completed step with subject `<tokens>_<description>` (tokens = your estimate for that step alone, or `unknown`), e.g. `12000_add_hint_button`.
- Run `npm run build && npm test` in `app/` before declaring a step done.
- Record in `game-spec/progress/metrics.md`: step name, start/end time, and notes. Token totals come from Kiro/Crew, not from guesses.
- Never print or commit secrets, tokens, or `.env` contents.
