"""Canonical request/response schemas and Sr25519 hotkey signing helpers."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from bittensor_wallet import Keypair
from pydantic import BaseModel, Field, field_validator


RISK_DIMENSIONS: tuple[str, ...] = (
    "volatility_spike_prob",
    "depeg_or_drawdown_prob",
    "liquidity_stress_score",
    "funding_dislocation_prob",
)


def _clamp_prob(v: float) -> float:
    if not (0.0 <= v <= 1.0):
        raise ValueError(f"probability/score must be in [0.0, 1.0], got {v}")
    return float(v)


class AssetRiskForecast(BaseModel):
    """Calibrated probabilistic risk forecast for a single tracked asset."""

    asset: str = Field(..., min_length=2, max_length=32)
    horizon_seconds: int = Field(default=300, ge=30, le=86400)
    volatility_spike_prob: float = Field(..., ge=0.0, le=1.0)
    depeg_or_drawdown_prob: float = Field(..., ge=0.0, le=1.0)
    liquidity_stress_score: float = Field(..., ge=0.0, le=1.0)
    funding_dislocation_prob: float = Field(..., ge=0.0, le=1.0)
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)

    @field_validator(
        "volatility_spike_prob",
        "depeg_or_drawdown_prob",
        "liquidity_stress_score",
        "funding_dislocation_prob",
        "confidence",
    )
    @classmethod
    def check_bounds(cls, v: float) -> float:
        return _clamp_prob(v)

    def as_vector(self) -> list[float]:
        return [
            self.volatility_spike_prob,
            self.depeg_or_drawdown_prob,
            self.liquidity_stress_score,
            self.funding_dislocation_prob,
        ]


class RiskQuery(BaseModel):
    """Validator-issued query sent to miner axons."""

    round_id: str = Field(..., min_length=4, max_length=64)
    timestamp_utc: str
    horizon_seconds: int = Field(default=300, ge=30, le=86400)
    assets: list[str] = Field(..., min_length=1)
    market_snapshot_hash: str = Field(..., min_length=16, max_length=128)
    market_context: dict[str, dict[str, float]] = Field(default_factory=dict)
    validator_hotkey: str = Field(..., min_length=10)
    signature_hex: str = ""

    def unsigned_dict(self) -> dict[str, Any]:
        data = self.model_dump()
        data.pop("signature_hex", None)
        return data


class RiskPrediction(BaseModel):
    """Miner response containing signed per-asset risk forecasts."""

    round_id: str = Field(..., min_length=4, max_length=64)
    miner_hotkey: str = Field(..., min_length=10)
    timestamp_utc: str
    forecasts: list[AssetRiskForecast] = Field(..., min_length=1)
    model_family: str = Field(default="unknown", max_length=64)
    evidence_hash: str = Field(default="")
    signature_hex: str = ""

    def unsigned_dict(self) -> dict[str, Any]:
        data = self.model_dump()
        data.pop("signature_hex", None)
        return data

    def forecast_map(self) -> dict[str, AssetRiskForecast]:
        return {f.asset: f for f in self.forecasts}

    def flattened_vector(self, assets: list[str]) -> list[float]:
        fmap = self.forecast_map()
        vec: list[float] = []
        for asset in assets:
            item = fmap.get(asset)
            if item is None:
                vec.extend([0.5, 0.5, 0.5, 0.5])
            else:
                vec.extend(item.as_vector())
        return vec


class ConsensusAssetSignal(BaseModel):
    """Stake-and-skill weighted consensus risk forecast for a single asset."""

    asset: str
    horizon_seconds: int
    volatility_spike_prob: float
    depeg_or_drawdown_prob: float
    liquidity_stress_score: float
    funding_dislocation_prob: float
    composite_risk_index: float
    p10_composite: float
    p90_composite: float
    contributing_miners: int


class ConsensusSnapshot(BaseModel):
    """Published subnet consensus output consumed by the REST/MCP gateway and dashboard."""

    round_id: str
    timestamp_utc: str
    netuid: int
    network: str
    market_snapshot_hash: str
    data_source: str
    signals: list[ConsensusAssetSignal]
    miner_scores: list[dict[str, Any]] = Field(default_factory=list)


def canonical_bytes(payload: dict[str, Any]) -> bytes:
    """Deterministic UTF-8 canonical JSON representation for signing."""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return encoded.encode("utf-8")


def sha256_hex(payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


def sign_model_payload(keypair: Keypair, payload: dict[str, Any]) -> str:
    """Sign canonical JSON bytes using a bittensor_wallet Keypair."""
    sig = keypair.sign(canonical_bytes(payload))
    if isinstance(sig, (bytes, bytearray)):
        return bytes(sig).hex()
    return str(sig).removeprefix("0x")


def verify_model_payload(ss58_address: str, payload: dict[str, Any], signature_hex: str) -> bool:
    """Verify an Sr25519/Ed25519 signature against an SS58 hotkey."""
    if not signature_hex:
        return False
    try:
        clean_hex = signature_hex.removeprefix("0x")
        sig_bytes = bytes.fromhex(clean_hex)
        verifier = Keypair(ss58_address=ss58_address)
        return bool(verifier.verify(canonical_bytes(payload), sig_bytes))
    except Exception:
        return False
