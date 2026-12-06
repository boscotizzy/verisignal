"""Reference Miner 3: Multi-factor on-chain, orderflow, and peg-stress calibrated ensemble."""

from __future__ import annotations

import math

import numpy as np

from miners.base import BaseRiskPredictor
from subnet.protocol import AssetRiskForecast


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, x))))


class EnsemblePredictor(BaseRiskPredictor):
    model_family = "multifactor-ensemble-v1"

    def forecast_asset(self, asset: str, horizon_seconds: int, ctx: dict[str, float]) -> AssetRiskForecast:
        vol = float(ctx.get("realized_vol_1h", 0.015))
        fund = abs(float(ctx.get("funding_bps", 1.5)))
        depth = float(ctx.get("dex_depth_drop", 0.15))
        peg = float(ctx.get("peg_dev_bps", 2.0))
        imb = abs(float(ctx.get("orderflow_imbalance", 0.0)))
        tvl = max(0.0, float(ctx.get("tvl_outflow_pct", 0.01)))

        # Calibrated multi-factor logistic & liquidity composite
        p_vol = _sigmoid(37.5 * vol + 0.78 * imb - 1.08)
        p_depeg = _sigmoid(0.078 * peg + 7.8 * tvl - 1.78)
        p_liq = float(np.clip(0.54 * depth + 0.30 * (tvl * 4.0) + 0.15 * imb, 0.02, 0.98))
        p_fund = _sigmoid(0.275 * fund - 1.38)

        return AssetRiskForecast(
            asset=asset,
            horizon_seconds=horizon_seconds,
            volatility_spike_prob=round(p_vol, 6),
            depeg_or_drawdown_prob=round(p_depeg, 6),
            liquidity_stress_score=round(p_liq, 6),
            funding_dislocation_prob=round(p_fund, 6),
            confidence=0.91,
        )
