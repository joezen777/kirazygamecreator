#!/usr/bin/env bash
# Run the categorysolitaire agentcore-browser QA harness in AgentCore Runtime and download the results.
#   scripts/agentcore-qa/run.sh --url https://<card>-solitaire.cardbrdbx.com/ [--games N] [--max-steps N]
#        [--max-seconds N] [--device iphone-15-pro] [--input tap|drag] [--model <bedrock id>] [--ref main]
#        [--out DIR] [--poll 30]
# Needs: AWS CLI v2 and credentials for opensearchdev (Mac: AWS_PROFILE; Crew instance: the instance role), plus
# either terraform outputs from infra/agentcore-qa or RUNTIME_ARN + RESULTS_BUCKET in the environment.
set -euo pipefail
cd "$(dirname "$0")/../.."
export AWS_REGION="${AWS_REGION:-us-east-1}"
[ -n "${AWS_PROFILE:-}" ] || [ -n "${AWS_EXECUTION_ENV:-}${RUNTIME_ARN:-}" ] || export AWS_PROFILE=opensearchdev
if [ "${AWS_PROFILE:-}" = categorysolitaire ]; then echo "refusing: QA/AI runs only in the opensearchdev account" >&2; exit 2; fi
mask() { perl -pe 's/\b\d{12}\b/<ACCOUNT>/g'; }

OUT="" POLL=30 ARGS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT="$2"; shift 2 ;;
    --poll) POLL="$2"; shift 2 ;;
    --url|--games|--max-steps|--max-seconds|--device|--input|--model|--ref) ARGS+=("${1#--}" "$2"); shift 2 ;;
    *) echo "unknown option $1 (see the header of $0)" >&2; exit 2 ;;
  esac
done
TF="terraform -chdir=infra/agentcore-qa"
ARN="${RUNTIME_ARN:-$($TF output -raw runtime_arn 2>/dev/null || true)}"
BUCKET="${RESULTS_BUCKET:-$($TF output -raw results_bucket 2>/dev/null || true)}"
[ -n "$ARN" ] && [ -n "$BUCKET" ] || { echo "no runtime: run scripts/agentcore-qa/deploy.sh (or set RUNTIME_ARN and RESULTS_BUCKET)" >&2; exit 2; }

WORK="$(mktemp -d)"
SESSION="kirazy-qa-$(python3 -c 'import uuid; print(uuid.uuid4())')"  # >= 33 chars, one microVM per run
python3 - "$WORK/start.json" "${ARGS[@]}" <<'PY'
import json, sys
out, a = sys.argv[1], sys.argv[2:]
body = {"action": "start"}
for k, v in zip(a[::2], a[1::2]):
    key = k.replace("-", "_")
    body[key] = int(v) if key in ("games", "max_steps", "max_seconds") else v
if "url" not in body:
    sys.exit("--url is required")
json.dump(body, open(out, "w"))
PY

invoke() {  # invoke <payload-file> <reply-file>
  aws bedrock-agentcore invoke-agent-runtime --agent-runtime-arn "$ARN" --runtime-session-id "$SESSION" \
    --content-type application/json --accept application/json --payload "fileb://$1" "$2" >/dev/null 2>"$WORK/err" \
    || { mask < "$WORK/err" >&2; return 1; }
}
field() { python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get(sys.argv[2]) or "")' "$1" "$2"; }

invoke "$WORK/start.json" "$WORK/started.json"
RUN_ID=$(field "$WORK/started.json" run_id)
[ -n "$RUN_ID" ] || { echo "start refused: $(mask < "$WORK/started.json")" >&2; exit 1; }
echo "run $RUN_ID started (session $SESSION); polling every ${POLL}s"
printf '{"action":"status","run_id":"%s"}' "$RUN_ID" > "$WORK/status.json"
while :; do
  sleep "$POLL"
  if ! invoke "$WORK/status.json" "$WORK/st.json"; then echo "   status call failed; retrying"; continue; fi
  ST=$(field "$WORK/st.json" status)
  echo "   $(date -u +%H:%M:%S) $ST  $(python3 -c 'import json,sys; t=json.load(open(sys.argv[1])).get("log_tail",""); print(t.strip().splitlines()[-1][:150] if t.strip() else "")' "$WORK/st.json" | mask)"
  [ "$ST" = RUNNING ] || break
done

OUT="${OUT:-qa-results/agentcore/$RUN_ID}"
mkdir -p "$OUT"
# sync (retried) instead of a silent cp: a long run can outlive a session token, and a partial download must be
# reported, not hidden. Re-run the printed command to finish a download.
SYNC=(aws s3 sync --only-show-errors "s3://$BUCKET/runs/$RUN_ID/" "$OUT/")
for attempt in 1 2 3; do
  if "${SYNC[@]}" 2>"$WORK/s3err"; then break; fi
  echo "   download attempt $attempt failed: $(mask < "$WORK/s3err" | tail -1)" >&2; sleep 5
done
[ -f "$OUT/harness-run.json" ] || echo "WARNING: download incomplete; finish it with: aws s3 sync s3://<results bucket>/runs/$RUN_ID/ $OUT/" >&2
python3 - "$WORK/st.json" "$OUT" <<'PY'
import json, sys, os
st = json.load(open(sys.argv[1])); out = sys.argv[2]
s = st.get("summary") or {}
h, u = s.get("harness") or {}, s.get("vision_usage") or {}
print("%s  run %s  harness %s@%s (ref %s)" % (st.get("status"), st.get("run_id"), h.get("harness_version"),
      (st.get("harness_commit") or "?")[:7], st.get("ref")))
if st.get("error"): print("error:", st["error"])
print("counts:", s.get("counts"))
print("vision: model %s, %s calls (%s JSON re-asks, %s failures), tokens in %s / out %s" % (s.get("model"), u.get("calls"),
      u.get("jsonRetries"), u.get("failures"), u.get("inputTokens"), u.get("outputTokens")))
print("results:", os.path.abspath(out), "(index.html, report.json, harness-run.json, run.log, game-*/)")
PY
[ "$(field "$WORK/st.json" status)" = DONE ]
