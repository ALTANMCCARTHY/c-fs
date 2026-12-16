#!/usr/bin/env bash
# Persistent local supervisor. The hourly scheduled research step performs
# development work; this process keeps run-queue execution and heartbeats alive
# between triggers. A single flock prevents duplicate supervisors.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOCK="$ROOT/campaign/supervisor.lock"
LOG="$ROOT/campaign/supervisor.log"
END=$(date -d '2026-12-21 01:00:00 +0800' +%s)
exec 9>"$LOCK"
if ! flock -n 9; then
  echo "$(date -Is) another supervisor holds the lock" >> "$LOG"
  exit 0
fi
echo "$(date -Is) supervisor started pid=$$" >> "$LOG"
while [ "$(date +%s)" -lt "$END" ]; do
  python3 "$ROOT/scripts/campaign_step.py" >> "$LOG" 2>&1
  sleep 47
done
echo "$(date -Is) campaign deadline reached" >> "$LOG"
