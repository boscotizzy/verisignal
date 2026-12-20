"""VeriSignal Validator: queries serving miners, scores predictions, and updates chain weights."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import bittensor_wallet as bw
import httpx
import numpy as np

from scoring.proper_scoring import compute_epoch_weights
from subnet.chain import ChainBridge, NeuronEndpoint
from subnet.config import SubnetConfig
from subnet.protocol import (
    ConsensusAssetSignal,
    ConsensusSnapshot,
    RiskPrediction,
    RiskQuery,
    sign_model_payload,
    verify_model_payload,
)
from validator.oracle import (
    build_replay_snapshot,
    fetch_live_snapshot,
    fetch_settlement_prices,
    settle_targets,
)


def build_consensus_snapshot(
    round_id: str,
    netuid: int,
    network: str,
    snapshot_hash: str,
    data_source: str,
    assets: list[str],
    horizon_seconds: int,
    predictions: dict[int, RiskPrediction],
    weights_by_uid: dict[int, float],
    miner_rows: list[dict[str, Any]],
) -> ConsensusSnapshot:
    """Aggregate miner forecasts into weighted consensus probabilities + p10/p90 bands."""
    signals: list[ConsensusAssetSignal] = []
    for asset in assets:
        weighted_vecs: list[tuple[float, list[float]]] = []
        for uid, pred in predictions.items():
            f = pred.forecast_map().get(asset)
            if f is None:
                continue
            w = max(0.0, float(weights_by_uid.get(uid, 0.0)))
            weighted_vecs.append((w, f.as_vector()))

        if not weighted_vecs:
            signals.append(
                ConsensusAssetSignal(
                    asset=asset,
                    horizon_seconds=horizon_seconds,
                    volatility_spike_prob=0.5,
                    depeg_or_drawdown_prob=0.5,
                    liquidity_stress_score=0.5,
                    funding_dislocation_prob=0.5,
                    composite_risk_index=0.5,
                    p10_composite=0.5,
                    p90_composite=0.5,
                    contributing_miners=0,
                )
            )
            continue

        total_w = sum(w for w, _ in weighted_vecs)
        if total_w <= 1e-12:
            norm_vecs = [(1.0 / len(weighted_vecs), vec) for _, vec in weighted_vecs]
        else:
            norm_vecs = [(w / total_w, vec) for w, vec in weighted_vecs]

        agg = np.zeros(4, dtype=float)
        composites: list[float] = []
        for w, vec in norm_vecs:
            arr = np.array(vec, dtype=float)
            agg += w * arr
            composites.append(float(np.mean(arr)))

        comp_arr = np.array(composites, dtype=float)
        signals.append(
            ConsensusAssetSignal(
                asset=asset,
                horizon_seconds=horizon_seconds,
                volatility_spike_prob=round(float(agg[0]), 6),
                depeg_or_drawdown_prob=round(float(agg[1]), 6),
                liquidity_stress_score=round(float(agg[2]), 6),
                funding_dislocation_prob=round(float(agg[3]), 6),
                composite_risk_index=round(float(np.mean(agg)), 6),
                p10_composite=round(float(np.percentile(comp_arr, 10)), 6),
                p90_composite=round(float(np.percentile(comp_arr, 90)), 6),
                contributing_miners=len(weighted_vecs),
            )
        )

    return ConsensusSnapshot(
        round_id=round_id,
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
        netuid=netuid,
        network=network,
        market_snapshot_hash=snapshot_hash,
        data_source=data_source,
        signals=signals,
        miner_scores=miner_rows,
    )


class VeriSignalValidator:
    """Orchestrates query dispatch, verification, scoring, state persistence, and weights."""

    def __init__(self, config: SubnetConfig, wallet: bw.Wallet, chain: ChainBridge | None = None) -> None:
        self.config = config
        self.wallet = wallet
        self.chain = chain
        self.prev_ema: dict[int, float] = {}

    def query_endpoints(
        self,
        endpoints: list[NeuronEndpoint],
        query: RiskQuery,
    ) -> tuple[dict[int, RiskPrediction], dict[int, float], dict[int, float]]:
        predictions: dict[int, RiskPrediction] = {}
        latencies_ms: dict[int, float] = {}
        arrival_order_ms: dict[int, float] = {}

        with httpx.Client(timeout=self.config.query_timeout_seconds, trust_env=False) as client:
            for ep in endpoints:
                if not ep.is_serving:
                    continue
                url = f"{ep.base_url(self.config.localnet_host_override)}/predict"
                t0 = time.perf_counter()
                try:
                    resp = client.post(url, json=query.model_dump())
                    resp.raise_for_status()
                    elapsed = (time.perf_counter() - t0) * 1000.0
                    pred = RiskPrediction.model_validate(resp.json())
                    if pred.round_id != query.round_id:
                        continue
                    if pred.miner_hotkey != ep.hotkey:
                        continue
                    if not verify_model_payload(ep.hotkey, pred.unsigned_dict(), pred.signature_hex):
                        continue
                    predictions[ep.uid] = pred
                    latencies_ms[ep.uid] = elapsed
                    arrival_order_ms[ep.uid] = time.perf_counter() * 1000.0
                except Exception:
                    continue

        return predictions, latencies_ms, arrival_order_ms


    def _score_and_publish(
        self,
        snap,
        targets: dict[str, list[float]],
        endpoints: list[NeuronEndpoint],
        predictions: dict[int, RiskPrediction],
        latencies_ms: dict[int, float],
        arrival_ms: dict[int, float],
        submit_on_chain: bool,
    ) -> ConsensusSnapshot:
        assets = list(self.config.assets)
        miner_vectors = {
            uid: np.array(pred.flattened_vector(assets), dtype=float)
            for uid, pred in predictions.items()
        }
        miner_hotkeys = {ep.uid: ep.hotkey for ep in endpoints}
        target_vec = np.array([v for asset in assets for v in targets[asset]], dtype=float)
        epoch_results, self.prev_ema = compute_epoch_weights(
            miner_vectors=miner_vectors,
            miner_hotkeys=miner_hotkeys,
            target_vector=target_vec,
            latencies_ms=latencies_ms,
            arrival_order_ms=arrival_ms,
            prev_ema=self.prev_ema,
            ema_alpha=self.config.ema_alpha,
            similarity_threshold=self.config.similarity_threshold,
            penalty_strength=self.config.similarity_penalty_strength,
        )
        weights_by_uid = {r.uid: r.weight for r in epoch_results}
        miner_rows = [
            {
                "uid": r.uid,
                "hotkey": r.hotkey,
                "model_family": predictions[r.uid].model_family if r.uid in predictions else "offline",
                "brier_loss": r.brier_loss,
                "log_loss": r.log_loss,
                "proper_skill": r.proper_skill,
                "timeliness": r.timeliness,
                "uniqueness": r.uniqueness,
                "ema_score": r.ema_score,
                "weight": r.weight,
                "clone_cluster": r.flagged_clone_cluster,
            }
            for r in epoch_results
        ]
        consensus = build_consensus_snapshot(
            round_id=snap.round_id,
            netuid=self.config.netuid,
            network=self.config.network,
            snapshot_hash=snap.snapshot_hash,
            data_source=snap.source,
            assets=assets,
            horizon_seconds=self.config.horizon_seconds,
            predictions=predictions,
            weights_by_uid=weights_by_uid,
            miner_rows=miner_rows,
        )
        state_path = Path(self.config.state_file)
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(consensus.model_dump(), indent=2), encoding="utf-8")
        if submit_on_chain and self.chain is not None and epoch_results:
            result = self.chain.submit_weights(
                wallet=self.wallet,
                netuid=self.config.netuid,
                uids=[r.uid for r in epoch_results],
                weights=[r.weight for r in epoch_results],
                force_commit_reveal=False,
            )
            print(f"submit_weights netuid={self.config.netuid} success={getattr(result, 'success', result)}")
        return consensus

    def run_live_round(
        self,
        endpoints: list[NeuronEndpoint],
        submit_on_chain: bool = False,
        horizon_seconds: int | None = None,
        sleep_fn=time.sleep,
    ) -> ConsensusSnapshot:
        """Delayed horizon live round.

        Query miners at T on a live snapshot, wait the horizon, settle ground
        truth from realized prices at T plus horizon, score with strictly
        proper rules, publish consensus, optionally submit weights on chain.
        Falls back to a labelled replay round when every live feed fails.
        """
        assets = list(self.config.assets)
        horizon = int(horizon_seconds or self.config.horizon_seconds)
        live = fetch_live_snapshot(assets)
        if live is None:
            print("live feeds unreachable, running labelled replay round")
            return self.run_replay_round(round_idx=int(time.time()) % 100000, endpoints=endpoints, submit_on_chain=False)
        snap = live.snapshot
        query = RiskQuery(
            round_id=snap.round_id,
            timestamp_utc=snap.timestamp_utc,
            horizon_seconds=horizon,
            assets=assets,
            market_snapshot_hash=snap.snapshot_hash,
            market_context=snap.features_by_asset,
            validator_hotkey=self.wallet.hotkeypub.ss58_address,
        )
        query.signature_hex = sign_model_payload(self.wallet.hotkey, query.unsigned_dict())
        predictions, latencies_ms, arrival_ms = self.query_endpoints(endpoints, query)
        print(f"live round {snap.round_id} sources={live.sources} predictions={sorted(predictions)}")
        settle_at = int(time.time()) + horizon
        if horizon > 0:
            sleep_fn(horizon)
        end_prices = fetch_settlement_prices(assets, settle_timestamp=settle_at)
        missing = [a for a in assets if a not in end_prices or a not in live.prices]
        if missing:
            print(f"settlement prices missing for {missing}, those rows settle uninformative")
        targets = settle_targets(assets, live.prices, end_prices, snap.features_by_asset)
        return self._score_and_publish(
            snap, targets, endpoints, predictions, latencies_ms, arrival_ms, submit_on_chain
        )

    def run_replay_round(
        self,
        round_idx: int,
        endpoints: list[NeuronEndpoint],
        submit_on_chain: bool = False,
    ) -> ConsensusSnapshot:
        assets = list(self.config.assets)
        snap, targets = build_replay_snapshot(round_idx, assets=assets)
        query = RiskQuery(
            round_id=snap.round_id,
            timestamp_utc=snap.timestamp_utc,
            horizon_seconds=self.config.horizon_seconds,
            assets=assets,
            market_snapshot_hash=snap.snapshot_hash,
            market_context=snap.features_by_asset,
            validator_hotkey=self.wallet.hotkeypub.ss58_address,
        )
        query.signature_hex = sign_model_payload(self.wallet.hotkey, query.unsigned_dict())

        predictions, latencies_ms, arrival_ms = self.query_endpoints(endpoints, query)
        miner_vectors = {
            uid: np.array(pred.flattened_vector(assets), dtype=float)
            for uid, pred in predictions.items()
        }
        miner_hotkeys = {ep.uid: ep.hotkey for ep in endpoints}
        target_vec = np.array([v for asset in assets for v in targets[asset]], dtype=float)

        epoch_results, self.prev_ema = compute_epoch_weights(
            miner_vectors=miner_vectors,
            miner_hotkeys=miner_hotkeys,
            target_vector=target_vec,
            latencies_ms=latencies_ms,
            arrival_order_ms=arrival_ms,
            prev_ema=self.prev_ema,
            ema_alpha=self.config.ema_alpha,
            similarity_threshold=self.config.similarity_threshold,
            penalty_strength=self.config.similarity_penalty_strength,
        )

        weights_by_uid = {r.uid: r.weight for r in epoch_results}
        miner_rows = [
            {
                "uid": r.uid,
                "hotkey": r.hotkey,
                "model_family": predictions[r.uid].model_family if r.uid in predictions else "offline",
                "brier_loss": r.brier_loss,
                "log_loss": r.log_loss,
                "proper_skill": r.proper_skill,
                "timeliness": r.timeliness,
                "uniqueness": r.uniqueness,
                "ema_score": r.ema_score,
                "weight": r.weight,
                "clone_cluster": r.flagged_clone_cluster,
            }
            for r in epoch_results
        ]

        consensus = build_consensus_snapshot(
            round_id=snap.round_id,
            netuid=self.config.netuid,
            network=self.config.network,
            snapshot_hash=snap.snapshot_hash,
            data_source=snap.source,
            assets=assets,
            horizon_seconds=self.config.horizon_seconds,
            predictions=predictions,
            weights_by_uid=weights_by_uid,
            miner_rows=miner_rows,
        )

        state_path = Path(self.config.state_file)
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(consensus.model_dump(), indent=2), encoding="utf-8")

        if submit_on_chain and self.chain is not None and epoch_results:
            uids = [r.uid for r in epoch_results]
            weights = [r.weight for r in epoch_results]
            self.chain.submit_weights(
                wallet=self.wallet,
                netuid=self.config.netuid,
                uids=uids,
                weights=weights,
                force_commit_reveal=False,
            )

        return consensus
