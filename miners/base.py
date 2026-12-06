"""FastAPI axon server and predictor interface for VeriSignal miners."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone

import bittensor_wallet as bw
from fastapi import FastAPI, HTTPException

from subnet.protocol import (
    AssetRiskForecast,
    RiskPrediction,
    RiskQuery,
    sha256_hex,
    sign_model_payload,
    verify_model_payload,
)


class BaseRiskPredictor(ABC):
    model_family: str = "base"

    @abstractmethod
    def forecast_asset(self, asset: str, horizon_seconds: int, ctx: dict[str, float]) -> AssetRiskForecast:
        """Return calibrated risk forecast for a single asset."""

    def predict(self, query: RiskQuery) -> list[AssetRiskForecast]:
        return [
            self.forecast_asset(asset, query.horizon_seconds, query.market_context.get(asset, {}))
            for asset in query.assets
        ]


def create_miner_app(
    predictor: BaseRiskPredictor,
    wallet: bw.Wallet,
    require_validator_signature: bool = True,
) -> FastAPI:
    """Create a FastAPI miner axon server signed by wallet.hotkey."""
    app = FastAPI(title=f"VeriSignal Miner ({predictor.model_family})", version="0.1.0")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {
            "status": "ok",
            "model_family": predictor.model_family,
            "hotkey": wallet.hotkeypub.ss58_address,
        }

    @app.post("/predict", response_model=RiskPrediction)
    def predict(query: RiskQuery) -> RiskPrediction:
        if require_validator_signature:
            if not verify_model_payload(query.validator_hotkey, query.unsigned_dict(), query.signature_hex):
                raise HTTPException(status_code=401, detail="Invalid validator signature")

        forecasts = predictor.predict(query)
        ev_hash = sha256_hex(
            {
                "round_id": query.round_id,
                "snapshot_hash": query.market_snapshot_hash,
                "model_family": predictor.model_family,
                "forecasts": [f.model_dump() for f in forecasts],
            }
        )
        pred = RiskPrediction(
            round_id=query.round_id,
            miner_hotkey=wallet.hotkeypub.ss58_address,
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
            forecasts=forecasts,
            model_family=predictor.model_family,
            evidence_hash=ev_hash,
        )
        pred.signature_hex = sign_model_payload(wallet.hotkey, pred.unsigned_dict())
        return pred

    return app
