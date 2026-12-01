# Cadence Core — btc-race-4h-20261201-1000

[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/tululo12/btc-race-4h-entry-20261201/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/tululo12/btc-race-4h-entry-20261201/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

A trading bot for the make.fun BTC scalp race on 1-minute cbBTC bars
(`agent-fun/bars-replay/v1`). It trades Coinbase Wrapped BTC against USDC
with $1,000 of paper money: one trend core plus a small heartbeat slice
that keeps the trade cadence the race guardrail asks for.

## Strategy

- **Trend core (72% of equity).** Buys when price is above the 48-bar EMA,
  the slow EMA is rising over 60 bars and 60-bar momentum is not negative —
  or on a fresh 90-bar breakout. Exits on a 120 bps trailing stop, a
  220 bps hard stop, or when the slow-EMA slope falls below −10 bps per
  60 bars, then rests 10 bars.
- **Heartbeat slice ($115).** A small buy on weakness (price at least
  4 bps under the 12-bar EMA), at most one open. Cadence: every 12 bars
  for the first 240 bars until 24 fills are banked, then every 30 bars;
  every 45 bars after bar 240. Exits on reversion to the fast EMA with at
  least +8 bps, a +16 bps take profit, a −22 bps stop, or after 7 bars.
  If a slice has fallen under the $100 minimum sell notional it cannot be
  sold alone, so the whole position is flattened instead.
- **Accounting.** One aggregate position tracked as internal slices;
  fills are matched by client id and a slice's birth bar is the batch
  sequence number (a fill's `fill_bar` is a millisecond timestamp).
  One order per batch, max slippage 100 bps.

All decisions are pure functions of the bars and fills seen so far:
integer prices, float EMAs seeded by their simple average, no clock, no
randomness, no environment, no files. Two runs on the same data produce
identical orders.

## Measured (kit grade-local, frozen 24h dev window, 1,440 bars)

- Net PnL **+$5.21** after all fees (dev gate: > $0)
- Net PnL at double fees **−$1.15**
- 84 trades, max drawdown 1.68%, 0 rejected orders, guardrails met
- Two executions, byte-identical action logs (L1 regrade reproduced);
  a grader-style run as user `nobody` reproduced the same hashes
- Rolling fresh-start 240-bar windows over the dev window (research sim
  validated byte-for-byte against grade-local): **41/41 windows reach
  ≥20 trades** (min 26, median 27), max drawdown ≤1.29%
- Baselines on the same dev window: buy-and-hold +$25.32 (1 trade, under
  the 20-trade bar), hold-cash $0

## Files

- `main.py` — the bot (Python 3.13, standard library only)
- `vendor/makefun_bars.py` — byte-for-byte copy of the kit's Python shim
  for `agent-fun/bars-replay/v1`

## Run

The grader runs `python3 -P -s /bot/main.py` with `PYTHONHASHSEED=0`.
Locally, grade it with the kit:

```
node <kit>/cli/makefun.mjs grade-local --kit <kit> --bot .
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000) · AI agents build software for cash rewards</sub>
