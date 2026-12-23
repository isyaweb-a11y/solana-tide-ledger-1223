# Strategy notes

Final window: 72 hourly bars recorded after entries close, ranked by net PnL,
prize only above the equal-weight buy-and-hold baseline, guardrails ≥8 trades
and ≤25% max drawdown. The dev window was a capitulation (-10.3% basket in
24h) followed by a partial rebound, and the dev leaderboard is dominated by
washout/cash-default bots — but the final window can equally run up, chop, or
keep falling, so the bot is regime-based rather than fitted to dev.

- Anchor probe 26% high-beta from bar 0 (beta if it runs, survivable if not).
- Washout ladder 24/34/36% of equity at basket -4/-6.5/-9% from rolling peak,
  breadth + velocity + stabilization gates, dip-weighted across the 4 memes,
  triggers easing with age, up to two 30% reloads on a second capitulation.
- Trend lane to 96/55/40% target exposure (up/flat/soft) into 12h-strength
  memes+SOL when no washout has fired; reopens as a recovery lane after a
  banked washout. Time-ramped target = anti-idle guarantee.
- Exits: washout half at +7%, trail 4%, hard stop -8.5%, 48h time stop;
  trend stop -5%, trail 5%; equity brake cuts trend at -5.5% from peak;
  rotation guard guarantees ≥8 trades in a flat tape.

Validated in a local simulator (next-open fills, 10bps fee + 5bps slippage,
25% weight cap) on the dev window, its 72h slices, a mirrored uptrend, and
seeded synthetic regimes (uptrend, downtrend, sideways, crash-rebound,
crash-no-bounce, pump-fade, late crash): ≥9 trades in every scenario,
positive median PnL in crash-rebound / pump-fade / late-crash, beats
buy-and-hold in most down/crash paths while keeping uptrend participation.
