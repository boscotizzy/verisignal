"""Tests for the live feed oracle, settlement, and adversarial miners."""

from __future__ import annotations

import httpx

from miners.adversarial_miners import (
    DelayedCopierPredictor,
    LazyConstantPredictor,
    SybilClonePredictor,
)
from subnet.config import DEFAULT_ASSETS
from validator.oracle import (
    derive_features,
    fetch_binance_prices,
    fetch_defillama_prices,
    settle_targets,
)

ASSETS = list(DEFAULT_ASSETS)
CTX = {
    "realized_vol_1h": 0.03,
    "funding_bps": 9.0,
    "dex_depth_drop": 0.4,
    "peg_dev_bps": 30.0,
    "orderflow_imbalance": 0.5,
    "tvl_outflow_pct": 0.05,
}


def test_derive_features_shape_and_peg() -> None:
    f = derive_features("USDC-USD", 0.997, -0.1, 1.001, 0.996)
    assert set(f) >= {"realized_vol_1h", "funding_bps", "dex_depth_drop", "peg_dev_bps"}
    assert abs(f["peg_dev_bps"] - 30.0) < 0.01
    btc = derive_features("BTC-PERP", 90000.0, 2.0, 92000.0, 88000.0)
    assert btc["peg_dev_bps"] == 0.0
    assert 0.0 < btc["realized_vol_1h"] <= 0.20


def test_settle_targets_vol_depeg_and_missing() -> None:
    start = {"BTC-PERP": 90000.0, "USDC-USD": 1.0, "ETH-PERP": 3000.0}
    end = {"BTC-PERP": 90900.0, "USDC-USD": 0.997}
    feats = {a: dict(CTX) for a in ASSETS}
    targets = settle_targets(ASSETS, start, end, feats)
    assert targets["BTC-PERP"][0] == 1.0  # 1 percent move is a vol spike
    assert targets["BTC-PERP"][3] == 1.0  # and a funding dislocation
    assert targets["USDC-USD"][1] == 1.0  # 30 bps off peg
    assert targets["ETH-PERP"] == [0.5, 0.5, 0.5, 0.5]  # missing end price


def test_binance_fetch_parses_public_tickers() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[
            {"symbol": "BTCUSDT", "lastPrice": "90000", "priceChangePercent": "1.5",
             "highPrice": "92000", "lowPrice": "88000"},
            {"symbol": "DOGEUSDT", "lastPrice": "0.1", "priceChangePercent": "0",
             "highPrice": "0.1", "lowPrice": "0.1"},
        ])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    out = fetch_binance_prices(ASSETS, client=client)
    assert out["BTC-PERP"]["price"] == 90000.0
    assert "ETH-PERP" not in out


def test_defillama_confidence_gate() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"coins": {
            "coingecko:bitcoin": {"price": 90000.0, "confidence": 0.99},
            "coingecko:ethereum": {"price": 3000.0, "confidence": 0.5},
        }})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    out = fetch_defillama_prices(ASSETS, timestamp=1766000000, client=client)
    assert out == {"BTC-PERP": 90000.0}


def test_adversarial_predictors() -> None:
    lazy = LazyConstantPredictor().forecast_asset("BTC-PERP", 300, CTX)
    assert lazy.as_vector() == [0.5, 0.5, 0.5, 0.5]

    copier = DelayedCopierPredictor()
    first = copier.forecast_asset("BTC-PERP", 300, CTX)
    second = copier.forecast_asset("BTC-PERP", 300, {**CTX, "realized_vol_1h": 0.001})
    third = copier.forecast_asset("BTC-PERP", 300, CTX)
    # Each answer uses the previous round context, one round stale.
    assert second.as_vector() != first.as_vector()
    assert third.as_vector() != second.as_vector()

    clone_a = SybilClonePredictor().forecast_asset("BTC-PERP", 300, CTX)
    clone_b = SybilClonePredictor().forecast_asset("BTC-PERP", 300, CTX)
    assert clone_a.as_vector() == clone_b.as_vector()
