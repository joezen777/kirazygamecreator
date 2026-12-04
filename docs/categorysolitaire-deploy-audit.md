# categorysolitaire deploy audit (2026-12-04)

Audit of how `joezen777/categorysolitaire` deploys to `*.cardbrdbx.com`, why it would fail today, and what was fixed.
Placeholders only: `<ACCOUNT>` = AWS account id, `<APP_ID>` = Amplify app id, `<ZONE_ID>` = Route 53 hosted zone id.

## Verdict
- **Partly set up.** The pipeline, IAM role, permission policy, Amplify app, branches, custom domain, Route 53 zone and certificates are all in place, and the sites are live (HTTP 200 on `solitaire`, `claude-vibe-solitaire`, `codex-vibe-solitaire`, `develop-kiro-vibe-solitaire`, `gemini-vibe-solitaire`, `claude-cli-opus-5-5-spec-solitaire` `.cardbrdbx.com`).
- **It was broken for CI.** On 2026-11-19 the **GitHub OIDC identity provider was deleted** from the AWS account (CloudTrail: `DeleteOpenIDConnectProvider`, by the root user). That fits with the user deleting provider accounts. After that, the workflow's `Configure AWS credentials` step would fail with "No OpenIDConnect provider found in your account for https://token.actions.githubusercontent.com". No CI run has happened since the deletion: every commit since 2026-06-24 carried `[skip ci]`, so nothing has failed yet.
- **Fixed:** the OIDC provider has been re-created. Its ARN is the same as before, so the existing role trust works again with no other changes.
- **Not "auto" for new branches.** Pushing a new git branch does **not** deploy it. The branch-to-subdomain list is hard-coded in `scripts/deploy-amplify-board.mjs` (`config.branches` plus the deployable entries in `experiments/claude-cli-20261014/results.json`). Deploys run only on push to `main` or `gemini.antigravity.vibe`, or on a manual `workflow_dispatch`. To add a site, add an entry to that list (or to results.json) and push to `main`.

## Pipeline
`.github/workflows/deploy-amplify-board.yml`
- Triggers: `push` to `main` and `gemini.antigravity.vibe`, and `workflow_dispatch`. There is no schedule and no pull-request trigger. Commits with `[skip ci]` skip it.
- Job `deploy` runs in GitHub environment `main`, with `permissions: id-token: write, contents: read`.
- Steps: checkout (full history), Node 24, `git fetch --all`, `npm ci`, `aws-actions/configure-aws-credentials@v4` with `role-to-assume: secrets.AWS_ROLE_ARN` and `aws-region: secrets.AWS_REGION` (OIDC, no static keys), then `node scripts/deploy-amplify-board.mjs`.
- The script, which calls the AWS CLI:
  1. `amplify list-apps`. It uses the app named `categorysolitaire-vibe-board`, or runs `create-app` (WEB platform, SPA rewrite, tags) if it does not exist.
  2. For each configured branch: build it in a git worktree with `npm ci` and `vite build`, then zip it. Then `get-branch`, and `create-branch` if missing (stage EXPERIMENTAL, auto-build off). Then `list-jobs`, `stop-job` (stale jobs), `get-job`, `create-deployment`, an upload via the presigned URL (curl, needs no IAM), and `start-deployment`.
  3. Render the "baseball card" dashboard and deploy it to branch `dashboard` (PRODUCTION).
  4. `list-domain-associations`, then `update-domain-association` on `cardbrdbx.com`, falling back to `create-domain-association`. It merges subdomains `solitaire` -> `dashboard` and `<branch>-solitaire` -> `<branch>`, and keeps existing ones (e.g. `cradleai`). Amplify creates the Route 53 records and the managed certificate using the caller's permissions.
- Defaults that env vars can override: `AMPLIFY_APP_NAME`, `AMPLIFY_CUSTOM_DOMAIN=cardbrdbx.com`, `AMPLIFY_SUBDOMAIN_PREFIX=solitaire`. Region comes from the `AWS_REGION` secret (the role was last used in us-east-1).
- Repo setup: environment `main` exists, with no protection rules. Environment secrets `AWS_ROLE_ARN` and `AWS_REGION` exist, both set on 2026-06-19. Only the names were read. There are no repo-level secrets or variables.
- `scripts/deploy-permissions.sh` is the original bootstrap script. It creates the OIDC provider, `AmplifyBoardDeployPolicy` and the role `GitHubActions-AmplifyBoardDeploy`.

## Run history
- 25 most recent runs: 2026-06-19 to 2026-06-24. The first 5 failed, all on 2026-06-19 during initial setup:
  - `Configure AWS credentials` (1 run)
  - `Deploy Amplify Board` (3 runs, during policy v1 to v3)
  - `npm ci` (1 run)
- All 20 later runs succeeded. **Last good run: 2026-06-24** (push to main).
- Logs are past GitHub's retention (HTTP 410), so exact old error text is not available. Only the failing step names are known.
- On 2026-10-14 the Amplify branches were updated outside CI (local run; those commits were `[skip ci]`).

## AWS state (read-only findings)
| Item | State |
|---|---|
| CLI principal (`categorysolitaire` profile) | IAM user with `AdministratorAccess` plus inline `DenyExpensiveStuff`. One active access key, created 2026-12-04. |
| GitHub OIDC provider | **MISSING**. Deleted 2026-11-19 by root. Re-created by this audit. |
| Role `GitHubActions-AmplifyBoardDeploy` | Present. Trust: federated `arn:aws:iam::<ACCOUNT>:oidc-provider/token.actions.githubusercontent.com`, `aud=sts.amazonaws.com`, `sub=repo:joezen777/categorysolitaire:environment:main`. That `sub` matches the workflow's `environment: main`. No permissions boundary, no AWS Organization or SCPs. Last used 2026-06-24. |
| Policy `AmplifyBoardDeployPolicy` (v4, default) | Attached only to that role. Contents: `infra/categorysolitaire-iam/deploy-role-policy.v4.json`. |
| Amplify app `categorysolitaire-vibe-board` (`<APP_ID>`) | 13 branches, including `cradleai`, which is a different site on the same app. |
| Domain association `cardbrdbx.com` | AVAILABLE, AMPLIFY_MANAGED certificate, 13 subdomains. |
| Route 53 | Domain `cardbrdbx.com` is registered in this account (auto-renew on, expires 2027-07). The hosted zone `<ZONE_ID>` name servers match the registrar's, so DNS is in this account, not at an external registrar. |
| ACM (us-east-1) | `cardbrdbx.com` and `kiroman.cardbrdbx.com` ISSUED. An unrelated `brainymap.com` certificate is EXPIRED and unused. |

## Required vs granted (`simulate-principal-policy` on the role)
| Action | Why | Result |
|---|---|---|
| sts:AssumeRoleWithWebIdentity | OIDC login | **Blocked: provider missing.** Fixed. |
| amplify:ListApps, CreateApp, TagResource | find or create the app | allowed |
| amplify:GetBranch, CreateBranch | per-branch site | allowed |
| amplify:ListJobs, GetJob, StopJob | settle and wait on jobs | allowed |
| amplify:CreateDeployment, StartDeployment | manual zip deploy | allowed |
| amplify:ListDomainAssociations, GetDomainAssociation, UpdateDomainAssociation, CreateDomainAssociation | subdomains | allowed |
| route53:ListHostedZones, GetHostedZone, ListResourceRecordSets, ChangeResourceRecordSets | Amplify writes DNS for the subdomains | allowed |
| acm:RequestCertificate, DescribeCertificate | certificate for the custom domain | allowed |

The only gap was the missing OIDC provider. The permission policy needed no changes.

## Changes made in AWS
1. Created the IAM OIDC provider `token.actions.githubusercontent.com` with client id `sts.amazonaws.com`, GitHub's two published thumbprints, and tags `Project=categorysolitaire`, `ManagedBy=deploy-audit-agent`. Spec: `infra/categorysolitaire-iam/github-oidc-provider.json`.
   ```sh
   aws iam create-open-id-connect-provider --profile categorysolitaire \
     --url https://token.actions.githubusercontent.com --client-id-list sts.amazonaws.com \
     --thumbprint-list 6938fd4d98bab03faadb97b34396831e3780aea1 1c58a3a8518e8759bf075b76b750d4f2df264fcd \
     --tags Key=Project,Value=categorysolitaire Key=ManagedBy,Value=deploy-audit-agent
   ```
   - The resulting ARN `arn:aws:iam::<ACCOUNT>:oidc-provider/token.actions.githubusercontent.com` matches the role's trust principal (checked).
   - Rollback: `aws iam delete-open-id-connect-provider --profile categorysolitaire --open-id-connect-provider-arn arn:aws:iam::<ACCOUNT>:oidc-provider/token.actions.githubusercontent.com`
2. Nothing else. The role, the policy, Amplify, Route 53 and ACM were not modified. Nothing was deployed. No access keys were created.
   - For reference, `deploy-role-trust.json` and `deploy-role-policy.v4.json` are snapshots of the existing role trust and policy.

## Verification
- `simulate-principal-policy`: all 20 required actions are allowed. The trust principal ARN equals the new provider ARN.
- `accessanalyzer validate-policy`:
  - Permission policy: no findings.
  - Trust policy: SUGGESTION `CONFIRM_AUDIENCE_CLAIM_TYPE` and WARNING `SPECIFIC_GITHUB_REPO_AND_BRANCH_RECOMMENDED`. The `sub` is already pinned to one repo and environment, so this is acceptable.
- A GitHub OIDC token cannot be minted locally, so the end-to-end check is a real workflow run.

## What the user must do
1. Open GitHub, then Actions, then "Deploy Amplify Board", then "Run workflow" on `main`, to confirm. If it fails at `Configure AWS credentials`, check that the `main` environment secret `AWS_ROLE_ARN` still names `arn:aws:iam::<ACCOUNT>:role/GitHubActions-AmplifyBoardDeploy`. The secret dates from the role's creation, so it should.
2. To publish a new solution at `<branch>-solitaire.cardbrdbx.com`, add `{ sourceRef: 'origin/<branch>', deployBranch: '<branch-with-dashes>', label: '...' }` to `config.branches` in `scripts/deploy-amplify-board.mjs` and push to `main` without `[skip ci]`.

## Recommended follow-ups
- Tighten `AmplifyBoardDeployPolicy` (new version, keeping v4 for rollback):
  - Scope `amplify:*` to `arn:aws:amplify:us-east-1:<ACCOUNT>:apps/<APP_ID>*`. Keep `ListApps` and `CreateApp` on `*`.
  - Scope `route53:ChangeResourceRecordSets` and `ListResourceRecordSets` to `hostedzone/<ZONE_ID>`.
  - Drop `acm:DeleteCertificate`. Amplify-managed certificates don't need it.
- Add protection to the `main` environment (required reviewers or branch restriction to `main`) so that only `main` can assume the role. Today any branch whose workflow names `environment: main` gets the role, including `gemini.antigravity.vibe`.
- Consider auto-discovering branches by pattern (e.g. `*.vibe`, `*.spec`, `*.steering`) and adding `push: branches: ['**.vibe', ...]` if true per-branch auto-deploy is wanted. Amplify branch TTL and storage are small but not free beyond the free tier (build minutes are not used, since deploys are manual zips).
- The CLI user has `AdministratorAccess` with a long-lived key. Rotate it regularly or move it to IAM Identity Center. Consider enabling MFA on root and avoiding root for day-to-day work (root deleted the provider).
- Delete the expired, unused `brainymap.com` certificate when convenient (unrelated to this repo).

## Addendum 2026-12-04: Kiro Crew branch subdomain
- `scripts/deploy-amplify-board.mjs` on `main` (commit 93e443e, `[skip ci]`) now lists `origin/kirocrew.auto.spec` -> `kirocrew-auto-spec-solitaire.cardbrdbx.com`.
- New config flags: `buildDir` (build in `app/`, dist at `app/dist`) and `optional` (a missing ref, missing `app/package.json` or failed build is skipped with a warning instead of aborting the whole deploy and dashboard).
- No one-time AWS setup was needed: the workflow's `ensureBranch` + `ensureDomainAssociation` create the Amplify branch and sub-domain, DNS is in the same account, and the 13 existing subdomains prove the certificate path works.
- To deploy: once `kirocrew.auto.spec` has an `app/` that builds, run GitHub Actions > "Deploy Amplify Board" > Run workflow on `main` (all other branches rebuild too). A push to the crew branch does NOT trigger it.
- Rollback: `git revert 93e443e` on main.
