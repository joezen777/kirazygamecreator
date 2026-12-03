#!/usr/bin/env bash
# Stop the container (state volume kept). Pass --colima to stop the VM too.
set -euo pipefail
docker stop kirocrew 2>/dev/null || true
[ "${1:-}" = "--colima" ] && colima stop || true
