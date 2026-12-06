"""Bootstrap wallets, subnet registration, neuron registration, and axon serving on localnet."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import bittensor as bt
import bittensor_wallet as bw
import uvicorn

from miners.base import create_miner_app
from miners.ensemble import EnsemblePredictor
from subnet.chain import ChainBridge
from subnet.config import SubnetConfig
from validator.main import VeriSignalValidator


def _ensure_wallet(name: str, wallet_path: str, uri: str | None = None) -> bw.Wallet:
    w = bw.Wallet(name=name, hotkey="default", path=wallet_path)
    if uri is not None:
        w.create_coldkey_from_uri(uri, overwrite=True, use_password=False, suppress=True)
        w.create_hotkey_from_uri(uri, overwrite=True, use_password=False, suppress=True)
    else:
        if not w.coldkey_file.exists_on_device():
            w.create_new_coldkey(n_words=12, use_password=False, overwrite=False, suppress=True)
        if not w.hotkey_file.exists_on_device():
            w.create_new_hotkey(n_words=12, use_password=False, overwrite=False, suppress=True)
    return w


def main() -> None:
    network = os.getenv("VERISIGNAL_NETWORK", "ws://127.0.0.1:9944")
    wallet_path = os.getenv("VERISIGNAL_WALLET_PATH", "/tmp/verisignal-localnet-wallets")
    miner_port = int(os.getenv("VERISIGNAL_MINER_PORT", "8091"))
    # Subtensor rejects 127.0.0.1 on-chain; RFC5737 TEST-NET-3 IP is stored on-chain while
    # localnet_host_override routes validator traffic to 127.0.0.1 during local testing.
    announced_ip = os.getenv("VERISIGNAL_ANNOUNCED_IP", "203.0.113.10")

    Path(wallet_path).mkdir(parents=True, exist_ok=True)
    os.chmod(wallet_path, 0o700)

    bridge = ChainBridge(network=network)
    client = bridge.client
    print(f"Connected to {network} at block {bridge.block_number()}")

    alice = _ensure_wallet("alice_dev", wallet_path, uri="//Alice")
    val = _ensure_wallet("verisignal-local-val", wallet_path)
    miner1 = _ensure_wallet("verisignal-local-miner1", wallet_path)

    # Fund dev validator and miner from //Alice if low
    for w in (val, miner1):
        bal = client.read("balance", coldkey_ss58=w.coldkeypub.ss58_address)
        bal_tao = float(getattr(bal, "tao", bal))
        if bal_tao < 100.0:
            res = client.execute(
                bt.Transfer(dest_ss58=w.coldkeypub.ss58_address, amount_tao=500.0),
                alice,
                shielded=False,
            )
            assert res.success, f"Transfer to {w.name} failed: {res.message}"

    # Register a fresh subnet on localnet
    subnets_before = {int(s.netuid) for s in client.read("subnets")}
    reg_sub = client.execute(
        bt.RegisterSubnet(hotkey_ss58=alice.hotkeypub.ss58_address),
        alice,
        shielded=False,
    )
    assert reg_sub.success, f"RegisterSubnet failed: {reg_sub.message}"
    subnets_after = {int(s.netuid) for s in client.read("subnets")}
    new_netuids = sorted(subnets_after - subnets_before)
    netuid = new_netuids[-1] if new_netuids else max(subnets_after)
    print(f"Registered VeriSignal localnet subnet netuid={netuid}")

    start_res = client.execute(bt.StartCall(netuid=netuid), alice, shielded=False)
    assert start_res.success, f"StartCall failed: {start_res.message}"

    # Register validator and miner1 neurons
    for w in (val, miner1):
        reg = bridge.register_burned_direct(w, netuid)
        assert reg.success, f"BurnedRegister failed for {w.name}: {reg.message}"

    # Stake validator
    stk_plan = client.plan(
        bt.AddStake(
            hotkey_ss58=val.hotkeypub.ss58_address,
            netuid=netuid,
            amount_tao=10.0,
            slippage_protection=False,
        ),
        val,
        shielded=False,
    )
    stk = client.submit_call(stk_plan.call, val)
    assert stk.success, f"AddStake failed: {stk.message}"

    # Start miner1 FastAPI axon server in background thread and announce on-chain via ServeAxon
    miner_app = create_miner_app(EnsemblePredictor(), miner1, require_validator_signature=True)
    uv_config = uvicorn.Config(miner_app, host="127.0.0.1", port=miner_port, log_level="warning")
    server = uvicorn.Server(uv_config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(30):
        if server.started:
            break
        time.sleep(0.1)

    srv = bridge.serve_axon(miner1, netuid=netuid, ip=announced_ip, port=miner_port)
    assert srv.success, f"ServeAxon failed: {srv.message}"

    neurons = bridge.fetch_neurons(netuid)
    serving_miners = [n for n in neurons if n.hotkey == miner1.hotkeypub.ss58_address and n.is_serving]
    assert len(serving_miners) == 1, f"Miner neuron not visible as serving on netuid {netuid}"

    # Run a real signed validator -> miner -> scoring round against the localnet metagraph
    cfg = SubnetConfig(
        network=network,
        netuid=netuid,
        wallet_name="verisignal-local-val",
        wallet_path=wallet_path,
        localnet_host_override="127.0.0.1",
    )
    validator = VeriSignalValidator(cfg, val, chain=bridge)
    consensus = validator.run_replay_round(round_idx=1, endpoints=serving_miners, submit_on_chain=False)

    server.should_exit = True
    thread.join(timeout=2.0)

    state_dir = Path(".localnet-state")
    state_dir.mkdir(exist_ok=True)
    summary = {
        "network": network,
        "netuid": netuid,
        "block": bridge.block_number(),
        "validator_hotkey": val.hotkeypub.ss58_address,
        "miner_uid": serving_miners[0].uid,
        "miner_hotkey": serving_miners[0].hotkey,
        "miner_onchain_axon": f"{serving_miners[0].ip}:{serving_miners[0].port}",
        "round_id": consensus.round_id,
        "signals_count": len(consensus.signals),
        "top_miner_weight": consensus.miner_scores[0]["weight"] if consensus.miner_scores else 0.0,
    }
    (state_dir / "bootstrap.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
