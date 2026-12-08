# Definition of done
A stage is done only when every line for it is true. "Looks done" is not done.

Spec (G1): verbatim request kept; each FR-n has >=1 AC-n; every AC is a deterministic command or observable check; Out of scope and Assumptions listed; user's approval recorded in `## Sign-off`.

Plan: every AC-n covered by >=1 step; each step names files, depends-on, AC ids, and a verify command; <= 25 steps; release/deploy/delete steps carry `force_approval: true`.

Plan step (implementer): `npm run build && npm test` exits 0 in `app/`; new rule logic has tests; only files the step names (plus tests) changed; one commit `<tokens>_<description>` on the feature/hotfix branch.

Verify (QA): `npm ci`, `npm run build`, `npm test`, deck check, dev-server curl 200 all run fresh; qa-report maps every AC-n to PASS/FAIL with the command and output tail; no skipped or `.only` tests.

Review: no blocker/major findings open; diff stays inside scope; no secrets, network calls, or new deps outside the spec.

Release (G3): `feature/<app-branch>/<slug>` merged into its app branch with a merge commit (`--no-ff` or PR), never into main; QA PASS and REVIEW APPROVE linked; metrics row written; human approved.

Accepted (G4): user said accept, or each rejection became a CR-n.
