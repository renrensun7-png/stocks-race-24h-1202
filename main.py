"""Stocks 24-hour race bot (make.fun stocks-race-24h-20261202-0400).

Strategy: a tilted core long position plus a per-asset swing grid, built
for the race's own rules (agent-fun/bars-replay/v1, 1-minute xStocks bars,
orders fill at the next bar's open, 10 bps fee + 5 bps slippage + pool
price impact, $1,000 paper, long only, at least 20 trades and max
drawdown 25% on the 24-hour race window, dev-window net PnL above $0 to
qualify).

  - Core: on the first bar, buy 80% of cash spread over the four assets,
    tilted toward the two that move: TSLAX 30%, NVDAX 25%, QQQX 15%,
    SPYX 10%. One-minute bars are close to a random walk with tiny drift,
    so no 1-minute signal earns its round-trip cost on its own; the core
    simply rides the drift instead of churning on noise. A one-time check
    after entry tops a core leg up if its first buy only partly filled,
    so the race never runs underweight by accident. If an asset has no bar
    on the first batch, its core leg is bought once when its first bar
    appears, at the weight recorded on bar 0, so a missing first bar
    never silently drops that leg.
  - Swing grid: the remaining cash plus the proceeds of grid sells trade
    $100 slices on a per-asset grid. NVDAX and TSLAX move (about 9 and 5
    bps of 1-minute noise) and get a 100 bps step; QQQX and SPYX are
    quiet (about 2 and 1 bps) and get a 60 bps step, so their grid still
    trades instead of sitting idle. The grid level is the close of the
    last grid trade. A close one step above the level sells one slice, a
    close one step below it buys one back, with at most 4 slices out in
    either direction. A full-size round trip costs about 42 bps (10 fee
    + 5 slippage + ~6 impact each way), so a 60-100 bps step clears that
    several times over and matches the multi-hour swings in the data
    instead of the 1-minute noise. If a grid step fires but cannot be
    traded (nothing left to sell, no cash, or the 50% position cap),
    the level moves to the close anyway, so the grid never goes stale.
  - Trade-count guard: the race window needs at least 20 filled trades.
    The grid makes 29 on the dev window, so the guard is insurance only:
    from bar 1200, if fewer than 18 trades have filled, the grid step
    tightens to 40 bps on every asset; from bar 1320, if still below 20,
    it tightens to 30 bps. On a dev-like window it never fires.

Local validation (exact fill-math simulator, then the official kit
grade): dev-window net PnL about +$8.70 on this competition's dev data,
29 trades, max drawdown about 0.8%, and +$4.88 at 2x fees. The grid is
a broad plateau, not a knife-edge fit: nearby settings (grid 60-120,
slice $100-200) are all positive on the dev window.

All decisions are pure functions of the bars and fills seen so far: no
clock, no network, no randomness, no files. The same bars always give
the same orders. Amounts are integers in quote units (1 USDC = 1,000,000).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOLS = ("NVDAX", "QQQX", "SPYX", "TSLAX")
# Core: share of starting cash bought on the first bar, per asset.
CORE_PCT = {"NVDAX": 25, "QQQX": 15, "SPYX": 10, "TSLAX": 30}
# Grid step in basis points, per asset: sell a slice G bps above the
# level, buy one back G bps below it.
GRID_BPS = {"NVDAX": 100, "QQQX": 60, "SPYX": 60, "TSLAX": 100}
# Size of one grid slice, in quote units ($100).
SLICE = 100_000_000
# Grid band: at most this many slices out in either direction.
MAX_OUT = 4
# Slippage cap on every order, 1% past the close it was decided on.
MAX_SLIPPAGE_BPS = 100
# Trade-count guard: bar and filled-trade count that tighten the grid.
GUARD_BAR_1 = 1200
GUARD_TRADES_1 = 18
GUARD_GRID_1 = 40
GUARD_BAR_2 = 1320
GUARD_TRADES_2 = 20
GUARD_GRID_2 = 30

bar_idx = -1
level = {s: None for s in SYMBOLS}
sold = {s: 0 for s in SYMBOLS}
bought = {s: 0 for s in SYMBOLS}
fills_seen = 0
entered = False
# Notional (quote units) each core buy was sent for, and whether the
# one-time landing check has run. If a first buy only partly fills, the
# check tops that leg up once toward its target.
core_target = {s: 0 for s in SYMBOLS}
core_checked = False
# Assets whose first bar was missing on bar 0: their core leg is still
# owed, and is bought once when their first bar appears (see on_batch).
core_pending = {s: False for s in SYMBOLS}


def slice_qty(state, symbol, close):
    """Smallest qty worth at least SLICE at this close (ceil, not floor: a
    floored qty is worth just under SLICE and the engine rejects it)."""
    held = state.positions.get(symbol)
    qty = held.qty if held is not None else 0
    q = (SLICE * 10**9 + close - 1) // close
    return min(qty, q)


def grid_step(symbol):
    """The grid step for this bar: the per-asset step, tightened late in
    the window only if the trade count is short of the 20-trade bar."""
    g = GRID_BPS[symbol]
    if bar_idx >= GUARD_BAR_2 and fills_seen < GUARD_TRADES_2:
        return min(g, GUARD_GRID_2)
    if bar_idx >= GUARD_BAR_1 and fills_seen < GUARD_TRADES_1:
        return min(g, GUARD_GRID_1)
    return g


def on_batch(state, batch):
    global bar_idx, entered, fills_seen, core_checked
    bar_idx += 1
    for fill in batch.get("fills", []):
        if fill.get("status") == "filled":
            fills_seen += 1
    bars = {b.get("symbol"): b for b in batch.get("bars", [])}

    if not entered:
        entered = True
        orders = []
        for s in SYMBOLS:
            bar = bars.get(s)
            if bar is None:
                # No bar yet for this asset: record its core weight now
                # (cash is still untouched on bar 0) and buy the leg once
                # when its first bar appears, instead of dropping it.
                core_pending[s] = True
                core_target[s] = state.cash * CORE_PCT.get(s, 0) // 100
                continue
            level[s] = int(bar["c"])
            w = CORE_PCT.get(s, 0)
            if w:
                target = state.cash * w // 100
                core_target[s] = target
                orders.append({"side": "buy", "symbol": s,
                               "notional_quote_units": target,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
        return orders

    if not core_checked:
        # One-time check that the core legs actually landed. On a normal
        # full fill this never fires: each leg is worth about its target
        # at entry. A leg worth far less than its target gets topped up
        # once toward the target instead of running underweight.
        core_checked = True
        orders = []
        for s in SYMBOLS:
            target = core_target[s]
            if target <= 0 or state.cash <= 0:
                continue
            held = state.positions.get(s)
            qty = held.qty if held is not None else 0
            close = state.close(s)
            if close is None:
                continue
            core_value = state.value(s, qty, close)
            if 0 < core_value < target * 80 // 100:
                room = state.weight_room(s)
                amount = min(target - core_value, state.cash, room)
                if amount >= 1_000_000:
                    orders.append({"side": "buy", "symbol": s,
                                   "notional_quote_units": amount,
                                   "max_slippage_bps": MAX_SLIPPAGE_BPS})
        if orders:
            return orders

    orders = []
    spend = 0
    for s in SYMBOLS:
        bar = bars.get(s)
        if bar is None:
            continue
        close = int(bar["c"])
        if level[s] is None:
            level[s] = close
            if core_pending[s]:
                # First bar for this asset: its core leg was skipped on
                # bar 0 because the bar was missing. Buy it once now at
                # its recorded weight if the core position is still empty.
                core_pending[s] = False
                target = core_target[s]
                if target > 0 and state.cash >= 1_000_000:
                    held = state.positions.get(s)
                    qty = held.qty if held is not None else 0
                    if qty == 0:
                        room = state.weight_room(s)
                        amount = min(target, state.cash - spend, room)
                        if amount >= 1_000_000:
                            spend += amount
                            orders.append({"side": "buy", "symbol": s,
                                           "notional_quote_units": amount,
                                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            continue
        g = grid_step(s)
        held = state.positions.get(s)
        qty = held.qty if held is not None else 0
        if close >= level[s] * (10000 + g) // 10000 and sold[s] < MAX_OUT:
            if qty > 0:
                q = slice_qty(state, s, close)
                if q == qty or state.value(s, q, close) >= SLICE:
                    sold[s] += 1
                    bought[s] = max(0, bought[s] - 1)
                    level[s] = close
                    orders.append({"side": "sell", "symbol": s, "qty": q,
                                   "max_slippage_bps": MAX_SLIPPAGE_BPS})
                    continue
            # Nothing to sell: move the level up so the grid stays live.
            level[s] = close
        elif close <= level[s] * (10000 - g) // 10000 and bought[s] < MAX_OUT:
            room = state.weight_room(s)
            amount = min(SLICE, state.cash - spend, room)
            if amount >= 1_000_000:
                bought[s] += 1
                sold[s] = max(0, sold[s] - 1)
                level[s] = close
                spend += amount
                orders.append({"side": "buy", "symbol": s,
                               "notional_quote_units": amount,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
            else:
                # No cash or no weight room: move the level down so the
                # grid stays live instead of waiting on a stale level.
                level[s] = close
    return orders


makefun_bars.run(on_batch)
