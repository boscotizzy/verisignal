"""Configuration dataclasses and defaults for the VeriSignal subnet."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


DEFAULT_ASSETS: tuple[str, ...] = (
    "BTC-PERP",
    "ETH-PERP",
    "SOL-PERP",
    "USDC-USD",
    "USDT-USD",
    "stETH-ETH",
)


@dataclass(frozen=True)
class SubnetConfig:
    """Runtime settings for VeriSignal validator, miners, and gateway."""

    network: str = os.getenv("VERISIGNAL_NETWORK", "ws://127.0.0.1:9944")
    netuid: int = int(os.getenv("VERISIGNAL_NETUID", "2"))
    wallet_name: str = os.getenv("VERISIGNAL_WALLET_NAME", "verisignal-local-val")
    wallet_hotkey: str = os.getenv("VERISIGNAL_WALLET_HOTKEY", "default")
    wallet_path: str = os.getenv("VERISIGNAL_WALLET_PATH", "/tmp/verisignal-localnet-wallets")
    localnet_host_override: str | None = os.getenv("VERISIGNAL_LOCALNET_HOST_OVERRIDE", "127.0.0.1")
    horizon_seconds: int = int(os.getenv("VERISIGNAL_HORIZON_SECONDS", "300"))
    query_timeout_seconds: float = float(os.getenv("VERISIGNAL_QUERY_TIMEOUT", "4.0"))
    ema_alpha: float = float(os.getenv("VERISIGNAL_EMA_ALPHA", "0.30"))
    similarity_threshold: float = float(os.getenv("VERISIGNAL_SIMILARITY_THRESHOLD", "0.985"))
    similarity_penalty_strength: float = float(os.getenv("VERISIGNAL_SIMILARITY_PENALTY", "0.85"))
    commit_reveal_enabled: bool = os.getenv("VERISIGNAL_COMMIT_REVEAL", "true").lower() == "true"
    state_file: str = os.getenv("VERISIGNAL_STATE_FILE", "/tmp/verisignal-consensus-state.json")
    assets: tuple[str, ...] = field(default_factory=lambda: DEFAULT_ASSETS)
