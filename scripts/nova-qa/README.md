# Nova Act QA player (`run.py`)

The Kiro Crew `qa-player` role uses this runner. Amazon Nova Act (an AWS service, **us-east-1 only**) plays a Category
Solitaire build at **iPhone 15 Pro** size. The runner then writes an honest report.

```bash
# inside the kirocrew container (repo mounted at /workspace/repo)
python3 /workspace/repo/scripts/nova-qa/run.py --dist app/dist --slug <slug> [--out DIR] [--metrics metrics/results.md] \
        [--max-acts 25] [--steps-per-act 15] [--timeout 900] [--app-commit <branch>@<sha>] [--build-exit <rc>]
python3 /workspace/repo/scripts/nova-qa/run.py --url https://<host>/ --slug <slug> ...
python3 /workspace/repo/scripts/nova-qa/run.py --smoke --out ~/workplace/nova-qa-runs/smoke   # 1 act, ~15 s
python3 scripts/nova-qa/test_run.py   # no-cost tests (no AWS, no browser)
```

- **`--dist`** hosts the built folder **inside the runner process** on `127.0.0.1` (a random port, stdlib `http.server`
  thread). The runner stops the host on exit. There is no separate preview daemon. The earlier Crew QA run was refused
  for exactly that: "appears to start a server".
- **Outputs** go to `--out` (default `game-spec/<slug>/progress/`):
  - `qa-report.md` and `report.json`
  - `metrics-row.md`, plus one row appended to `--metrics` if given
  - `screens/act-NN.png`
  - `nova-act-logs/<session>/act_*.html`: the SDK's per-act trajectory, with the model's think/click steps
- **Outcomes:**

  | Outcome | Meaning | Exit code |
  |---|---|---|
  | `WIN` | DOM contains "You Win" | 0 |
  | `INCOMPLETE` | budget used without a win (a valid result) | 0 |
  | `BLOCKED` | auth, browser or page failure | 3 |
  | `BUILD_FAILED` | `--build-exit` ≠ 0, or no `index.html` | 4 |
  | `SMOKE_OK` / `SMOKE_FAIL` | `--smoke` result | 0 / 3 |
  | hard timeout | runner stopped 120 s past `--timeout` | 6 |

- **Play loop** (prompts, schemas and counts come from the harness, see below):
  1. One orientation act (`prompts/orient.txt`, `act_get` + `schemas/orient.schema.json`).
  2. Then one act per move (`prompts/move.txt`): the rules, a preference order and the last
     `evidence.recent_moves` moves. It replies in the shape of `schemas/move.schema.json` (`{moved, move, won, anomaly}`).
  3. After every act the runner reads the DOM: the `win_text_regex`, the `score_regex` and console/page errors.

- **Findings:**
  - *Confirmed* findings come from DOM or console evidence only.
  - The agent's `anomaly` notes are *suspected* findings. Each one cites its act id and screenshot.
  - The runner stops after `budgets.stop_after_failed_acts` failed acts in a row (3).

## Harness: the game half lives in categorysolitaire
This runner is the **platform** half of the Nova Act QA variant: AWS account, browser, device emulation, in-process host,
report writer. Everything about the game is the **harness**: the
[`qa-harness-nova-act/`](https://github.com/joezen777/categorysolitaire/tree/main/qa-harness-nova-act) folder in
categorysolitaire, next to (and independent of) that repo's Playwright harness in `qa/`.

| Harness file | Runner use |
|---|---|
| `harness.json` | `format_version` (this runner reads `1`; anything else is BLOCKED), `harness_version`, device, default budgets (CLI flags override), evidence regexes, metrics columns |
| `prompts/rules.txt`, `orient.txt`, `move.txt` | Act prompts. Whitespace is collapsed. `{{rules}}` and `{{recent_moves}}` are filled in; any other placeholder is refused |
| `schemas/*.schema.json` | `act_get` reply schemas |
| `report/report.schema.json` | The `report.json` shape this runner writes (it adds a `harness` block: version, format, commit, path) |

- **Where it is read from:** `--harness DIR`, else `$NOVA_QA_HARNESS`, else `~/workplace/qa-harness/qa-harness-nova-act`.
  The last is the clean `origin/main` clone that `scripts/pipeline-setup.sh` refreshes. It is never read from an app branch.
- **Missing or invalid harness:** outcome BLOCKED (`harness: <reason>`, exit 3), before any AWS call. BUILD_FAILED still
  wins when the app build failed.
- **Comparability:** every report, `qa-report.md` and metrics row names `harness <version>@<commit>`. Compare runs only at
  an equal harness version.
- **Changing the rules or prompts:** edit them in categorysolitaire on `feature/main/<topic>` and bump `harness_version`.
  Then refresh the clone (`scripts/aws-crew.sh workflow` re-runs pipeline-setup). No change is needed here unless
  `format_version` changes.
- `--smoke` doesn't use the harness; it tests only the platform (AWS + browser).

## AWS account
Nova Act always runs in the **kirazygamecreator account (`opensearchdev`)**, never in the categorysolitaire account:
- On the instance: the default boto3 chain, which is the EC2 instance role.
- Elsewhere: `--aws-profile opensearchdev` (or `NOVA_QA_AWS_PROFILE`). The workflow definition `kirazy-qa-player` must
  exist in that account.
- The runner refuses `--aws-profile categorysolitaire` (usage error).
- `report.json` → `nova_act.aws_profile` records which credentials were used.

## Device emulation (what the SDK supports)
| Part | How |
|---|---|
| 393x852 window | SDK `screen_width/height` (+ `ignore_screen_dims_check=True`; the SDK recommends ~1600x813 and warns) |
| iOS Safari user agent | SDK `user_agent=` and CDP `Emulation.setUserAgentOverride` |
| DPR 3, `mobile: true` | **not** in the SDK; CDP `Emulation.setDeviceMetricsOverride` on the SDK's page (then a reload). The SDK resizes screenshots to the CSS viewport, so click coordinates stay right |
| touch (`maxTouchPoints=5`) | **not** in the SDK; CDP `Emulation.setTouchEmulationEnabled`. The agent's clicks are still mouse events |

`report.json` → `device.emulation.viewport_after_reload` records what the page saw: `[innerWidth, innerHeight, DPR, maxTouchPoints, iPhone UA]`.

## AWS setup (opensearchdev account, once)
- **Auth:** the default boto3 chain. On AWS that is the EC2 instance role, which the container can reach with IMDS hop
  limit 2. The role's `ai-services-full` policy already allows `nova-act:*`, so no extra IAM is needed and no keys.
- **Workflow definition** (required, no S3 export):
  `aws nova-act create-workflow-definition --region us-east-1 --name kirazy-qa-player --profile opensearchdev`.
  The S3 `--export-config` is optional and not used: the runner keeps screenshots and trajectories locally.
- **SDK:** `nova-act==4.0.234.0` + `playwright==<harness version>`, in the venv `~/.venvs/nova-act`. `scripts/pipeline-setup.sh`
  installs it (`scripts/aws-crew.sh workflow`); `local/Dockerfile` bakes it in at `/opt/nova-act`. Keep it in a venv: a `pip
  install --user` upgrades `opentelemetry-sdk` etc. in the user site and would shadow Kiro Crew's own packages.
  `run.py` re-executes itself in the venv, so plain `python3` works.
- **Cost:** $4.75 per agent hour (aws.amazon.com/nova/pricing). The service returns no token counts. The report estimates
  cost from the SDK's per-act "time worked". The smoke test costs about $0.01. A 25-act run takes about 5-8 agent minutes,
  so about $0.40-0.65.
