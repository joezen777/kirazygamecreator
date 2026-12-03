#!/usr/bin/env bash
# Start Colima (if needed) and the local Kiro Crew container, then install repo agents.
set -euo pipefail
cd "$(dirname "$0")/.."
REPO="$(pwd)"
colima status >/dev/null 2>&1 || colima start --cpu 4 --memory 8 --disk 30
docker build -q -t kirocrew-node:local -f local/Dockerfile local >/dev/null
if ! docker ps -a --format '{{.Names}}' | grep -qx kirocrew; then
  docker run -d --name kirocrew --restart unless-stopped \
    -p 127.0.0.1:5476:5476 \
    -v kirocrew-home:/home/kirocrew \
    -v "$REPO":/workspace/repo \
    --security-opt "seccomp=$REPO/local/kirocrew-seccomp.json" \
    --security-opt apparmor=unconfined \
    -e KIROCREW_TELEMETRY_DISABLED=1 \
    kirocrew-node:local
else
  docker start kirocrew >/dev/null
fi
sleep 8
docker exec kirocrew sh -c 'mkdir -p ~/.kiro/agents ~/.kiro/crew/agents'
for f in .kiro/agents/*.json; do
  docker cp "$f" kirocrew:/home/kirocrew/.kiro/agents/
  docker cp "$f" kirocrew:/home/kirocrew/.kiro/crew/agents/
done
# Unattended Task Runner needs an explicit tool allowlist (runs inside the Crew sandbox, behind its deny-list).
docker exec kirocrew kirocrew config set hooks '{"auto_approve_tools":["Write File","Read File","Edit File","List Directory","Search Files","Find Files","Grep","Glob","cd *","ls *","cat *","npm *","npx *","node *","git *","mkdir *","cp *","mv *","curl -s* http://127.0.0.1*","pwd","echo *","sed *","test *"]}' >/dev/null
docker exec kirocrew git config --global --add safe.directory /workspace/repo
docker logs kirocrew 2>&1 | grep '\[entrypoint\]' || true
cat <<M
Next (first time only):  docker exec -it kirocrew kiro-cli login
Dashboard link:          docker exec kirocrew kirocrew token --ttl 2h
M
