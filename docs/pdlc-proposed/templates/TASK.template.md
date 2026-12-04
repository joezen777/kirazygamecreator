# <Product name> v<N>
<!-- Produced by product-owner (Business sections) and architect (Design, Plan).
     Task Runner reads this whole file: keep it tight. Headings Goal / Requirements /
     Acceptance criteria match what Compose "Refine into Spec" emits, so either path lands here. -->

## Goal
<One or two sentences: the business outcome and who it is for.>

## Request (verbatim)
<The user's own words, unedited. Never paraphrase this section.>

## Requirements
- FR-1: <observable behaviour, in plain language>
- FR-2: ...

## Constraints
- <stack, hosting, budget (e.g. AWS free tier only), files that must not change>

## Out of scope
- <explicitly not in this version>

## Assumptions
- A-1: <default chosen without asking> (changeable at G1)

## Acceptance criteria
Every criterion is a deterministic check (command + expected result) or an observable UI check.
- AC-1 (FR-1): `<command>` exits 0 / `<observable result>`
- AC-2 (FR-2): ...

## Design
<!-- architect -->
- Components / modules and their boundaries
- Data model (file names, shapes)
- Key decisions: <decision> because <reason>

## Plan
<!-- architect. <= 25 steps. One step = one Task Runner session = one commit. -->
1. <Step title> - files: <paths> - depends: <none|n> - covers: AC-x - verify: `<command>`
2. ...
N-1. Verify all acceptance criteria (qa-verifier) - verify: every AC command, report in `progress/qa-report.md`
N. Release: open PR from task branch, record metrics (ops-keeper)
   - force_approval: true

## Open questions
<!-- Empty means G2 passes automatically. Anything here blocks Plan execution. -->

## Sign-off
- G1 spec: <approved by business user, date> 
- G3 release: <approved in dashboard>
- G4 acceptance: <accepted | CR-n raised>

## Change requests
<!-- CR-1: <what changed, why, which FR/AC affected> -->
