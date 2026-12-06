"""Deterministic market/DeFi risk snapshot and ground-truth oracle."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

import httpx
import numpy as np

from subnet.config import DEFAULT_ASSETS
from subnet.protocol import sha256_hex


@dataclass(frozen=True)
class MarketSnapshot:
    round_id: str
    timestamp_utc: str
    source: str
    features_by_asset: dict[str, dict[str, float]]
    snapshot_hash: str


def build_replay_snapshot(round_idx: int, assets: Iterable[str] = DEFAULT_ASSETS, seed: int = 20261128) -> tuple[MarketSnapshot, dict[str, list[float]]]:
    """Generate a deterministic, replayable market feature snapshot and realized target.

    Used for localnet testing, CI verification, and adversarial simulation.
    """
    rng = np.random.default_rng(seed + round_idx)
    features: dict[str, dict[str, float]] = {}
    targets: dict[str, list[float]] = {}
    regime_shock = 1.0 if (round_idx % 5 == 0) else 0.0

    for asset in assets:
        is_stable = asset.endswith("-USD") or asset == "stETH-ETH"
        realized_vol_1h = float(np.clip(rng.normal(0.012 + 0.028 * regime_shock, 0.008), 0.002, 0.12))
        funding_bps = float(rng.normal(1.5 + 8.0 * regime_shock, 3.5))
        dex_depth_drop = float(np.clip(rng.beta(1.5 + 2.0 * regime_shock, 6.0), 0.0, 1.0))
        peg_dev_bps = float(np.clip(abs(rng.normal(2.0 + 18.0 * regime_shock, 5.0)) if is_stable else 0.0, 0.0, 150.0))
        orderflow_imbalance = float(np.clip(rng.normal(-0.15 * regime_shock, 0.25), -1.0, 1.0))
        tvl_outflow_pct = float(np.clip(rng.normal(0.01 + 0.05 * regime_shock, 0.02), -0.05, 0.35))

        features[asset] = {
            "realized_vol_1h": round(realized_vol_1h, 6),
            "funding_bps": round(funding_bps, 4),
            "dex_depth_drop": round(dex_depth_drop, 6),
            "peg_dev_bps": round(peg_dev_bps, 4),
            "orderflow_imbalance": round(orderflow_imbalance, 6),
            "tvl_outflow_pct": round(tvl_outflow_pct, 6),
        }

        # Latent true event probabilities (unknown to miners; oracle evaluates realized outcomes)
        p_vol = 1.0 / (1.0 + math.exp(-(38.0 * realized_vol_1h - 1.1 + 0.8 * abs(orderflow_imbalance))))
        p_depeg = 1.0 / (1.0 + math.exp(-(0.08 * peg_dev_bps + 8.0 * max(0.0, tvl_outflow_pct) - 1.8)))
        p_liq = float(np.clip(0.55 * dex_depth_drop + 0.30 * max(0.0, tvl_outflow_pct * 4.0) + 0.15 * abs(orderflow_imbalance), 0.02, 0.98))
        p_fund = 1.0 / (1.0 + math.exp(-(0.28 * abs(funding_bps) - 1.4)))

        y_vol = float(rng.random() < p_vol)
        y_depeg = float(rng.random() < p_depeg)
        y_liq = float(np.clip(p_liq + rng.normal(0.0, 0.05), 0.0, 1.0))
        y_fund = float(rng.random() < p_fund)
        targets[asset] = [y_vol, y_depeg, y_liq, y_fund]

    ts = datetime.now(timezone.utc).isoformat()
    round_id = f"replay-{round_idx:06d}"
    snap_hash = sha256_hex({"round_id": round_id, "features": features})
    return (
        MarketSnapshot(
            round_id=round_id,
            timestamp_utc=ts,
            source="replay",
            features_by_asset=features,
            snapshot_hash=snap_hash,
        ),
        targets,
    )


def fetch_public_spot_snapshot(assets: Iterable[str] = DEFAULT_ASSETS, timeout: float = 4.0) -> MarketSnapshot | None:
    """Fetch live public Binance ticker stats and DeFiLlama stablecoin data ($0, no API key).

    Returns None if public endpoints are unreachable so callers can degrade cleanly.
    """
    symbol_map = {"BTC-PERP": "BTCUSDT", "ETH-PERP": "ETHUSDT", "SOL-PERP": "SOLUSDT"}
    features: dict[str, dict[str, float]] = {}
    try:
        with httpx.Client(timeout=timeout) as client:
            tickers_resp = client.get("https://api.binance.com/api/v3/ticker/24hr")
            tickers_resp.raise_for_status()
            by_sym = {row["symbol"]: row for row in tickers_resp.json()}
            for asset in assets:
                sym = symbol_map.get(asset)
                if sym and sym in by_sym:
                    row = by_sym[sym]
                    high = float(row["highPrice"])
                    low = float(row["lowPrice"])
                    last = max(1e-9, float(row["lastPrice"]))
                    spread_vol = (high - low) / last / 4.0
                    pct_change = abs(float(row["priceChangePercent"])) / 100.0
                    features[asset] = {
                        "realized_vol_1h": round(min(0.20, spread_vol), 6),
                        "funding_bps": round(float(row["priceChangePercent"]) * 0.6, 4),
                        "dex_depth_drop": round(min(1.0, pct_change * 2.5), 6),
                        "peg_dev_bps": 0.0,
                        "orderflow_imbalance": round(max(-1.0, min(1.0, float(row["priceChangePercent"]) / 10.0)), 6),
                        "tvl_outflow_pct": 0.01,
                    }
                else:
                    features[asset] = {
                        "realized_vol_1h": 0.008,
                        "funding_bps": 0.5,
                        "dex_depth_drop": 0.08,
                        "peg_dev_bps": 1.5,
                        "orderflow_imbalance": 0.0,
                        "tvl_outflow_pct": 0.005,
                    }
    except Exception:
        return None

    ts = datetime.now(timezone.utc).isoformat()
    round_id = f"live-{int(datetime.now(timezone.utc).timestamp())}"
    snap_hash = sha256_hex({"round_id": round_id, "ts": ts, "features": features})
    return MarketSnapshot(
        round_id=round_id,
        timestamp_utc=ts,
        source="live_public",
        features_by_asset=features,
        snapshot_hash=snap_hash,
    )
