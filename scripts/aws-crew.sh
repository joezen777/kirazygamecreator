#!/usr/bin/env bash
# Operate the AWS Kiro Crew instance over SSM (no SSH, no open ports).
#   scripts/aws-crew.sh shell        interactive root-capable shell (SSM Session Manager)
#   scripts/aws-crew.sh login        one-time interactive `kiro-cli login` inside the kirocrew container
#   scripts/aws-crew.sh token [ttl]  mint a dashboard link (default 2h), rewritten to the CloudFront URL
#   scripts/aws-crew.sh push         copy the crew workspace (.kiro/, game-spec/TASK.md at git HEAD) to the instance
#   scripts/aws-crew.sh status       containers, memory/swap, kirocrew doctor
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
  login) interactive "sudo docker exec -it kirocrew kiro-cli login" ;;
  token)
    url="${CREW_URL:-$(tf url)}"
    interactive "sudo docker exec kirocrew kirocrew token --ttl ${2:-2h}" | sed -E "s#https?://(localhost|127\.0\.0\.1|0\.0\.0\.0):5476#$url#g" ;;
  push)
    # Small (~15 KB) tarball inline in the SSM command; agents/steering/spec only, from committed HEAD.
    b64=$(git archive --format=tar.gz HEAD .kiro game-spec/TASK.md | base64 | tr -d '\n')
    run <<EOF
set -euo pipefail
R=/opt/kirazy/repo
U=\$(docker exec kirocrew id -u):\$(docker exec kirocrew id -g)
echo '$b64' | base64 -d | tar -xz -C \$R
printf 'node_modules/\ndist/\n' > \$R/.gitignore
chown -R \$U \$R
G="docker exec -w /workspace/repo kirocrew git -c user.name=kirocrew -c user.email=kirocrew@example.invalid"
[ -d \$R/.git ] || \$G init -q -b main
\$G add -A && { \$G diff --cached --quiet || \$G commit -qm "sync crew workspace from $(git rev-parse --short HEAD)"; }
docker exec kirocrew sh -c 'mkdir -p ~/.kiro/agents ~/.kiro/crew/agents && cp /workspace/repo/.kiro/agents/*.json ~/.kiro/agents/ && cp /workspace/repo/.kiro/agents/*.json ~/.kiro/crew/agents/'
\$G log --oneline -3 && ls \$R \$R/.kiro/agents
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
  *) sed -n '2,9p' "$0"; exit 2 ;;
esac
