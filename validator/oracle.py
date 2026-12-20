"""Deterministic market/DeFi risk snapshot and ground-truth oracle."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

import os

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
        with _http_client(timeout) as client:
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


# ---------------------------------------------------------------------------
# Live feed oracle, Checkpoint 2.
# Primary: Binance public market data via data-api.binance.vision, no key.
# Settlement check: DeFiLlama historical prices, confidence 0.9 or higher.
# Cross-check: CoinGecko, key only from COINGECKO_API_KEY env, never in repo.
# If every live source fails, callers fall back to the replay snapshot and
# mark the round replay. A price is never invented.
# ---------------------------------------------------------------------------


def _http_client(timeout: float) -> httpx.Client:
    """Client that honours an explicit proxy env but ignores NO_PROXY parsing.

    Some hosts carry bracketed IPv6 entries in NO_PROXY that httpx rejects.
    Reading the proxy directly keeps live feeds working there and on plain
    hosts with no proxy set.
    """
    proxy = os.getenv("HTTPS_PROXY") or os.getenv("https_proxy") or None
    ca_bundle = os.getenv("SSL_CERT_FILE") or os.getenv("REQUESTS_CA_BUNDLE")
    verify = ca_bundle if ca_bundle and os.path.exists(ca_bundle) else True
    return httpx.Client(timeout=timeout, proxy=proxy, trust_env=False, verify=verify)

BINANCE_BASE = os.getenv("VERISIGNAL_BINANCE_BASE", "https://data-api.binance.vision")
DEFILLAMA_BASE = os.getenv("VERISIGNAL_DEFILLAMA_BASE", "https://coins.llama.fi")
COINGECKO_BASE = os.getenv("VERISIGNAL_COINGECKO_BASE", "https://api.coingecko.com/api/v3")

BINANCE_SYMBOLS = {
    "BTC-PERP": "BTCUSDT",
    "ETH-PERP": "ETHUSDT",
    "SOL-PERP": "SOLUSDT",
    "USDC-USD": "USDCUSDT",
    "USDT-USD": "USDTUSDC",
}
LLAMA_IDS = {
    "BTC-PERP": "coingecko:bitcoin",
    "ETH-PERP": "coingecko:ethereum",
    "SOL-PERP": "coingecko:solana",
    "USDC-USD": "coingecko:usd-coin",
    "USDT-USD": "coingecko:tether",
    "stETH-ETH": "coingecko:staked-ether",
}
COINGECKO_IDS = {
    "BTC-PERP": "bitcoin",
    "ETH-PERP": "ethereum",
    "SOL-PERP": "solana",
    "USDC-USD": "usd-coin",
    "USDT-USD": "tether",
    "stETH-ETH": "staked-ether",
}
PEG_ASSETS = {"USDC-USD", "USDT-USD", "stETH-ETH"}


@dataclass(frozen=True)
class LiveSnapshot:
    snapshot: MarketSnapshot
    prices: dict[str, float]
    sources: dict[str, str]


def derive_features(asset: str, price: float, change_24h_pct: float, high: float, low: float) -> dict[str, float]:
    """Map live ticker stats into the same feature shape replay uses."""
    last = max(1e-9, price)
    spread_vol = (high - low) / last / 4.0 if high > low > 0 else abs(change_24h_pct) / 400.0
    peg_bps = abs(price - 1.0) * 10000.0 if asset in PEG_ASSETS and asset != "stETH-ETH" else 0.0
    return {
        "realized_vol_1h": round(float(min(0.20, max(0.0005, spread_vol))), 6),
        "funding_bps": round(float(change_24h_pct) * 0.6, 4),
        "dex_depth_drop": round(float(min(1.0, abs(change_24h_pct) / 100.0 * 2.5)), 6),
        "peg_dev_bps": round(float(min(150.0, peg_bps)), 4),
        "orderflow_imbalance": round(float(max(-1.0, min(1.0, change_24h_pct / 10.0))), 6),
        "tvl_outflow_pct": 0.01,
        "price": round(float(price), 8),
    }


def settle_targets(
    assets: Iterable[str],
    start_prices: dict[str, float],
    end_prices: dict[str, float],
    start_features: dict[str, dict[str, float]],
) -> dict[str, list[float]]:
    """Ground truth at T plus horizon, from realized price moves.

    vol spike: absolute move of 0.35 percent or more over the horizon.
    depeg: peg asset ends 20 bps or more from 1.0, or moves 20 bps or more.
    liquidity stress: scaled absolute move plus depth drop feature.
    funding dislocation: absolute move of 0.8 percent or more.
    Assets missing either price settle to the uninformative 0.5 row and are
    named in the round log by the caller, never silently scored as calm.
    """
    targets: dict[str, list[float]] = {}
    for asset in assets:
        p0 = start_prices.get(asset)
        p1 = end_prices.get(asset)
        if not p0 or not p1 or p0 <= 0:
            targets[asset] = [0.5, 0.5, 0.5, 0.5]
            continue
        ret = (p1 - p0) / p0
        depth = float(start_features.get(asset, {}).get("dex_depth_drop", 0.1))
        y_vol = 1.0 if abs(ret) >= 0.0035 else 0.0
        if asset in PEG_ASSETS and asset != "stETH-ETH":
            y_depeg = 1.0 if (abs(p1 - 1.0) >= 0.002 or abs(ret) >= 0.002) else 0.0
        else:
            y_depeg = 1.0 if abs(ret) >= 0.02 else 0.0
        y_liq = float(min(1.0, max(0.0, abs(ret) * 40.0 + depth * 0.5)))
        y_fund = 1.0 if abs(ret) >= 0.008 else 0.0
        targets[asset] = [y_vol, y_depeg, round(y_liq, 6), y_fund]
    return targets


def fetch_binance_prices(assets: Iterable[str], timeout: float = 6.0, client: httpx.Client | None = None) -> dict[str, dict[str, float]]:
    """Live prices and 24h stats from Binance public data, no key."""
    wanted = {BINANCE_SYMBOLS[a]: a for a in assets if a in BINANCE_SYMBOLS}
    if not wanted:
        return {}
    own = client is None
    client = client or _http_client(timeout)
    try:
        resp = client.get(f"{BINANCE_BASE}/api/v3/ticker/24hr")
        resp.raise_for_status()
        out: dict[str, dict[str, float]] = {}
        for row in resp.json():
            asset = wanted.get(row.get("symbol", ""))
            if asset:
                out[asset] = {
                    "price": float(row["lastPrice"]),
                    "change_24h_pct": float(row["priceChangePercent"]),
                    "high": float(row["highPrice"]),
                    "low": float(row["lowPrice"]),
                }
        return out
    finally:
        if own:
            client.close()


def fetch_defillama_prices(
    assets: Iterable[str],
    timestamp: int | None = None,
    timeout: float = 6.0,
    client: httpx.Client | None = None,
) -> dict[str, float]:
    """DeFiLlama current or historical prices. Confidence below 0.9 fails."""
    ids = {LLAMA_IDS[a]: a for a in assets if a in LLAMA_IDS}
    if not ids:
        return {}
    path = f"/prices/historical/{timestamp}/" if timestamp else "/prices/current/"
    url = DEFILLAMA_BASE + path + ",".join(ids.keys())
    own = client is None
    client = client or _http_client(timeout)
    try:
        resp = client.get(url)
        resp.raise_for_status()
        coins = resp.json().get("coins", {})
        out: dict[str, float] = {}
        for coin_id, asset in ids.items():
            row = coins.get(coin_id) or {}
            if float(row.get("confidence", 0.0)) >= 0.9 and row.get("price"):
                out[asset] = float(row["price"])
        return out
    finally:
        if own:
            client.close()


def fetch_coingecko_prices(assets: Iterable[str], timeout: float = 6.0, client: httpx.Client | None = None) -> dict[str, float]:
    """CoinGecko cross-check, one batched call. Key from env only."""
    ids = {COINGECKO_IDS[a]: a for a in assets if a in COINGECKO_IDS}
    if not ids:
        return {}
    headers = {}
    key = os.getenv("COINGECKO_API_KEY", "")
    if key:
        headers["x-cg-demo-api-key"] = key
    own = client is None
    client = client or _http_client(timeout)
    try:
        resp = client.get(
            f"{COINGECKO_BASE}/simple/price",
            params={"ids": ",".join(ids.keys()), "vs_currencies": "usd", "include_24hr_change": "true"},
            headers=headers,
        )
        resp.raise_for_status()
        data = resp.json()
        return {asset: float(data[cid]["usd"]) for cid, asset in ids.items() if cid in data and data[cid].get("usd")}
    finally:
        if own:
            client.close()


def fetch_live_snapshot(assets: Iterable[str] = DEFAULT_ASSETS, timeout: float = 6.0) -> LiveSnapshot | None:
    """Live snapshot at T. Binance primary, DeFiLlama and CoinGecko fill gaps.

    Returns None when no source answers, so the validator falls back to a
    replay round and labels it replay.
    """
    asset_list = list(assets)
    prices: dict[str, float] = {}
    sources: dict[str, str] = {}
    stats: dict[str, dict[str, float]] = {}
    try:
        stats = fetch_binance_prices(asset_list, timeout=timeout)
        for asset, row in stats.items():
            prices[asset] = row["price"]
            sources[asset] = "binance"
    except Exception:
        stats = {}
    missing = [a for a in asset_list if a not in prices]
    if missing:
        try:
            for asset, price in fetch_defillama_prices(missing, timeout=timeout).items():
                prices[asset] = price
                sources[asset] = "defillama"
        except Exception:
            pass
    missing = [a for a in asset_list if a not in prices]
    if missing:
        try:
            for asset, price in fetch_coingecko_prices(missing, timeout=timeout).items():
                prices[asset] = price
                sources[asset] = "coingecko"
        except Exception:
            pass
    if not prices:
        return None
    features: dict[str, dict[str, float]] = {}
    for asset in asset_list:
        row = stats.get(asset, {})
        price = prices.get(asset, 0.0)
        if price > 0:
            features[asset] = derive_features(
                asset, price, row.get("change_24h_pct", 0.0), row.get("high", 0.0), row.get("low", 0.0)
            )
        else:
            features[asset] = {
                "realized_vol_1h": 0.008, "funding_bps": 0.5, "dex_depth_drop": 0.08,
                "peg_dev_bps": 1.5, "orderflow_imbalance": 0.0, "tvl_outflow_pct": 0.005, "price": 0.0,
            }
            sources[asset] = "missing"
    ts = datetime.now(timezone.utc).isoformat()
    round_id = f"live-{int(datetime.now(timezone.utc).timestamp())}"
    snap_hash = sha256_hex({"round_id": round_id, "ts": ts, "features": features, "sources": sources})
    snap = MarketSnapshot(
        round_id=round_id, timestamp_utc=ts, source="live_public",
        features_by_asset=features, snapshot_hash=snap_hash,
    )
    return LiveSnapshot(snapshot=snap, prices=prices, sources=sources)


def fetch_settlement_prices(
    assets: Iterable[str], settle_timestamp: int, timeout: float = 6.0
) -> dict[str, float]:
    """Prices at T plus horizon. DeFiLlama historical first, Binance fallback."""
    asset_list = list(assets)
    prices: dict[str, float] = {}
    try:
        prices.update(fetch_defillama_prices(asset_list, timestamp=settle_timestamp, timeout=timeout))
    except Exception:
        pass
    missing = [a for a in asset_list if a not in prices]
    if missing:
        try:
            for asset, row in fetch_binance_prices(missing, timeout=timeout).items():
                prices[asset] = row["price"]
        except Exception:
            pass
    return prices
