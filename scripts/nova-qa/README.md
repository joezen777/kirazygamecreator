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

- **Play loop:**
  1. One orientation act (`act_get` + JSON schema).
  2. Then one act per move. Each act gets the TASK.md rules, a preference order (foundation, then title into an empty slot,
     then tableau, then draw/recycle) and the last 3 moves. It reports `{moved, move, won, anomaly}`.
  3. After every act the runner reads the DOM: "You Win" text, the score, and console/page errors.

- **Findings:**
  - *Confirmed* findings come from DOM or console evidence only.
  - The agent's `anomaly` notes are *suspected* findings. Each one cites its act id and screenshot.
  - The runner stops after 3 failed acts in a row.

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
