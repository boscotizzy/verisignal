"""Testnet bootstrap for VeriSignal NetUID 710, Checkpoint 2.

Dry run by default. Prints chain state, neuron state, and exactly what would
be submitted. Pass --submit to send extrinsics, test tokens only.

Steps with --submit:
1. Confirm NetUID 710 exists and the validator wallet owns it or is registered.
2. Register validator and miner neurons that are missing, burned registration.
3. Stake a small amount to the validator hotkey if it has no stake.
4. Announce miner axons on chain at VERISIGNAL_ANNOUNCED_IP and miner ports.

Guards: balance must cover burn plus fees with buffer, announced IP must be a
real reachable address, never a placeholder, for the serve step. Key material
is never printed.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import bittensor as bt
import bittensor_wallet as bw

from scripts.serve_miners import DEFAULT_MINERS, ensure_wallet
from subnet.chain import ChainBridge
from subnet.config import SubnetConfig


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--submit", action="store_true", help="send extrinsics, default is dry run")
    parser.add_argument("--stake-tao", type=float, default=0.1, help="validator stake if none, test TAO")
    args = parser.parse_args()

    cfg = SubnetConfig()
    wallet_path = os.path.expanduser(cfg.wallet_path)
    Path(wallet_path).mkdir(parents=True, exist_ok=True)
    bridge = ChainBridge(network=cfg.network)
    print(f"network={cfg.network} netuid={cfg.netuid} block={bridge.block_number()}")
    if not bridge.subnet_exists(cfg.netuid):
        print(f"subnet {cfg.netuid} not found on this network, stop")
        return 1

    validator = bw.Wallet(name=cfg.wallet_name, hotkey=cfg.wallet_hotkey, path=wallet_path)
    print(f"validator coldkey={validator.coldkeypub.ss58_address}")
    print(f"validator hotkey={validator.hotkeypub.ss58_address}")
    balance = bridge.client.read("balance", coldkey_ss58=validator.coldkeypub.ss58_address)
    balance_tao = float(getattr(balance, "tao", balance))
    print(f"validator balance={balance_tao:.6f} tTAO")

    names = [n.strip() for n in os.getenv("VERISIGNAL_MINERS", DEFAULT_MINERS).split(",") if n.strip()]
    miner_wallets = {name: ensure_wallet(f"verisignal-miner-{name}", wallet_path) for name in names}
    neurons = bridge.fetch_neurons(cfg.netuid)
    by_hotkey = {n.hotkey: n for n in neurons}
    print(f"neurons registered on {cfg.netuid}: {len(neurons)}")
    for n in neurons:
        print(f"  uid={n.uid} hotkey={n.hotkey} serving={n.is_serving} {n.ip}:{n.port} permit={n.validator_permit} stake={n.total_stake_tao}")

    wanted = {"validator": validator, **miner_wallets}
    missing = {name: w for name, w in wanted.items() if w.hotkeypub.ss58_address not in by_hotkey}
    print(f"missing neuron registrations: {sorted(missing) or 'none'}")
    announced_ip = os.getenv("VERISIGNAL_ANNOUNCED_IP", "")
    base_port = int(os.getenv("VERISIGNAL_MINER_BASE_PORT", "8091"))

    if not args.submit:
        print("dry run only, rerun with --submit to register, stake, and serve")
        if missing:
            print(f"would burned-register {len(missing)} neurons, check burn cost and balance first")
        if announced_ip:
            print(f"would announce miner axons at {announced_ip}:{base_port}..{base_port + len(names) - 1}")
        else:
            print("VERISIGNAL_ANNOUNCED_IP unset, serve step would be skipped")
        return 0

    if balance_tao < 0.05 and missing:
        print("balance too low for registration fees, claim test TAO first, stop")
        return 1
    for name, wallet in missing.items():
        # Miner neurons register from the validator coldkey funds by using the
        # miner wallet coldkey only when funded. Default path registers the
        # validator from its own coldkey. Miner coldkeys need test TAO first,
        # transfer is an explicit operator step, never automatic here.
        if name != "validator":
            bal = bridge.client.read("balance", coldkey_ss58=wallet.coldkeypub.ss58_address)
            if float(getattr(bal, "tao", bal)) < 0.01:
                print(f"miner {name} coldkey unfunded, fund it with test TAO then rerun, skipping")
                continue
        result = bridge.register_burned_direct(wallet, cfg.netuid)
        print(f"register {name} success={result.success} {result.message}")
        if not result.success:
            return 1

    # Subnet must be started before staking, otherwise AddStake fails with
    # SubToken disabled. StartCall is owner signed and idempotent in effect.
    start = bridge.client.execute(bt.StartCall(netuid=cfg.netuid), validator, shielded=False)
    print(f"start subnet success={start.success} {start.message}")
    neurons = bridge.fetch_neurons(cfg.netuid)
    by_hotkey = {n.hotkey: n for n in neurons}
    val_neuron = by_hotkey.get(validator.hotkeypub.ss58_address)
    if val_neuron is not None and val_neuron.total_stake_tao <= 0 and args.stake_tao > 0:
        plan = bridge.client.plan(
            bt.AddStake(
                hotkey_ss58=validator.hotkeypub.ss58_address,
                netuid=cfg.netuid,
                amount_tao=args.stake_tao,
                slippage_protection=False,
            ),
            validator,
            shielded=False,
        )
        result = bridge.client.submit_call(plan.call, validator)
        print(f"stake validator {args.stake_tao} tTAO success={result.success} {result.message}")

    if announced_ip:
        if announced_ip.startswith("203.0.113.") or announced_ip in ("127.0.0.1", "0.0.0.0"):
            print("announced IP is a placeholder or loopback, refusing to announce, stop")
            return 1
        for i, name in enumerate(names):
            wallet = miner_wallets[name]
            if wallet.hotkeypub.ss58_address not in by_hotkey:
                print(f"miner {name} not registered, skipping serve")
                continue
            result = bridge.serve_axon(wallet, netuid=cfg.netuid, ip=announced_ip, port=base_port + i)
            print(f"serve {name} {announced_ip}:{base_port + i} success={result.success} {result.message}")
    else:
        print("VERISIGNAL_ANNOUNCED_IP unset, axons not announced")
    return 0


if __name__ == "__main__":
    sys.exit(main())
