#!/usr/bin/env bash
set -euo pipefail

CONTAINER_NAME="${VERISIGNAL_LOCALNET_CONTAINER:-verisignal-localnet}"
docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
echo "Stopped and removed $CONTAINER_NAME."
