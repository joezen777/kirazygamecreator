#!/usr/bin/env bash
# Run the game spec through Kiro Crew's Task Runner in the local container and record wall-clock time.
set -euo pipefail
cd "$(dirname "$0")/.."
docker exec kirocrew kiro-cli whoami >/dev/null 2>&1 || { echo "Not logged in: docker exec -it kirocrew kiro-cli login"; exit 3; }
start=$(date +%s); started_at=$(date -u +%FT%TZ)
docker exec kirocrew kirocrew run /workspace/repo/game-spec/TASK.md --timeout "${TIMEOUT:-7200}" | tee "metrics/run-$started_at.log"
end=$(date +%s)
{
  echo "- run started $started_at, wall minutes: $(( (end-start)/60 ))"
  echo "  - tokens/credits: copy from Kiro dashboard (Kiro does not expose totals via CLI) -> fill in below"
} >> metrics/results.md
echo "Branch: kirocrew/task/* ; see metrics/results.md"
