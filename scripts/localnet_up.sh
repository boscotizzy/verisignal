#!/usr/bin/env bash
set -euo pipefail

CONTAINER_NAME="${VERISIGNAL_LOCALNET_CONTAINER:-verisignal-localnet}"
IMAGE="${VERISIGNAL_LOCALNET_IMAGE:-ghcr.io/raofoundation/subtensor-localnet:testnet}"

if docker ps --format '{{.Names}}' | grep -qx "$CONTAINER_NAME"; then
  echo "Container $CONTAINER_NAME is already running."
else
  docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
  docker run -d --name "$CONTAINER_NAME" \
    -p 9944:9944 -p 9945:9945 \
    "$IMAGE"
fi

echo "Waiting for subtensor localnet blocks..."
for i in $(seq 1 45); do
  if docker exec "$CONTAINER_NAME" /scripts/localnet_healthcheck.sh >/dev/null 2>&1; then
    echo "Localnet healthy on ws://127.0.0.1:9944 (checked ${i}x)"
    exit 0
  fi
  sleep 2
done

echo "Localnet failed to become healthy in time" >&2
docker logs --tail 40 "$CONTAINER_NAME" >&2
exit 1
