# Tide Ledger — Solana 1H paper bot

Entry for the make.fun bounty
[Solana 1H Bar Paper Sprint (Dec 23)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333).

[![make.fun](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333/isyaweb-a11y/solana-tide-ledger-1223/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333/leaderboard)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333/isyaweb-a11y/solana-tide-ledger-1223/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333)

A deterministic, stdlib-only Python bot for the `bars-replay/v1` harness
(72 hourly bars, FARTCOIN/JITOSOL/POPCAT/RAY/SOL/WETH/WIF, 10,000 USDC paper
capital, 1-bar latency, 25% max weight per symbol).

Cash is the default position. Three sleeves share the book:

- **Anchor probe** — 26% in the four high-beta names from bar 0, so a window
  that simply runs up is participated in, while a crash stays survivable.
- **Washout ladder** — layered buy-the-dip at basket drawdowns of
  4% / 6.5% / 9% from the rolling peak, gated on capitulation breadth
  (≥4 of 7 symbols down >2.5% in 9h), negative 9h velocity, and selling
  slowing over the last 2h. Rungs ease as the window ages, and a second
  capitulation after banking the first can reload.
- **Trend / recovery lane** — if no washout fires (or after one is banked and
  the basket is recovering hard), exposure ramps toward 96% in a clear
  uptrend into the strongest memes+SOL, less in flat or soft tapes.

Exits bank strength (half at +7% on washout positions, then a trailing stop),
hard stops and an equity brake cap drawdown, and a rotation guard keeps the
bot above the 8-trade minimum even in a dead-flat tape. No clock, no
randomness, no network: two runs produce byte-identical action logs.

Run: `python3 main.py` speaks the bars-replay protocol on stdin/stdout via
the vendored `vendor/makefun_bars.py` shim.
