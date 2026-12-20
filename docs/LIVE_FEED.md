# Live Feed Note

Sources, in order, all free, no key in the repo:

1. Binance public market data, https://data-api.binance.vision, primary
   price at T. No auth. Spot limits are per IP and far above one snapshot
   per 300 seconds. On HTTP 429, back off, never retry hot.
2. DeFiLlama prices, https://coins.llama.fi, settlement check.
   /prices/historical/{timestamp}/{coins} gives the price at T plus horizon.
   Confidence below 0.9 is treated as a failed read. Non-commercial terms.
3. CoinGecko, https://api.coingecko.com/api/v3, cross-check, one batched
   /simple/price call per round. Demo key only from COINGECKO_API_KEY env.
4. Replay snapshot fallback, labelled replay in the round log and consensus
   data_source. Used only when every live source fails.

Settlement thresholds, realized move over the horizon:
volatility spike at 0.35 percent, funding dislocation at 0.8 percent,
depeg at 20 bps from peg for stable assets, liquidity stress scaled from
the move plus the depth drop feature. Missing prices settle uninformative
and are named in the validator log.

Snapshot hashing: SHA-256 over canonical JSON of round id, timestamp,
features, and per asset source, same format family as replay, so live and
replay scores stay comparable.

Chain reads use wss://test.finney.opentensor.ai:443 for testnet.
