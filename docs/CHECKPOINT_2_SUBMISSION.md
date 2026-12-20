# VeriSignal Checkpoint 2 Submission: Working Prototype

Track 1, Build a Subnet, 2026 Bittensor Global Hackathon.
Checkpoint 2 window: Dec 13, 2026 16:00 to Dec 22, 2026 15:59 UTC+8.
Hard close: Dec 22, 2026, 08:59 WAT. Submit target: Dec 21 evening WAT.

## Testnet deployment

- Network: Bittensor Testnet, wss://test.finney.opentensor.ai:443
- NetUID: 710
- Registered: Dec 13, 2026, block 8,652,099
- Owner coldkey: 5DPgMLxN59CRDK5PTWKB7dDV8CgP4r9cDUcM8tKrniKCKeKh
- Owner hotkey: 5CdU5X2DWvtrah4qKGDTEMZWUjLSuQVGH5y1NLsqJgVgHNrE
- Registration extrinsic: 0xb7f10a75b00c7887ad4211cbec5cee26e2d2092f98117723410d23613fb52456
- Cost: 1.0 tTAO lock plus fees, test tokens only, no cash spend.

## What changed since Checkpoint 1

1. Live feed oracle. Binance public market data primary via
   data-api.binance.vision, DeFiLlama historical prices as the settlement
   check with a 0.9 confidence gate, CoinGecko as cross-check with the key
   read from the environment only. Replay snapshot remains the labelled
   fallback when every live source fails. A price is never invented.
2. Delayed horizon validator loop. Miners are queried at T on a hashed live
   snapshot, ground truth settles from realized prices at T plus 300 seconds,
   forecasts score under strictly proper Brier and log loss rules, consensus
   publishes to the gateway state file, weights submit on chain.
3. Adversarial miners as live axons. Lazy constant, delayed copier, and
   Sybil clone ring members serve beside the three honest reference miners,
   so the anti-copycat and anti-Sybil discounts are visible live, not only
   in simulation.
4. Testnet serving runner with auto-resume. Miners, gateway, and validator
   restart automatically after host pauses. Bootstrap script is dry run by
   default and refuses placeholder announced IPs.
5. Testnet defaults. Config now defaults to the testnet endpoint and
   NetUID 710, localnet host override is off unless explicitly set, so the
   validator queries real axon addresses from the metagraph.

## Mechanism, unchanged from the proposal

Miners forecast four risk dimensions per asset over a 300 second horizon:
volatility spike, depeg or drawdown, liquidity stress, funding dislocation.
Validators verify Sr25519 signed payloads, score against delayed public
ground truth with strictly proper rules, apply timeliness and uniqueness
discounts with originator protection, smooth with an EMA, and set weights.
Consensus signals publish through a REST and MCP gateway for agents.

Simulation evidence, local and labelled as such: 25 epoch adversarial sim,
honest specialists 95.45 percent of weight, adversaries 4.55 percent.

## Go to market summary

Buyers are trading agents, DeFi risk desks, and wallet or exchange risk
teams that need calibrated short horizon risk probabilities as an API.
VeriSignal sells consensus signals and miner score feeds through the gateway,
priced per query or subscription, with the subnet incentive keeping miner
models honest and current. First wedge: stablecoin and LST depeg alerts for
treasuries and agent frameworks. Expansion: volatility and liquidity stress
signals for perpetuals desks, then a public risk index.

## Run it

See README testnet quickstart. Dry run first:
python scripts/bootstrap_testnet.py
Then serve miners, run one live validator round, check the gateway.

## Live evidence, Dec 20, 2026

- Neurons: UID 0 validator with permit, UIDs 1 to 6 miners, ensemble,
  baseline, regime, lazy constant, delayed copier, Sybil clone.
- Miner axons announced on chain at ports 8091 to 8096, blocks 8,702,938
  to 8,702,953. Inbound reachability from outside the serving host is not
  yet proven, the validator currently queries them on the same host.
- Subnet started and validator staked 0.2 tTAO, Dec 20.
- First live round live-1797779798, live_public sources, 6 of 6 signed
  predictions, weights submitted on chain with success, validator
  LastUpdate block 8,702,967. Commit reveal is enabled, reveal period
  1 epoch, tempo 360 blocks, so revealed weights land after the epoch.
- Round weights: ensemble 0.2573, baseline 0.2508, regime 0.2484,
  lazy constant 0.0, delayed copier 0.2348, Sybil clone 0.0087.
- Tests: 10 passed on a fresh clone. Adversarial sim reproduces,
  honest 0.954513, adversaries 0.045487.
