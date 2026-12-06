"""Adversarial simulation: honest specialists vs lazy, copier, and Sybil clone ring."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from miners.baseline import BaselinePredictor
from miners.ensemble import EnsemblePredictor
from miners.regime import RegimePredictor
from scoring.proper_scoring import compute_epoch_weights
from subnet.config import DEFAULT_ASSETS
from subnet.protocol import RiskQuery
from validator.oracle import build_replay_snapshot


@dataclass(frozen=True)
class SimulationSummary:
    epochs: int
    final_weights_by_role: dict[str, float]
    honest_total_weight: float
    adversary_total_weight: float
    top_honest_role: str


def run_adversarial_simulation(epochs: int = 25, out_path: str | None = None) -> SimulationSummary:
    assets = list(DEFAULT_ASSETS)
    ensemble = EnsemblePredictor()
    regime = RegimePredictor()
    baseline = BaselinePredictor()

    roles = {
        1: "honest_ensemble",
        2: "honest_regime",
        3: "honest_baseline",
        4: "adv_lazy_constant",
        5: "adv_delayed_copier",
        6: "adv_sybil_clone_1",
        7: "adv_sybil_clone_2",
        8: "adv_sybil_clone_3",
        9: "adv_sybil_clone_4",
    }
    hotkeys = {uid: f"sim-hotkey-{uid}-{name}" for uid, name in roles.items()}
    prev_ema: dict[int, float] = {}
    final_results = []

    for round_idx in range(1, epochs + 1):
        snap, targets = build_replay_snapshot(round_idx, assets=assets)
        query = RiskQuery(
            round_id=snap.round_id,
            timestamp_utc=snap.timestamp_utc,
            horizon_seconds=300,
            assets=assets,
            market_snapshot_hash=snap.snapshot_hash,
            market_context=snap.features_by_asset,
            validator_hotkey="sim-validator",
        )

        vec_ens = np.array([v for f in ensemble.predict(query) for v in f.as_vector()], dtype=float)
        vec_reg = np.array([v for f in regime.predict(query) for v in f.as_vector()], dtype=float)
        vec_base = np.array([v for f in baseline.predict(query) for v in f.as_vector()], dtype=float)
        vec_lazy = np.full_like(vec_ens, 0.5)
        vec_copier = np.clip(vec_ens + 0.002, 0.01, 0.99)
        vec_sybil = np.clip(vec_reg - 0.001, 0.01, 0.99)

        miner_vectors = {
            1: vec_ens,
            2: vec_reg,
            3: vec_base,
            4: vec_lazy,
            5: vec_copier,
            6: vec_sybil,
            7: vec_sybil,
            8: vec_sybil,
            9: vec_sybil,
        }
        latencies = {1: 180.0, 2: 210.0, 3: 120.0, 4: 80.0, 5: 2200.0, 6: 250.0, 7: 255.0, 8: 260.0, 9: 265.0}
        arrivals = {1: 1.0, 2: 2.0, 3: 3.0, 4: 4.0, 5: 10.0, 6: 11.0, 7: 12.0, 8: 13.0, 9: 14.0}
        target_vec = np.array([v for asset in assets for v in targets[asset]], dtype=float)

        final_results, prev_ema = compute_epoch_weights(
            miner_vectors=miner_vectors,
            miner_hotkeys=hotkeys,
            target_vector=target_vec,
            latencies_ms=latencies,
            arrival_order_ms=arrivals,
            prev_ema=prev_ema,
        )

    weights_by_role = {roles[r.uid]: r.weight for r in final_results}
    honest_total = sum(w for role, w in weights_by_role.items() if role.startswith("honest_"))
    adv_total = sum(w for role, w in weights_by_role.items() if role.startswith("adv_"))
    top_honest = max(
        ((role, w) for role, w in weights_by_role.items() if role.startswith("honest_")),
        key=lambda x: x[1],
    )[0]

    summary = SimulationSummary(
        epochs=epochs,
        final_weights_by_role=weights_by_role,
        honest_total_weight=round(honest_total, 6),
        adversary_total_weight=round(adv_total, 6),
        top_honest_role=top_honest,
    )

    if out_path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps(
                {
                    "epochs": summary.epochs,
                    "honest_total_weight": summary.honest_total_weight,
                    "adversary_total_weight": summary.adversary_total_weight,
                    "top_honest_role": summary.top_honest_role,
                    "final_weights_by_role": summary.final_weights_by_role,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    return summary


if __name__ == "__main__":
    res = run_adversarial_simulation(epochs=25)
    print(json.dumps({
        "epochs": res.epochs,
        "honest_total_weight": res.honest_total_weight,
        "adversary_total_weight": res.adversary_total_weight,
        "top_honest_role": res.top_honest_role,
        "final_weights_by_role": res.final_weights_by_role,
    }, indent=2))
