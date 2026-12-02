# stocks-race-24h-1202

[![make.fun · stocks-race-24h-20261202-0400](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/renrensun7-png/stocks-race-24h-1202/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/renrensun7-png/stocks-race-24h-1202/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)

A trading bot for the make.fun bounty [Race a tokenized stock trading bot live for 24 hours](https://make.fun/bounty/stocks-race-24h-20261202-0400): it trades four tokenized US stocks/ETFs (NVDAx, QQQx, SPYx, TSLAx) against USDC, one 1-minute bar at a time, with $1,000 of paper money. Orders fill at the next bar's open (60 s latency), 10 bps fee + 5 bps slippage + pool price impact, long only.

## How it works

One-minute bars are close to a random walk, so no 1-minute signal earns its round-trip cost on its own. The bot therefore keeps it simple:

- **Core:** buys 80% of cash on the first bar, tilted toward the two assets that move: TSLAX 30%, NVDAX 25%, QQQX 15%, SPYX 10%. It rides the drift instead of churning on noise.
- **Swing grid:** the remaining cash plus grid-sell proceeds trade $100 slices on a per-asset grid — 100 bps steps on NVDAX/TSLAX, 60 bps on the quieter QQQX/SPYX — sell a slice one step above the last grid trade, buy it back one step below, with at most 4 slices out in either direction. A full round trip costs about 42 bps, so a 60–100 bps step clears that several times over and matches the multi-hour swings instead of the 1-minute noise.
- **Trade-count guard:** the race window needs at least 20 filled trades. The grid makes 29 on the dev window, so the guard is insurance only: from bar 1200 it tightens the grid to 40 bps if fewer than 18 trades have filled, and to 30 bps from bar 1320 if still below 20.

Everything is a pure function of the bars and fills seen so far: no clock, no network, no randomness, no files. The same bars always give the same orders.

## Local grade (official kit, dev window)

```
net PnL   +8.70 USDC (dev gate: above $0)
trading   29 trades, 0 rejected, max drawdown 0.008, guardrails met
fees      $3.81; at 2x fees net PnL +$4.88
```

Deterministic: two independent grade-local runs plus an L1 regrade reproduced the action log byte for byte. The grid is a broad plateau, not a fit to one window: nearby settings (grid 60–120, slice $100–200) are all positive on the dev window.

## Run

`main.py` (Python 3.13, standard library only) speaks `agent-fun/bars-replay/v1` on stdin/stdout; `vendor/makefun_bars.py` is the kit's protocol shim, copied byte for byte.
