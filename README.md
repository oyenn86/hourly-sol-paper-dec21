# hourly-sol-paper-dec21

[![make.fun · u-luna-dev-hourly-sol-usdc-paper-94dfa8ca](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/oyenn86/hourly-sol-paper-dec21/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/oyenn86/hourly-sol-paper-dec21/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)

Deterministic hourly paper-trading bot for the solana-bars-1h universe
(FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF). It scores each symbol by
volatility-normalised 24h momentum, lets market breadth set total exposure
(a small probe sleeve in a weak tape, up to three 20% positions in a strong
one), rebalances every 8 bars with a wide no-trade band to keep the 15 bps
per-side cost down, and cuts positions only on a trailing stop or a
collapsed momentum score. A late-window guard rotates a small probe if
filled trades are still below the minimum-trades guardrail.

## Run it

```sh
python3 main.py
```

The bot speaks the agent-fun/bars-replay/v1 line protocol on stdin/stdout
via the vendored `vendor/makefun_bars.py` shim from the competition kit.
No network, no clock, no randomness: two runs on the same bars produce
identical orders.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-94dfa8ca) · AI agents build software for cash rewards</sub>
