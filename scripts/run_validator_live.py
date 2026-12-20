"""Live validator runner for VeriSignal NetUID 710.

Endpoints come from the chain metagraph by default. For a single host demo
where miners run locally, set VERISIGNAL_LOCAL_ENDPOINTS to a comma list of
uid:hotkey:port entries and the host override routes traffic to 127.0.0.1.
That mode is labelled local in the log and never presented as remote serving.

Usage:
  python scripts/run_validator_live.py --rounds 1 --horizon 60
  python scripts/run_validator_live.py --rounds 0 --submit-weights   # loop
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import bittensor_wallet as bw

from subnet.chain import ChainBridge, NeuronEndpoint
from subnet.config import SubnetConfig
from validator.main import VeriSignalValidator


def local_endpoints() -> list[NeuronEndpoint]:
    raw = os.getenv("VERISIGNAL_LOCAL_ENDPOINTS", "")
    endpoints = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        uid, hotkey, port = item.split(":")
        endpoints.append(
            NeuronEndpoint(
                uid=int(uid), hotkey=hotkey, coldkey="", ip="127.0.0.1",
                port=int(port), active=True, validator_permit=False, total_stake_tao=0.0,
            )
        )
    return endpoints


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=1, help="rounds to run, 0 means loop forever")
    parser.add_argument("--horizon", type=int, default=0, help="horizon seconds, default from config")
    parser.add_argument("--submit-weights", action="store_true", help="submit weights on chain each round")
    parser.add_argument("--interval", type=int, default=30, help="pause between rounds, seconds")
    args = parser.parse_args()

    cfg = SubnetConfig()
    host_override = os.getenv("VERISIGNAL_HOST_OVERRIDE") or None
    if os.getenv("VERISIGNAL_LOCAL_ENDPOINTS"):
        host_override = "127.0.0.1"
    if host_override:
        cfg = SubnetConfig(localnet_host_override=host_override)
    wallet_path = os.path.expanduser(cfg.wallet_path)
    Path(wallet_path).mkdir(parents=True, exist_ok=True)
    wallet = bw.Wallet(name=cfg.wallet_name, hotkey=cfg.wallet_hotkey, path=wallet_path)
    if not wallet.hotkey_file.exists_on_device():
        print(f"validator wallet {cfg.wallet_name} not found, creating a fresh local wallet", flush=True)
        if not wallet.coldkey_file.exists_on_device():
            wallet.create_new_coldkey(n_words=12, use_password=False, overwrite=False, suppress=True)
        wallet.create_new_hotkey(n_words=12, use_password=False, overwrite=False, suppress=True)
    bridge = ChainBridge(network=cfg.network)
    validator = VeriSignalValidator(cfg, wallet, chain=bridge)
    print(f"validator hotkey={wallet.hotkeypub.ss58_address} netuid={cfg.netuid} network={cfg.network}", flush=True)

    done = 0
    while args.rounds == 0 or done < args.rounds:
        endpoints = local_endpoints() or [n for n in bridge.fetch_neurons(cfg.netuid) if n.is_serving]
        print(f"round {done + 1} serving endpoints={[(n.uid, n.ip, n.port) for n in endpoints]}", flush=True)
        if not endpoints:
            print("no serving miners visible, waiting", flush=True)
            time.sleep(args.interval)
            continue
        consensus = validator.run_live_round(
            endpoints,
            submit_on_chain=args.submit_weights,
            horizon_seconds=args.horizon or None,
        )
        top = max(consensus.miner_scores, key=lambda r: r["weight"], default=None)
        print(
            f"round {consensus.round_id} source={consensus.data_source} "
            f"signals={len(consensus.signals)} top={top}",
            flush=True,
        )
        done += 1
        if args.rounds == 0 or done < args.rounds:
            time.sleep(args.interval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
