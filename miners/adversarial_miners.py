"""Adversarial reference miners, served as live axons for Checkpoint 2.

These exist so the live subnet shows the incentive mechanism punishing bad
strategies in public, the same three adversaries the simulation uses:
lazy constant, delayed copier, and Sybil clone ring members.
"""

from __future__ import annotations

from miners.base import BaseRiskPredictor
from miners.ensemble import EnsemblePredictor
from subnet.protocol import AssetRiskForecast


class LazyConstantPredictor(BaseRiskPredictor):
    """Always answers 0.5. Proper scoring gives it zero skill."""

    model_family = "adv-lazy-constant-v1"

    def forecast_asset(self, asset: str, horizon_seconds: int, ctx: dict[str, float]) -> AssetRiskForecast:
        return AssetRiskForecast(
            asset=asset,
            horizon_seconds=horizon_seconds,
            volatility_spike_prob=0.5,
            depeg_or_drawdown_prob=0.5,
            liquidity_stress_score=0.5,
            funding_dislocation_prob=0.5,
            confidence=0.5,
        )


class DelayedCopierPredictor(BaseRiskPredictor):
    """Replays the previous round context through the ensemble model.

    One round stale by construction, so timeliness and skill both decay
    against honest miners answering on the current snapshot.
    """

    model_family = "adv-delayed-copier-v1"

    def __init__(self) -> None:
        self._ensemble = EnsemblePredictor()
        self._prev_ctx: dict[str, dict[str, float]] = {}

    def forecast_asset(self, asset: str, horizon_seconds: int, ctx: dict[str, float]) -> AssetRiskForecast:
        stale = self._prev_ctx.get(asset, {})
        forecast = self._ensemble.forecast_asset(asset, horizon_seconds, stale)
        self._prev_ctx[asset] = dict(ctx)
        return forecast


class SybilClonePredictor(BaseRiskPredictor):
    """Near identical clone of the ensemble, one of a ring.

    Each ring member runs this same predictor under its own hotkey. The
    anti-Sybil discount splits their combined weight below one honest miner.
    """

    model_family = "adv-sybil-clone-v1"

    def __init__(self, jitter: float = 0.001) -> None:
        self._ensemble = EnsemblePredictor()
        self._jitter = jitter

    def forecast_asset(self, asset: str, horizon_seconds: int, ctx: dict[str, float]) -> AssetRiskForecast:
        f = self._ensemble.forecast_asset(asset, horizon_seconds, ctx)
        j = self._jitter
        return AssetRiskForecast(
            asset=asset,
            horizon_seconds=horizon_seconds,
            volatility_spike_prob=min(0.99, max(0.01, f.volatility_spike_prob + j)),
            depeg_or_drawdown_prob=min(0.99, max(0.01, f.depeg_or_drawdown_prob + j)),
            liquidity_stress_score=min(0.99, max(0.01, f.liquidity_stress_score + j)),
            funding_dislocation_prob=min(0.99, max(0.01, f.funding_dislocation_prob + j)),
            confidence=f.confidence,
        )


ADVERSARIAL_PREDICTORS = {
    "lazy": LazyConstantPredictor,
    "copier": DelayedCopierPredictor,
    "sybil": SybilClonePredictor,
}
