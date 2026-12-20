"""Serve VeriSignal miner axons, honest and adversarial, on one host.

Each miner gets its own wallet hotkey and port. Wallets are created under
VERISIGNAL_WALLET_PATH with mode 700 on the directory. Key material is never
printed. On-chain axon announcement is separate, see bootstrap_testnet.py,
because the announced IP must be reachable by validators.

Usage:
  python scripts/serve_miners.py                # honest three plus adversaries
  VERISIGNAL_MINERS=ensemble,baseline python scripts/serve_miners.py
Ports start at VERISIGNAL_MINER_BASE_PORT, default 8091, in listed order.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import bittensor_wallet as bw
import uvicorn

from miners.adversarial_miners import (
    DelayedCopierPredictor,
    LazyConstantPredictor,
    SybilClonePredictor,
)
from miners.base import create_miner_app
from miners.baseline import BaselinePredictor
from miners.ensemble import EnsemblePredictor
from miners.regime import RegimePredictor

PREDICTORS = {
    "ensemble": EnsemblePredictor,
    "baseline": BaselinePredictor,
    "regime": RegimePredictor,
    "lazy": LazyConstantPredictor,
    "copier": DelayedCopierPredictor,
    "sybil1": SybilClonePredictor,
    "sybil2": SybilClonePredictor,
    "sybil3": SybilClonePredictor,
}
DEFAULT_MINERS = "ensemble,baseline,regime,lazy,copier,sybil1,sybil2,sybil3"


def ensure_wallet(name: str, wallet_path: str) -> bw.Wallet:
    wallet = bw.Wallet(name=name, hotkey="default", path=wallet_path)
    if not wallet.coldkey_file.exists_on_device():
        wallet.create_new_coldkey(n_words=12, use_password=False, overwrite=False, suppress=True)
    if not wallet.hotkey_file.exists_on_device():
        wallet.create_new_hotkey(n_words=12, use_password=False, overwrite=False, suppress=True)
    return wallet


def main() -> None:
    wallet_path = os.path.expanduser(os.getenv("VERISIGNAL_WALLET_PATH", "~/.bittensor/wallets"))
    Path(wallet_path).mkdir(parents=True, exist_ok=True)
    os.chmod(wallet_path, 0o700)
    base_port = int(os.getenv("VERISIGNAL_MINER_BASE_PORT", "8091"))
    names = [n.strip() for n in os.getenv("VERISIGNAL_MINERS", DEFAULT_MINERS).split(",") if n.strip()]
    servers = []
    for i, name in enumerate(names):
        if name not in PREDICTORS:
            raise SystemExit(f"unknown miner {name}, choose from {sorted(PREDICTORS)}")
        wallet = ensure_wallet(f"verisignal-miner-{name}", wallet_path)
        app = create_miner_app(PREDICTORS[name](), wallet, require_validator_signature=True)
        port = base_port + i
        server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=port, log_level="warning"))
        thread = threading.Thread(target=server.run, daemon=True, name=f"miner-{name}")
        thread.start()
        servers.append(server)
        print(f"miner {name} hotkey={wallet.hotkeypub.ss58_address} port={port}", flush=True)
    print("all miners serving, Ctrl-C to stop", flush=True)
    try:
        while True:
            time.sleep(5)
    except KeyboardInterrupt:
        for server in servers:
            server.should_exit = True


if __name__ == "__main__":
    main()
