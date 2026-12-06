"""Reference Miner 1: Simple EWMA linear baseline predictor."""

from __future__ import annotations

import numpy as np

from miners.base import BaseRiskPredictor
from subnet.protocol import AssetRiskForecast


class BaselinePredictor(BaseRiskPredictor):
    model_family = "ewma-baseline-v1"

    def forecast_asset(self, asset: str, horizon_seconds: int, ctx: dict[str, float]) -> AssetRiskForecast:
        vol = float(ctx.get("realized_vol_1h", 0.015))
        depth = float(ctx.get("dex_depth_drop", 0.15))
        peg = float(ctx.get("peg_dev_bps", 2.0))
        fund = abs(float(ctx.get("funding_bps", 1.5)))

        return AssetRiskForecast(
            asset=asset,
            horizon_seconds=horizon_seconds,
            volatility_spike_prob=float(np.clip(0.25 + 8.0 * vol, 0.05, 0.90)),
            depeg_or_drawdown_prob=float(np.clip(0.15 + 0.005 * peg, 0.05, 0.85)),
            liquidity_stress_score=float(np.clip(0.20 + 0.50 * depth, 0.05, 0.90)),
            funding_dislocation_prob=float(np.clip(0.20 + 0.025 * fund, 0.05, 0.90)),
            confidence=0.60,
        )
