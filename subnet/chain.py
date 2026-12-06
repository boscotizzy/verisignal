"""Thin wrapper around bittensor v11 SyncClient for metagraph, axon, and weights."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from typing import Optional

import bittensor as bt
import bittensor_wallet as bw


@dataclass(frozen=True)
class NeuronEndpoint:
    uid: int
    hotkey: str
    coldkey: str
    ip: str
    port: int
    active: bool
    validator_permit: bool
    total_stake_tao: float

    @property
    def is_serving(self) -> bool:
        return self.port > 0 and self.ip not in ("0.0.0.0", "")

    def base_url(self, host_override: str | None = None) -> str:
        host = host_override or self.ip
        return f"http://{host}:{self.port}"


def _decode_ip(raw_ip: int | str) -> str:
    if isinstance(raw_ip, str):
        return raw_ip
    if raw_ip <= 0:
        return "0.0.0.0"
    try:
        if raw_ip <= 0xFFFFFFFF:
            return str(ipaddress.IPv4Address(raw_ip))
        return str(ipaddress.IPv6Address(raw_ip))
    except ValueError:
        return "0.0.0.0"


class ChainBridge:
    """Bittensor v11 chain client wrapper for VeriSignal."""

    def __init__(self, network: str = "ws://127.0.0.1:9944") -> None:
        self.network = network
        self._client: Optional[bt.SyncClient] = None

    @property
    def client(self) -> bt.SyncClient:
        if self._client is None:
            self._client = bt.SyncClient(self.network)
        return self._client

    def block_number(self) -> int:
        return int(self.client.block)

    def subnet_exists(self, netuid: int) -> bool:
        subnets = self.client.read("subnets")
        return any(int(s.netuid) == int(netuid) for s in subnets)

    def fetch_neurons(self, netuid: int) -> list[NeuronEndpoint]:
        neurons = self.client.read("neurons", netuid=netuid, lite=False)
        endpoints: list[NeuronEndpoint] = []
        for n in neurons:
            raw = getattr(n, "raw", {}) or {}
            axon = raw.get("axon_info", {}) or {}
            stake_val = getattr(n, "total_stake", 0.0)
            try:
                stake_tao = float(getattr(stake_val, "tao", stake_val))
            except Exception:
                stake_tao = 0.0
            endpoints.append(
                NeuronEndpoint(
                    uid=int(n.uid),
                    hotkey=str(n.hotkey),
                    coldkey=str(n.coldkey),
                    ip=_decode_ip(axon.get("ip", 0)),
                    port=int(axon.get("port", 0)),
                    active=bool(n.active),
                    validator_permit=bool(n.validator_permit),
                    total_stake_tao=stake_tao,
                )
            )
        return endpoints

    def register_burned_direct(self, wallet: bw.Wallet, netuid: int) -> bt.ExtrinsicResult:
        plan = self.client.plan(
            bt.BurnedRegister(netuid=netuid, hotkey_ss58=wallet.hotkeypub.ss58_address),
            wallet,
            shielded=False,
        )
        return self.client.submit_call(plan.call, wallet.coldkey)

    def serve_axon(self, wallet: bw.Wallet, netuid: int, ip: str, port: int) -> bt.ExtrinsicResult:
        return self.client.execute(
            bt.ServeAxon(netuid=netuid, ip=ip, port=port, protocol=4, version=1),
            wallet,
            shielded=False,
        )

    def submit_weights(
        self,
        wallet: bw.Wallet,
        netuid: int,
        uids: list[int],
        weights: list[float],
        force_commit_reveal: bool = False,
    ) -> bt.ExtrinsicResult:
        """Submit validator weights via SetWeights (auto CRv4 when enabled) or forced CommitWeights."""
        if force_commit_reveal:
            intent = bt.CommitWeights(netuid=netuid, uids=uids, weights=weights)
        else:
            intent = bt.SetWeights(netuid=netuid, uids=uids, weights=weights)
        plan = self.client.plan(intent, wallet, shielded=False)
        return self.client.submit_call(plan.call, wallet.hotkey)
