"""Reference Miner 2: Statistical volatility regime and funding dislocation model."""

from __future__ import annotations

import math

import numpy as np

from miners.base import BaseRiskPredictor
from subnet.protocol import AssetRiskForecast


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, x))))


class RegimePredictor(BaseRiskPredictor):
    model_family = "volatility-regime-v1"

    def forecast_asset(self, asset: str, horizon_seconds: int, ctx: dict[str, float]) -> AssetRiskForecast:
        vol = float(ctx.get("realized_vol_1h", 0.015))
        fund = abs(float(ctx.get("funding_bps", 1.5)))
        depth = float(ctx.get("dex_depth_drop", 0.15))
        peg = float(ctx.get("peg_dev_bps", 2.0))
        tvl = max(0.0, float(ctx.get("tvl_outflow_pct", 0.01)))

        p_vol = _sigmoid(30.0 * vol - 0.95)
        p_depeg = _sigmoid(0.06 * peg + 5.0 * tvl - 1.6)
        p_liq = float(np.clip(0.50 * depth + 0.25 * tvl * 3.5 + 0.08, 0.03, 0.96))
        p_fund = _sigmoid(0.24 * fund - 1.25)

        return AssetRiskForecast(
            asset=asset,
            horizon_seconds=horizon_seconds,
            volatility_spike_prob=round(p_vol, 6),
            depeg_or_drawdown_prob=round(p_depeg, 6),
            liquidity_stress_score=round(p_liq, 6),
            funding_dislocation_prob=round(p_fund, 6),
            confidence=0.78,
        )
