# VeriSignal

**Calibrated Token and DeFi Risk Intelligence Subnet on Bittensor (Track 1: Build a Subnet)**

VeriSignal is a decentralized Bittensor subnet where competing miners forecast short-horizon token and DeFi market risks (volatility spikes, stablecoin and LST depegs, DEX liquidity drain, and perpetual funding dislocations). Validators verify miner payloads with Sr25519 signatures, evaluate forecasts against delayed public market ground truth using strictly proper scoring rules, apply anti-copycat and anti-Sybil discounts, and publish consensus signals via a REST and MCP agent gateway.

## Live testnet deployment

- Network: Bittensor Testnet, `wss://test.finney.opentensor.ai:443`
- **NetUID: 710**, registered Dec 13, 2026 at block 8,652,099
- Owner coldkey: `5DPgMLxN59CRDK5PTWKB7dDV8CgP4r9cDUcM8tKrniKCKeKh`
- Owner hotkey: `5CdU5X2DWvtrah4qKGDTEMZWUjLSuQVGH5y1NLsqJgVgHNrE`
- Checkpoint 2 close: Dec 22, 2026, 15:59 UTC+8, 08:59 WAT
- Submission text: [docs/CHECKPOINT_2_SUBMISSION.md](docs/CHECKPOINT_2_SUBMISSION.md)
- Live feed design: [docs/LIVE_FEED.md](docs/LIVE_FEED.md)

## How a live round works

1. Validator fetches a live market snapshot, Binance public data primary,
   DeFiLlama settlement check, CoinGecko cross-check, replay fallback labelled.
2. Snapshot is SHA-256 hashed and sent as a signed query to serving miners.
3. Honest miners and adversarial miners, lazy constant, delayed copier,
   Sybil clones, answer with signed forecasts.
4. After the 300 second horizon, ground truth settles from realized prices.
5. Strictly proper Brier and log loss scoring, timeliness and uniqueness
   discounts, EMA smoothing, weights set on chain, consensus published to
   the gateway and dashboard.

## Repository layout

- `subnet/`: configuration, signed protocol schemas, Bittensor chain bridge.
- `validator/`: live and replay oracle, delayed horizon validator loop.
- `miners/`: signed FastAPI axons, three honest reference models, three adversarial models.
- `scoring/`: strictly proper scoring, timeliness, anti-Sybil discounting.
- `gateway/`: REST API and MCP JSON-RPC tools, `get_risk_consensus`, `list_miner_scores`.
- `dashboard/`: static telemetry UI polling the gateway.
- `sim/`: adversarial simulation, honest 95.45 percent, adversaries 4.55 percent.
- `scripts/`: testnet bootstrap, miner serving, live validator, auto-resume wrapper, localnet tools.
- `tests/`: protocol, scoring, simulation, end to end, live oracle tests.
- `docs/`: Checkpoint 1 proposal, Checkpoint 2 submission, live feed note.

## Testnet quickstart

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest -v
PYTHONPATH=. .venv/bin/python scripts/bootstrap_testnet.py
PYTHONPATH=. .venv/bin/python scripts/serve_miners.py
PYTHONPATH=. .venv/bin/python scripts/run_validator_live.py --rounds 1 --horizon 60
```

The bootstrap script is a dry run by default, it reads chain state only.
Pass `--submit` to register neurons, stake, and announce axons, test tokens only.

Single host demo, miners local, labelled local in the log:

```bash
VERISIGNAL_LOCAL_ENDPOINTS="1:<miner-hotkey>:8091,2:<miner-hotkey>:8092" \
PYTHONPATH=. .venv/bin/python scripts/run_validator_live.py --rounds 1 --horizon 60
```

Serving with auto-resume after host pauses:

```bash
./scripts/serve_testnet.sh
```

Environment, never commit secrets: `VERISIGNAL_NETWORK`, `VERISIGNAL_NETUID`,
`VERISIGNAL_WALLET_NAME`, `VERISIGNAL_WALLET_PATH`, `VERISIGNAL_ANNOUNCED_IP`,
`COINGECKO_API_KEY` optional.

## Localnet quickstart

```bash
./scripts/localnet_up.sh
PYTHONPATH=. .venv/bin/python scripts/bootstrap_localnet.py
.venv/bin/pytest -v
```

## License

MIT License. See [LICENSE](LICENSE).
