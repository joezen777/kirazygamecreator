#!/usr/bin/env bash
# Blocks commits containing secrets, 12-digit AWS account numbers, or real-looking emails.
set -uo pipefail
cd "$(git rev-parse --show-toplevel)"
bad=0
files=$(git diff --cached --name-only --diff-filter=ACM | grep -v -E '^(scripts/check-secrets.sh|\.githooks/|.*\.terraform\.lock\.hcl|.*\.(jpg|png))' || true)
[ -z "$files" ] && exit 0
added() { git diff --cached -U0 -- $files | grep '^+' | grep -v '^+++'; }
chk() { # label regex [allow-regex]
  local hits; hits=$(added | grep -E -- "$2" | { [ -n "${3:-}" ] && grep -v -E -- "$3" || cat; })
  if [ -n "$hits" ]; then echo "BLOCKED ($1):"; echo "$hits" | cut -c1-120 | head -5; bad=1; fi
}
chk "AWS access key"   'AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}'
chk "private key"      'BEGIN [A-Z ]*PRIVATE KEY'
chk "secret assignment" '(secret|password|token|api[_-]?key)[A-Za-z_]*["'"'"' ]*[:=]["'"'"' ]*[A-Za-z0-9/+_-]{16,}' 'var\.|data\.|aws_|random_|\$\{|\$\(|param|example|secret://[A-Z_]+"?,?$'
chk "AWS account number" '(^|[^0-9])[0-9]{12}([^0-9]|$)' '123456789012'
chk "email address"    '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}' '@example\.(com|invalid)|@types/|noreply@anthropic\.com|@users\.noreply\.github\.com|git@github\.com'
for f in $files; do case "$f" in *.tfstate*|*.tfvars|.env) [ "$f" = "infra/terraform/example.tfvars" ] || { echo "BLOCKED (forbidden file): $f"; bad=1; };; esac; done
[ $bad -ne 0 ] && echo "Commit blocked by scripts/check-secrets.sh. Remove the data or use placeholders." >&2
exit $bad
