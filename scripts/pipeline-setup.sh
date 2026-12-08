#!/usr/bin/env bash
# Install the PDLC pipeline workflow inside the kirocrew container. Runs AS the kirocrew user.
# Idempotent; never restarts the gateway, never touches ~/workplace/categorysolitaire.
#   1. role specs -> ~/.kiro/agents (+ crew/agents)
#   2. pipeline repo ~/workplace/kirazy-pipeline seeded from $SRC (.kiro, template, metrics header)
#   3. QA harness checkout ~/workplace/qa-harness: public https clone tracking categorysolitaire origin/main
#      (never pinned; qa-player re-fetches main before every run) + npm ci + Playwright Chromium.
#      Chromium system libs need root: scripts/aws-crew.sh workflow does that via docker exec -u 0.
#   3b. Nova Act QA player venv ~/.venvs/nova-act (pinned nova-act + Playwright matching the harness's Chromium)
#   4. Workflows app enabled; .kiro/workflows/pdlc-pipeline.py validated and saved to the library
# Local: scripts/local-pipeline.sh          AWS: scripts/aws-crew.sh workflow   (after `push`)
# `... bash -s check` only runs the headless Chromium launch test (after system libs are installed).
set -euo pipefail
SRC="${SRC:-/workspace/repo}"
W="$HOME/workplace"; P="$W/kirazy-pipeline"; H="$W/qa-harness"
HARNESS_URL="https://github.com/joezen777/categorysolitaire.git"
G() { git -C "$1" -c user.name=kirocrew -c user.email=kirocrew@example.invalid "${@:2}"; }

if [ "${1:-}" = check ]; then
  cd "$H" && node -e 'import("playwright").then(async({chromium})=>{const b=await chromium.launch({headless:true});
    const p=await b.newPage();await p.setContent("<h1>ok</h1>");console.log("chromium launch ok",b.version());await b.close()})
    .catch(e=>{console.error("chromium launch FAILED:",e.message.split("\n")[0]);process.exit(1)})'
  exit
fi

echo "== agents"
mkdir -p ~/.kiro/agents ~/.kiro/crew/agents
# --remove-destination: files docker-cp'd by local-up.sh keep the host uid and are not writable in place
cp --remove-destination "$SRC"/.kiro/agents/*.json ~/.kiro/agents/
cp --remove-destination "$SRC"/.kiro/agents/*.json ~/.kiro/crew/agents/
kirocrew agent validate ~/.kiro/crew/agents 2>&1 | tail -1

echo "== pipeline repo $P"
mkdir -p "$P"
[ -d "$P/.git" ] || git init -q -b main "$P"
cur=$(git -C "$P" symbolic-ref --short HEAD 2>/dev/null || echo detached)
if [ "$cur" = main ] && [ -z "$(git -C "$P" status --porcelain)" ]; then
  mkdir -p "$P/.kiro" "$P/game-spec" "$P/metrics"
  for d in agents steering pdlc workflows; do rm -rf "$P/.kiro/$d"; cp -r "$SRC/.kiro/$d" "$P/.kiro/$d"; done
  cp "$SRC/game-spec/TASK.template.md" "$P/game-spec/"
  [ -f "$P/metrics/results.md" ] || printf '# Pipeline run metrics\n| date | slug | target | outcome | findings | harness SHA | notes |\n|---|---|---|---|---|---|---|\n' > "$P/metrics/results.md"
  printf 'node_modules/\ndist/\n' > "$P/.gitignore"
  G "$P" add -A && { G "$P" diff --cached --quiet || G "$P" commit -qm "0_sync_pipeline_config [kind:setup]"; }
else
  echo "   skip sync: $P is on '$cur' or dirty (a run may be in progress)"
fi
G "$P" log --oneline -1

echo "== QA harness $H (separate checkout of origin/main; the user's categorysolitaire clone is not touched)"
[ -d "$H/.git" ] || git clone -q "$HARNESS_URL" "$H"
git -C "$H" fetch -q origin main && git -C "$H" checkout -q -f origin/main
echo "   harness at $(git -C "$H" rev-parse --short HEAD)"
if [ -f "$H/qa-harness-nova-act/harness.json" ]; then
  echo "   Nova Act harness $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["harness_version"])' "$H/qa-harness-nova-act/harness.json") (qa-harness-nova-act/)"
else
  echo "   WARNING: no qa-harness-nova-act/ on categorysolitaire main yet: Nova Act QA plays will report BLOCKED"
fi
( cd "$H" && { [ -d node_modules/playwright ] || npm ci --no-audit --no-fund --loglevel=error; } \
  && npx playwright install chromium 2>&1 | tail -1 )

echo "== Nova Act QA player venv (~/.venvs/nova-act; isolated so its pins never shadow Kiro Crew's packages)"
NV="$HOME/.venvs/nova-act"; NOVA_ACT_VERSION=4.0.234.0
PWV=$(cd "$H" && node -p 'require("playwright/package.json").version' 2>/dev/null || echo 1.61.0)
if ! "$NV/bin/python" -c "import importlib.metadata as m,sys; sys.exit(m.version('nova-act')!='$NOVA_ACT_VERSION' or m.version('playwright')!='$PWV')" 2>/dev/null; then
  python3 -m venv "$NV" && "$NV/bin/pip" install -q --no-cache-dir --disable-pip-version-check "nova-act==$NOVA_ACT_VERSION" "playwright==$PWV" 2>&1 | tail -2
fi
"$NV/bin/python" -m playwright install chromium 2>&1 | tail -1   # same build as the harness's Playwright: no download
"$NV/bin/python" -c "import importlib.metadata as m; print('   nova-act', m.version('nova-act'), 'playwright', m.version('playwright'))"

echo "== workflow"
kirocrew app list 2>/dev/null | grep -q '^workflows .*enabled' || kirocrew app enable workflows 2>&1 | tail -1
python3 - "$SRC/.kiro/workflows/pdlc-pipeline.py" <<'PY'
import sys
from kiro_crew.workflows.validate import validate
from kiro_crew.workflows.library import WorkflowDefinitionLibrary
src = open(sys.argv[1]).read()
v = validate(src)
if v.save_errors:
    sys.exit("invalid workflow: " + "; ".join(v.save_errors))
meta = v.meta or {}
lib = WorkflowDefinitionLibrary()
cur = lib.get(meta["name"])
if cur is None:
    d = lib.create(source=src, name=meta["name"], description=meta.get("description", ""),
                   slug=meta["name"], exact_slug=True)
    print("   created", d["slug"], "rev", d["revision"])
elif cur.get("source") == src:
    print("   unchanged", cur["slug"], "rev", cur["revision"])
else:
    d = lib.update(cur["id"], source=src, expected_revision=cur["revision"])
    print("   updated", d["slug"] if d else "FAILED", "rev", d["revision"] if d else "-")
PY
echo "Run it from any dashboard chat: /workflow pdlc-pipeline spec <slug> <request>"
