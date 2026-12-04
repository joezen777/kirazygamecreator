#!/usr/bin/env bash
# Create one dashboard persona (crew agent) per role file in .kiro/agents, linked to that role's prompt/tools.
# Runs INSIDE the kirocrew container. Idempotent. Usage (inside container): crew-personas.sh
# From the Mac:  local  -> docker exec kirocrew bash /dev/stdin < scripts/crew-personas.sh
#                aws    -> scripts/aws-crew.sh personas
set -u
for role in product-owner architect visual-designer implementer qa-verifier reviewer qa-player ops-keeper; do
  disp=$(echo "$role" | sed 's/-/ /g; s/\b./\u&/g')
  p="crew-$role"   # a persona cannot share a name with its role template
  kirocrew agent create --name "$p" --display-name "$disp" 2>&1 | tail -1
  kirocrew agent update "$p" --kiro-agent "$role" 2>&1 | tail -1
done
kirocrew agent list | cut -c1-90
