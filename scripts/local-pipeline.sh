#!/usr/bin/env bash
# Local equivalent of `scripts/aws-crew.sh workflow`: install the PDLC pipeline into the running local
# kirocrew container (roles, pipeline repo, QA harness on categorysolitaire main, Chromium, workflow).
# No container restart. Chromium system libs are installed live as root; local/Dockerfile bakes them in
# on the next image rebuild.
set -euo pipefail
cd "$(dirname "$0")/.."
docker exec -i kirocrew bash -s < scripts/pipeline-setup.sh
docker exec -u 0 -e DEBIAN_FRONTEND=noninteractive kirocrew bash -c \
  'cd /home/kirocrew/workplace/qa-harness && npx playwright install-deps chromium >/dev/null 2>&1 && echo "chromium system libs ok"'
docker exec -i kirocrew bash -s check < scripts/pipeline-setup.sh
docker exec -i kirocrew bash -s < scripts/crew-personas.sh | tail -3
