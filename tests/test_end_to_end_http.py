"""End-to-end test: Validator -> signed Miner Axon -> Proper Scoring -> REST & MCP Gateway."""

from __future__ import annotations

import bittensor_wallet as bw
from fastapi.testclient import TestClient

from gateway.app import create_gateway_app
from miners.base import create_miner_app
from miners.baseline import BaselinePredictor
from miners.ensemble import EnsemblePredictor
from subnet.config import SubnetConfig
from subnet.protocol import RiskPrediction, RiskQuery, sign_model_payload, verify_model_payload
from validator.main import build_consensus_snapshot
from validator.oracle import build_replay_snapshot
from scoring.proper_scoring import compute_epoch_weights
import numpy as np


def test_validator_miner_gateway_mcp_pipeline(tmp_path) -> None:
    val_wallet = bw.Wallet(name="e2e-val", hotkey="hk", path=str(tmp_path))
    val_wallet.create_new_coldkey(use_password=False, overwrite=True, suppress=True)
    val_wallet.create_new_hotkey(use_password=False, overwrite=True, suppress=True)

    m1_wallet = bw.Wallet(name="e2e-m1", hotkey="hk", path=str(tmp_path))
    m1_wallet.create_new_coldkey(use_password=False, overwrite=True, suppress=True)
    m1_wallet.create_new_hotkey(use_password=False, overwrite=True, suppress=True)

    m2_wallet = bw.Wallet(name="e2e-m2", hotkey="hk", path=str(tmp_path))
    m2_wallet.create_new_coldkey(use_password=False, overwrite=True, suppress=True)
    m2_wallet.create_new_hotkey(use_password=False, overwrite=True, suppress=True)

    cfg = SubnetConfig(state_file=str(tmp_path / "consensus.json"))
    assets = list(cfg.assets)
    snap, targets = build_replay_snapshot(round_idx=5, assets=assets)

    query = RiskQuery(
        round_id=snap.round_id,
        timestamp_utc=snap.timestamp_utc,
        horizon_seconds=cfg.horizon_seconds,
        assets=assets,
        market_snapshot_hash=snap.snapshot_hash,
        market_context=snap.features_by_asset,
        validator_hotkey=val_wallet.hotkeypub.ss58_address,
    )
    query.signature_hex = sign_model_payload(val_wallet.hotkey, query.unsigned_dict())

    c1 = TestClient(create_miner_app(EnsemblePredictor(), m1_wallet))
    c2 = TestClient(create_miner_app(BaselinePredictor(), m2_wallet))

    r1 = c1.post("/predict", json=query.model_dump())
    r2 = c2.post("/predict", json=query.model_dump())
    assert r1.status_code == 200
    assert r2.status_code == 200

    p1 = RiskPrediction.model_validate(r1.json())
    p2 = RiskPrediction.model_validate(r2.json())
    assert verify_model_payload(m1_wallet.hotkeypub.ss58_address, p1.unsigned_dict(), p1.signature_hex)
    assert verify_model_payload(m2_wallet.hotkeypub.ss58_address, p2.unsigned_dict(), p2.signature_hex)

    # Reject unsigned/tampered query
    bad_query = query.model_dump()
    bad_query["signature_hex"] = "00" * 64
    assert c1.post("/predict", json=bad_query).status_code == 401

    target_vec = np.array([v for asset in assets for v in targets[asset]], dtype=float)
    results, _ = compute_epoch_weights(
        miner_vectors={
            1: np.array(p1.flattened_vector(assets), dtype=float),
            2: np.array(p2.flattened_vector(assets), dtype=float),
        },
        miner_hotkeys={1: p1.miner_hotkey, 2: p2.miner_hotkey},
        target_vector=target_vec,
    )
    weights_by_uid = {r.uid: r.weight for r in results}
    assert weights_by_uid[1] > weights_by_uid[2]

    consensus = build_consensus_snapshot(
        round_id=snap.round_id,
        netuid=cfg.netuid,
        network=cfg.network,
        snapshot_hash=snap.snapshot_hash,
        data_source=snap.source,
        assets=assets,
        horizon_seconds=cfg.horizon_seconds,
        predictions={1: p1, 2: p2},
        weights_by_uid=weights_by_uid,
        miner_rows=[
            {"uid": r.uid, "hotkey": r.hotkey, "model_family": "test", "brier_loss": r.brier_loss, "proper_skill": r.proper_skill, "uniqueness": r.uniqueness, "weight": r.weight}
            for r in results
        ],
    )
    (tmp_path / "consensus.json").write_text(consensus.model_dump_json(indent=2), encoding="utf-8")

    gw = TestClient(create_gateway_app(state_file=str(tmp_path / "consensus.json")))
    assert gw.get("/v1/health").json()["state_available"] is True
    assert len(gw.get("/v1/consensus").json()["signals"]) == len(assets)
    assert gw.get("/v1/consensus/BTC-PERP").json()["signal"]["asset"] == "BTC-PERP"

    mcp_res = gw.post("/mcp", json={"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "get_risk_consensus", "arguments": {"asset": "USDC-USD"}}})
    assert mcp_res.status_code == 200
    assert "USDC-USD" in mcp_res.json()["result"]["content"][0]["text"]
