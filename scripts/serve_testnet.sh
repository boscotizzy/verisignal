#!/usr/bin/env bash
# VeriSignal testnet serving with auto-resume.
# The serving host pauses roughly every 8 hours and on cooldown. This wrapper
# restarts miners, gateway, and validator whenever they exit, so serving
# resumes after a pause without manual steps. Logs land in VERISIGNAL_LOG_DIR.
set -u
cd "$(dirname "$0")/.."
export PYTHONPATH=.
export VERISIGNAL_NETWORK="${VERISIGNAL_NETWORK:-wss://test.finney.opentensor.ai:443}"
export VERISIGNAL_NETUID="${VERISIGNAL_NETUID:-710}"
export VERISIGNAL_STATE_FILE="${VERISIGNAL_STATE_FILE:-$HOME/verisignal-consensus-state.json}"
LOG_DIR="${VERISIGNAL_LOG_DIR:-$HOME/verisignal-logs}"
mkdir -p "$LOG_DIR"
PY="${VERISIGNAL_PYTHON:-python3}"

run_forever() {
  local name="$1"; shift
  while true; do
    echo "[$(date -u +%FT%TZ)] starting $name" >> "$LOG_DIR/$name.log"
    "$@" >> "$LOG_DIR/$name.log" 2>&1
    echo "[$(date -u +%FT%TZ)] $name exited, restarting in 10s" >> "$LOG_DIR/$name.log"
    sleep 10
  done
}

run_forever miners "$PY" scripts/serve_miners.py &
run_forever gateway "$PY" -m uvicorn gateway.app:app --host 0.0.0.0 --port "${VERISIGNAL_GATEWAY_PORT:-8080}" &
if [ "${VERISIGNAL_RUN_VALIDATOR:-1}" = "1" ]; then
  run_forever validator "$PY" scripts/run_validator_live.py --rounds 0 --submit-weights &
fi
wait
