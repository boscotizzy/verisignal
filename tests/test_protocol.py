"""Tests for canonical payload signing and tamper detection."""

from __future__ import annotations

import bittensor_wallet as bw

from subnet.protocol import RiskQuery, sign_model_payload, verify_model_payload


def test_sr25519_query_sign_and_tamper_detection(tmp_path) -> None:
    wallet = bw.Wallet(name="proto-test", hotkey="hk", path=str(tmp_path))
    wallet.create_new_coldkey(use_password=False, overwrite=True, suppress=True)
    wallet.create_new_hotkey(use_password=False, overwrite=True, suppress=True)

    query = RiskQuery(
        round_id="round-0001",
        timestamp_utc="2026-11-28T20:00:00+00:00",
        horizon_seconds=300,
        assets=["BTC-PERP", "USDC-USD"],
        market_snapshot_hash="a" * 64,
        market_context={"BTC-PERP": {"realized_vol_1h": 0.02}},
        validator_hotkey=wallet.hotkeypub.ss58_address,
    )
    query.signature_hex = sign_model_payload(wallet.hotkey, query.unsigned_dict())

    assert verify_model_payload(wallet.hotkeypub.ss58_address, query.unsigned_dict(), query.signature_hex)

    tampered = query.unsigned_dict()
    tampered["round_id"] = "round-9999"
    assert not verify_model_payload(wallet.hotkeypub.ss58_address, tampered, query.signature_hex)
