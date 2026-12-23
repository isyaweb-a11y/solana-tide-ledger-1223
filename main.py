"""Tide Ledger -- a cash-default Solana 1H paper bot with three sleeves.

The final window is 72 hourly bars that do not exist yet, so this bot is built
around regimes rather than a fitted signal:

1. Anchor probe (bar 0): 26% spread over the four high-beta names. Enough beta
   to matter if the window simply runs up, small enough that a crash is a
   buying opportunity instead of a drawdown problem. Cash is the default.
2. Washout ladder: when the equal-weight basket is down 4% / 6.5% / 9% from
   its rolling peak, at least four of seven symbols are down >2.5% in 9h, the
   9h basket velocity is still negative, and the last 2h show selling slowing
   (or the drawdown is already extreme), deploy 24% / 34% / 36% of equity
   into the four memes, weighted toward the deepest dips. Rungs ease by up to
   1.6pp as the window ages so capital is never stranded. After banking a
   first washout, a second capitulation can reload 30% (twice at most).
3. Trend lane: if no washout has fired and the basket is not falling, deploy
   toward a target exposure (96% in a clear uptrend, 55% flat, 40% soft)
   into the strongest memes+SOL by 12h strength. The target ramps with time,
   so a quiet tape still ends up invested instead of idle. After a washout
   has been banked, the same lane reopens as a recovery lane when the basket
   is up >2% in 12h and exposure is low, so a V-shaped window is ridden
   rather than watched from cash.

Exits bank strength: washout positions sell half at +7% and trail the rest,
with a -8.5% hard stop and a 48h time stop; trend positions stop at -5% and
trail 5% once up 2%. An equity brake cuts trend exposure on a 5.5% drawdown
from peak. A rotation guard guarantees the 8-trade minimum in a dead tape.

Deterministic: no clock, no randomness, no network, stdlib only.
"""

import math
import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOLS = ["FARTCOIN", "JITOSOL", "POPCAT", "RAY", "SOL", "WETH", "WIF"]
MEMES = ["FARTCOIN", "POPCAT", "RAY", "WIF"]
ANCHOR = {"WIF": 0.07, "POPCAT": 0.07, "FARTCOIN": 0.06, "RAY": 0.06}
RUNGS = [(-0.04, 0.24), (-0.065, 0.34), (-0.09, 0.36)]
PRECEDENCE = {"anchor": 0, "trend": 1, "wash2": 2, "wash": 3}
USDC = 1_000_000


class TideLedger:
    def __init__(self):
        self.closes = {s: [] for s in SYMBOLS}
        self.basket = []
        self.sleeve = {}
        self.entry_bar = {}
        self.peak_close = {}
        self.cooldown_until = {s: -1 for s in SYMBOLS}
        self.anchor_cut_done = set()
        self.wash_level = 0
        self.reloads = 0
        self.last_wash_bar = -99
        self.last_trend_bar = -99
        self.peak_equity = None
        self.orders_sent = 0
        self.started = False

    # -- helpers ---------------------------------------------------------
    def ret(self, symbol, look, i):
        hist = self.closes[symbol]
        j = max(0, i - look)
        if not hist or hist[j] <= 0:
            return 0.0
        return hist[i] / hist[j] - 1.0

    def basket_ret(self, look, i):
        j = max(0, i - look)
        return self.basket[i] / self.basket[j] - 1.0

    def buy(self, state, orders, symbol, notional_usdc, sleeve, slippage_bps=300):
        notional = int(notional_usdc * USDC)
        spent = sum(o["notional_quote_units"] for o in orders if o["side"] == "buy")
        notional = min(notional, state.cash - spent, state.weight_room(symbol))
        if notional < 25 * USDC:
            return False
        orders.append({
            "side": "buy",
            "symbol": symbol,
            "notional_quote_units": notional,
            "max_slippage_bps": slippage_bps,
        })
        old = self.sleeve.get(symbol)
        if old is None or PRECEDENCE[sleeve] >= PRECEDENCE.get(old, 0):
            self.sleeve[symbol] = sleeve
        self.orders_sent += 1
        return True

    def sell_frac(self, state, orders, symbol, frac, slippage_bps=400):
        holding = state.positions.get(symbol)
        if holding is None or holding.qty <= 0:
            return False
        qty = int(holding.qty * frac)
        if qty <= 0:
            return False
        orders.append({
            "side": "sell",
            "symbol": symbol,
            "qty": qty,
            "max_slippage_bps": slippage_bps,
        })
        self.orders_sent += 1
        return True

    # -- main callback ---------------------------------------------------
    def on_batch(self, state, batch):
        i = state.seq - state.warmup_bars  # tradable bar index
        for s in SYMBOLS:
            close = state.close(s)
            self.closes[s].append(close if close else (self.closes[s][-1] if self.closes[s] else 1))
        base = [self.closes[s][0] for s in SYMBOLS]
        self.basket.append(
            sum(self.closes[s][-1] / base[k] for k, s in enumerate(SYMBOLS)) / len(SYMBOLS)
        )
        if state.warming_up:
            return []
        idx = len(self.basket) - 1  # history index (warmup bars included)

        equity = state.equity / USDC
        if self.peak_equity is None or equity > self.peak_equity:
            self.peak_equity = equity

        # Track position metadata; forget closed positions.
        for s in list(self.sleeve):
            if s not in state.positions:
                del self.sleeve[s]
                self.entry_bar.pop(s, None)
                self.peak_close.pop(s, None)
        for s, holding in state.positions.items():
            if s not in self.entry_bar:
                self.entry_bar[s] = i
                self.peak_close[s] = self.closes[s][-1]
                self.sleeve.setdefault(s, "anchor")
            self.peak_close[s] = max(self.peak_close[s], self.closes[s][-1])

        orders = []

        # Anchor probe on the first tradable bar.
        if not self.started:
            self.started = True
            for symbol, weight in ANCHOR.items():
                self.buy(state, orders, symbol, equity * weight, "anchor", 250)
            return orders

        # ---- exits ------------------------------------------------------
        for s in list(state.positions):
            holding = state.positions[s]
            value = state.value(s, holding.qty) / USDC
            cost = holding.cost / USDC
            ret = value / cost - 1.0 if cost > 0 else 0.0
            age = i - self.entry_bar.get(s, i)
            sleeve = self.sleeve.get(s, "anchor")
            from_peak = self.closes[s][-1] / self.peak_close[s] - 1.0 if self.peak_close.get(s) else 0.0
            if sleeve == "wash":
                if ret >= 0.13:
                    self.sell_frac(state, orders, s, 1.0)
                    self.cooldown_until[s] = i + 6
                elif ret >= 0.07 and age >= 3:
                    if self.sell_frac(state, orders, s, 0.5):
                        self.sleeve[s] = "wash2"
                elif ret <= -0.085:
                    self.sell_frac(state, orders, s, 1.0)
                    self.cooldown_until[s] = i + 12
                elif age >= 48 and ret > 0.005:
                    self.sell_frac(state, orders, s, 1.0)
            elif sleeve == "wash2":
                if from_peak <= -0.04 and ret > 0:
                    self.sell_frac(state, orders, s, 1.0)
                elif ret >= 0.16:
                    self.sell_frac(state, orders, s, 1.0)
                elif age >= 66:
                    self.sell_frac(state, orders, s, 1.0)
            elif sleeve == "trend":
                if ret <= -0.05:
                    self.sell_frac(state, orders, s, 1.0)
                    self.cooldown_until[s] = i + 8
                elif from_peak <= -0.05 and ret > 0.02:
                    self.sell_frac(state, orders, s, 1.0)
            elif sleeve == "anchor":
                if ret <= -0.09 and s not in self.anchor_cut_done:
                    self.anchor_cut_done.add(s)
                    self.sell_frac(state, orders, s, 0.5)

        # Equity brake: cut trend exposure on a real drawdown from peak.
        if i > 6 and equity < self.peak_equity * (1 - 0.055):
            for s in list(state.positions):
                if self.sleeve.get(s) == "trend":
                    self.sell_frac(state, orders, s, 1.0)
                    self.cooldown_until[s] = max(self.cooldown_until[s], i + 6)

        if i < 3:
            return orders

        # ---- regime features ---------------------------------------------
        basket_peak = max(self.basket[max(0, idx - 35):idx + 1])
        basket_dd = self.basket[idx] / basket_peak - 1.0
        breadth = sum(1 for s in SYMBOLS if self.ret(s, 9, idx) < -0.025)
        velocity = self.basket_ret(9, idx)
        stab = self.basket_ret(2, idx)
        invested = sum(
            state.value(s, h.qty) for s, h in state.positions.items()
        ) / USDC
        exposure = invested / equity if equity > 0 else 0.0

        # ---- washout ladder ----------------------------------------------
        if self.wash_level < len(RUNGS) and i <= 64:
            trigger, deploy = RUNGS[self.wash_level]
            ease = 0.0 if i < 36 else (0.008 if i < 54 else 0.016)
            if (
                basket_dd <= trigger + ease
                and breadth >= 4
                and velocity <= -0.015
                and (stab >= -0.009 or basket_dd <= -0.095)
            ):
                picks = sorted(MEMES, key=lambda s: self.ret(s, 18, idx))
                weights = [max(0.15, -self.ret(s, 18, idx)) for s in picks]
                total_w = sum(weights)
                placed = False
                for s, w in zip(picks, weights):
                    placed = self.buy(
                        state, orders, s, equity * deploy * w / total_w, "wash", 400
                    ) or placed
                if placed:
                    self.wash_level += 1
                    self.last_wash_bar = i
                    return orders

        # ---- washout reload ----------------------------------------------
        if (
            self.wash_level >= 2
            and self.reloads < 2
            and i - self.last_wash_bar >= 14
            and i <= 60
            and exposure < 0.45
            and basket_dd <= -0.05
            and breadth >= 4
            and velocity <= -0.025
            and stab >= -0.009
        ):
            placed = False
            for s in MEMES:
                placed = self.buy(state, orders, s, equity * 0.30 / 4, "wash", 400) or placed
            if placed:
                self.reloads += 1
                self.last_wash_bar = i
                return orders

        # ---- trend lane ----------------------------------------------------
        basket_12h = self.basket_ret(12, idx)
        if (
            i >= 9
            and i <= 60
            and (self.wash_level == 0 or (basket_12h > 0.02 and exposure < 0.45))
            and basket_12h > -0.006
            and basket_dd > -0.045
            and i - self.last_trend_bar >= 6
        ):
            basket_since_start = self.basket[idx] - 1.0
            if basket_since_start > 0.01:
                target = 0.96
            elif basket_since_start > -0.02:
                target = 0.55
            else:
                target = 0.40
            ramp = min(1.0, (i - 9 + 6) / 12)
            target *= 0.45 + 0.55 * ramp
            if exposure < target - 0.06:
                scored = []
                for s in MEMES + ["SOL"]:
                    if i <= self.cooldown_until[s]:
                        continue
                    hist = self.closes[s]
                    log_rets = [
                        math.log(hist[k] / hist[k - 1])
                        for k in range(max(1, idx - 11), idx + 1)
                        if hist[k - 1] > 0
                    ]
                    vol = statistics.pstdev(log_rets) if len(log_rets) > 1 else 0.01
                    score = self.ret(s, 12, idx) + 0.5 * self.ret(s, 3, idx) - 0.35 * vol
                    scored.append((score, s, self.ret(s, 12, idx)))
                scored.sort(reverse=True)
                picks = [s for _, s, r12 in scored[:4] if r12 > -0.02]
                need = (target - exposure) * equity
                if picks and need > 150:
                    for s in picks:
                        self.buy(state, orders, s, need / len(picks), "trend", 250)
                    self.last_trend_bar = i
                    return orders

        # ---- anti-idle rotation guard --------------------------------------
        if i in (30, 48) and self.orders_sent < 8 and state.positions:
            smallest = min(
                state.positions,
                key=lambda s: state.value(s, state.positions[s].qty),
            )
            self.sell_frac(state, orders, smallest, 1.0)
            best = max(SYMBOLS, key=lambda s: self.ret(s, 12, idx))
            self.buy(state, orders, best, equity * 0.06, "trend", 250)

        return orders


_bot = TideLedger()
makefun_bars.run(_bot.on_batch)
