#!/usr/bin/env bash
# Operate the AWS Kiro Crew instance over SSM (no SSH, no open ports).
#   scripts/aws-crew.sh shell        interactive root-capable shell (SSM Session Manager)
#   scripts/aws-crew.sh login        one-time interactive `kiro-cli login --use-device-flow` inside the kirocrew container
#   scripts/aws-crew.sh token [ttl]  mint a dashboard link by hand (normally not needed: Cognito login -> /_crew/login)
#   scripts/aws-crew.sh push         copy the crew workspace (.kiro/, game-spec/TASK.md, scripts/nova-qa at git HEAD) to the instance
#   scripts/aws-crew.sh deploy-key [repo]  per-repo GitHub deploy key in the container (default categorysolitaire); prints the PUBLIC key only
#   scripts/aws-crew.sh mcp          install pinned MCP servers (AWS docs, Terraform) from local/crew-mcp.json and probe them
#   scripts/aws-crew.sh personas     create dashboard personas (crew-<role>) linked to the role files (run after push)
#   scripts/aws-crew.sh workflow     install the PDLC pipeline + QA harness + Nova Act venv + Chromium (after push; no restart)
#   scripts/aws-crew.sh status       containers, memory/swap, kirocrew doctor
#   scripts/aws-crew.sh reload       re-run the auth layer (/opt/kirazy/auth-up.sh) after changing allowed_email_domain
#   scripts/aws-crew.sh crew-logout  revoke every Crew dashboard session (users re-enter via Cognito + broker)
#   scripts/aws-crew.sh auth-logs    recent broker / oauth2-proxy / nginx logs (contain user emails: don't paste them)
# Env: AWS_PROFILE (default opensearchdev), AWS_REGION (default us-east-1), INSTANCE_ID / CREW_URL (default: terraform outputs).
# shell/login/token need the Session Manager plugin: brew install --cask session-manager-plugin
set -euo pipefail
cd "$(dirname "$0")/.."
export AWS_PROFILE="${AWS_PROFILE:-opensearchdev}" AWS_REGION="${AWS_REGION:-us-east-1}"
tf() { terraform -chdir=infra/terraform output -raw "$1"; }
ID="${INSTANCE_ID:-$(tf instance_id)}"

# Run a shell script on the instance via SSM Run Command and print its stdout/stderr.
# Note: Run Command output is kept in SSM command history, so never use it for secrets (token uses a session).
run() {
  local params cid
  params=$(python3 -c 'import json,sys; print(json.dumps({"commands": [sys.stdin.read()]}))')
  cid=$(aws ssm send-command --instance-ids "$ID" --document-name AWS-RunShellScript \
    --parameters "$params" --timeout-seconds 600 --query Command.CommandId --output text)
  aws ssm wait command-executed --command-id "$cid" --instance-id "$ID" 2>/dev/null || true
  aws ssm get-command-invocation --command-id "$cid" --instance-id "$ID" \
    --query '[Status,StandardOutputContent,StandardErrorContent]' --output text
}
interactive() { aws ssm start-session --target "$ID" --document-name AWS-StartInteractiveCommand --parameters "command=$1"; }

case "${1:-}" in
  shell) aws ssm start-session --target "$ID" ;;
  login) interactive "sudo docker exec -it kirocrew kiro-cli login --use-device-flow" ;;
  token)
    url="${CREW_URL:-$(tf url)}"
    interactive "sudo docker exec kirocrew kirocrew token --ttl ${2:-2h}" | sed -E "s#https?://(localhost|127\.0\.0\.1|0\.0\.0\.0):5476#$url#g" ;;
  push)
    # Small (~25 KB) tarball inline in the SSM command; agents/steering/spec + scripts/nova-qa (the Nova Act QA runner,
    # /workspace/repo/scripts/nova-qa in the container), from committed HEAD.
    b64=$(git archive --format=tar.gz HEAD .kiro game-spec/TASK.md game-spec/TASK.template.md scripts/nova-qa | base64 | tr -d '\n')
    run <<EOF
set -euo pipefail
R=/opt/kirazy/repo
U=\$(docker exec kirocrew id -u):\$(docker exec kirocrew id -g)
echo '$b64' | base64 -d | tar -xz -C \$R
printf 'node_modules/\ndist/\n' > \$R/.gitignore
chown -R \$U \$R
G="docker exec -w /workspace/repo kirocrew git -c user.name=kirocrew -c user.email=kirocrew@example.invalid"
[ -d \$R/.git ] || \$G init -q -b main
\$G add -A && { \$G diff --cached --quiet || \$G commit -qm "0_sync_crew_workspace_from_$(git rev-parse --short HEAD) [kind:setup]"; }
docker exec kirocrew sh -c 'mkdir -p ~/.kiro/agents ~/.kiro/crew/agents && cp /workspace/repo/.kiro/agents/*.json ~/.kiro/agents/ && cp /workspace/repo/.kiro/agents/*.json ~/.kiro/crew/agents/'
\$G log --oneline -3 && ls \$R \$R/.kiro/agents
EOF
    ;;
  deploy-key)
    # Per-repo GitHub deploy key inside the container (GitHub forbids reusing one key across repos). Idempotent.
    # Usage: scripts/aws-crew.sh deploy-key [repo-name]   (default categorysolitaire; owner is joezen777)
    # Prints ONLY the public key. Add it at GitHub repo > Settings > Deploy keys, tick 'Allow write access' to let the crew push.
    # In the container, clone/push with:  git clone git@github.com-<repo>:joezen777/<repo>.git   (host alias maps to that repo's key)
    repo="${2:-categorysolitaire}"
    run <<EOF
set -e
docker exec -u 0 kirocrew sh -c 'command -v ssh-keygen >/dev/null || (DEBIAN_FRONTEND=noninteractive apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends openssh-client >/dev/null 2>&1)'
docker exec kirocrew bash -c '
set -e; umask 077; mkdir -p ~/.ssh; R=$repo; K=~/.ssh/deploy_\$R
rm -f ~/.ssh/deploy_key ~/.ssh/deploy_key.pub
[ -f \$K ] || ssh-keygen -q -t ed25519 -N "" -C "kirocrew-deploy-\$R" -f \$K
curl -fsS https://api.github.com/meta | python3 -c "import json,sys; [print(\"github.com \"+k) for k in json.load(sys.stdin)[\"ssh_keys\"]]" > ~/.ssh/known_hosts
for h in \$(ls ~/.ssh/deploy_*.pub | sed "s#.*/deploy_##; s#\\.pub##"); do
  printf "Host github.com-%s\n  HostName github.com\n  User git\n  IdentityFile ~/.ssh/deploy_%s\n  IdentitiesOnly yes\n  StrictHostKeyChecking yes\n" \$h \$h
done > ~/.ssh/config
chmod 600 ~/.ssh/config ~/.ssh/known_hosts; echo "PUBLIC KEY (\$R):"; cat \$K.pub; ssh-keygen -lf \$K.pub'
EOF
    ;;
  mcp)
    # Merge the pinned MCP servers from local/crew-mcp.json into the container's ~/.kiro/crew/mcp.json, then probe them.
    b64=$(base64 < local/crew-mcp.json | tr -d '\n')
    run <<EOF
echo '$b64' | base64 -d > /tmp/crew-mcp.json
docker cp /tmp/crew-mcp.json kirocrew:/tmp/crew-mcp.json && rm -f /tmp/crew-mcp.json
docker exec kirocrew python3 -c '
import json,os
p=os.path.expanduser("~/.kiro/crew/mcp.json"); n=json.load(open("/tmp/crew-mcp.json"))
try: cur=json.load(open(p))
except Exception: cur={}
cur.setdefault("mcpServers",{}).update(n["mcpServers"])   # merge: keep servers added in the dashboard
json.dump(cur,open(p,"w"),indent=2); print("servers:",sorted(cur["mcpServers"]))'
docker exec kirocrew sh -c 'chmod 600 ~/.kiro/crew/mcp.json; cat ~/.kiro/crew/mcp.json | head -3'
docker exec kirocrew kirocrew doctor 2>&1 | grep -i -A12 -E '^MCP|mcp server|probe' | head -30
EOF
    ;;
  personas)
    # Create one dashboard persona (crew agent) per role, linked to its role file. Idempotent. Run `push` first.
    b64=$(base64 < scripts/crew-personas.sh | tr -d '\n')
    run <<EOF
echo '$b64' | base64 -d | docker exec -i kirocrew bash -s
EOF
    ;;
  workflow)
    # PDLC pipeline (docs/pipeline.md): roles, ~/workplace/kirazy-pipeline, ~/workplace/qa-harness, Workflows app,
    # library entry 'pdlc-pipeline'. Chromium system libs are installed LIVE as root (no container restart);
    # local/Dockerfile bakes them in on the next rebuild. Never touches ~/workplace/categorysolitaire.
    b64=$(base64 < scripts/pipeline-setup.sh | tr -d '\n')
    run <<EOF
set -e
echo '$b64' | base64 -d > /tmp/pipeline-setup.sh
docker exec -i kirocrew bash -s < /tmp/pipeline-setup.sh 2>&1 | tail -14
docker exec -u 0 -e DEBIAN_FRONTEND=noninteractive kirocrew bash -c 'cd /home/kirocrew/workplace/qa-harness && npx playwright install-deps chromium >/dev/null 2>&1 && echo "chromium system libs ok"'
docker exec -i kirocrew bash -s check < /tmp/pipeline-setup.sh
rm -f /tmp/pipeline-setup.sh
EOF
    ;;
  status)
    run <<'EOF'
docker ps --format '{{.Names}}\t{{.Status}}'
free -m
docker stats --no-stream --format '{{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}'
docker exec kirocrew kirocrew doctor 2>&1 | tail -25
docker exec kirocrew node --version
EOF
    ;;
  reload) run <<'EOF'
/opt/kirazy/auth-up.sh 2>&1 | tail -8
EOF
    ;;
  crew-logout) run <<'EOF'
docker exec kirocrew kirocrew logout 2>&1 | tail -3
EOF
    ;;
  auth-logs) run <<'EOF'
journalctl -u kirazy-broker --no-pager -n 20 -o cat
docker logs --tail 20 oauth2-proxy 2>&1
docker logs --tail 20 nginx 2>&1
EOF
    ;;
  *) sed -n '2,13p' "$0"; exit 2 ;;
esac
