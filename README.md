# VeriSignal

**Calibrated Token and DeFi Risk Intelligence Subnet on Bittensor (Track 1: Build a Subnet)**

VeriSignal is a decentralized Bittensor subnet where competing miners forecast short-horizon token and DeFi market risks (volatility spikes, stablecoin/LST depegs, DEX liquidity drain, and perpetual funding dislocations). Validators verify miner payloads with Sr25519 signatures, evaluate forecasts against delayed public market ground truth using strictly proper scoring rules, apply anti-copycat and anti-Sybil discounts, and publish consensus signals via a REST and MCP agent gateway.

## Repository Layout

- `subnet/`: Configuration, canonical signed protocol schemas, and Bittensor v11 chain bridge.
- `validator/`: Deterministic market snapshot oracle and scoring validator runner.
- `miners/`: Signed FastAPI axon server and three distinct reference models (`ewma-baseline-v1`, `volatility-regime-v1`, `multifactor-ensemble-v1`).
- `scoring/`: Strictly proper Brier and log-loss skill scoring, timeliness factor, and originator-safe anti-Sybil discounting.
- `gateway/`: Agent-ready REST API and MCP JSON-RPC tool server (`get_risk_consensus`, `list_miner_scores`).
- `dashboard/`: Lightweight static telemetry UI polling the Gateway API.
- `sim/`: Multi-epoch adversarial simulation suite pitting honest specialists against lazy, delayed-copier, and Sybil clone ring strategies.
- `scripts/`: Docker localnet lifecycle and automated wallet, subnet, and neuron bootstrap scripts.
- `tests/`: Unit, adversarial simulation, and end-to-end HTTP/MCP verification tests.
- `docs/`: Checkpoint #1 Project Proposal draft and architecture specifications.

## 3-Command Localnet Quickstart

```bash
./scripts/localnet_up.sh
PYTHONPATH=. .venv/bin/python scripts/bootstrap_localnet.py
.venv/bin/pytest -v
```

## License

MIT License. See [LICENSE](LICENSE).
