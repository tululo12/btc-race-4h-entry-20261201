"""Cadence Core -- BTC scalp bot for make.fun btc-race-4h-20261201-1000.

Protocol agent-fun/bars-replay/v1, one symbol (CBBTC vs USDC), 1-minute bars.
Long only, one aggregate position tracked as internal slices:

- Trend core (72% of equity): buys when price is above the 48-bar EMA, the
  slow EMA is rising over 60 bars and 60-bar momentum is not negative (or on
  a fresh 90-bar breakout). Exits on an 85 bps trailing stop, a 220 bps hard
  stop, or when the slow-EMA slope turns below -10 bps/60 bars.
- Heartbeat slice ($115): a small buy on weakness (price at least 4 bps
  under the 12-bar EMA), at most one open, on a 12-bar cadence for the first
  240 bars (slowing once 24 fills are banked, and to 45 bars afterwards).
  Exits on reversion to the fast EMA with at least +13 bps, a +16 bps take
  profit, a -22 bps stop, or after 7 bars. If a slice has fallen under the
  $100 minimum sell notional it cannot be sold alone, so the whole position
  is flattened instead (an emptying sell is always allowed).

Every decision is a pure function of the bars and fills seen so far: integer
prices, EMAs seeded by simple averages, no clock, no randomness, no
environment, no files. Fill bookkeeping uses the batch sequence number as a
slice's birth bar (a fill's fill_bar field is a millisecond timestamp).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
MIN_NOTIONAL = 100_000_000          # $100 in micro-USDC
MAX_SLIP_BPS = 100

EF_N = 12
ES_N = 48
CORE_PCT_NUM = 72                   # core size: 72% of equity
CORE_TRAIL_BPS = 85.0
CORE_STOP_BPS = 220.0
CORE_EXIT_SLOPE = -10.0             # slow-EMA slope (bps per 60 bars)
CORE_COOL = 10
HB_SIZE = 115_000_000               # $115
HB_CYCLE_FAST = 12
HB_CYCLE_DONE = 30
HB_CYCLE_SLOW = 45
HB_FILL_TARGET = 24
HB_DIP_BPS = 4.0
HB_STARVE = 5
HB_TP_BPS = 16.0
HB_SL_BPS = 22.0
HB_TTL = 7
REV_MIN_BPS = 13.0


class Bot:
    def __init__(self):
        self.closes = []
        self.ema_f = None
        self.ema_s = None
        self.ema_s_hist = []
        self.core = None            # {"q", "entry", "born", "peak"}
        self.hb = None              # {"q", "entry", "born"}
        self.pending = None         # (client_id, tag) of the order in flight
        self.fills = 0
        self.core_cool_until = -1
        self.last_hb_buy = -99
        self.order_n = 0

    # -- helpers ---------------------------------------------------------
    @staticmethod
    def bps(a, b):
        return (a / b - 1.0) * 10000.0

    def _cid(self, tag):
        self.order_n += 1
        return f"{tag}{self.order_n}"

    def _update_emas(self, c):
        self.closes.append(c)
        for attr, n in (("ema_f", EF_N), ("ema_s", ES_N)):
            cur = getattr(self, attr)
            if cur is None:
                if len(self.closes) >= n:
                    setattr(self, attr, sum(self.closes[-n:]) / n)
            else:
                k = 2.0 / (n + 1)
                setattr(self, attr, c * k + cur * (1.0 - k))
        if self.ema_s is not None:
            self.ema_s_hist.append(self.ema_s)

    def _confirm_pending(self, batch):
        """Match the order sent last batch against this batch's fills."""
        if self.pending is None:
            return
        cid, tag = self.pending
        self.pending = None
        seq = batch["seq"]
        for fill in batch.get("fills", []):
            if fill.get("client_id") != cid:
                continue
            if fill.get("status") != "filled":
                return                      # rejected: intent dropped
            self.fills += 1
            q = int(fill["qty"])
            price = int(fill["price"])
            if tag == "core":
                self.core = {"q": q, "entry": price, "born": seq, "peak": price}
            elif tag == "hb":
                self.hb = {"q": q, "entry": price, "born": seq}
                self.last_hb_buy = seq
            elif tag == "sellcore":
                self.core = None
                self.core_cool_until = seq + CORE_COOL
            elif tag == "sellhb":
                self.hb = None
            elif tag == "sellall":
                self.core = None
                self.hb = None
                self.core_cool_until = seq + CORE_COOL
            return

    # -- main decision ---------------------------------------------------
    def on_batch(self, state, batch):
        self._confirm_pending(batch)
        seq = batch["seq"]
        bar = None
        for b in batch.get("bars", []):
            if b.get("symbol") == SYMBOL:
                bar = b
        if bar is None:
            return []
        c = int(bar["c"])
        self._update_emas(c)
        if self.ema_f is None:
            return []
        ef = self.ema_f
        es = self.ema_s
        held = state.positions.get(SYMBOL)
        qty = held.qty if held else 0
        cash = state.cash
        equity = state.equity

        hist = self.ema_s_hist
        slope = self.bps(hist[-1], hist[-61]) if len(hist) > 60 else 0.0
        mom60 = self.bps(c, self.closes[-61]) if len(self.closes) > 60 else 0.0
        dip = self.bps(ef, c)
        breakout = len(self.closes) > 91 and c >= max(self.closes[-91:-1])
        trend_up = es is not None and c > es and slope > 0.0 and mom60 >= 0.0

        def sell(q, tag):
            cid = self._cid(tag)
            self.pending = (cid, tag)
            return [{"side": "sell", "client_id": cid, "symbol": SYMBOL,
                     "qty": q, "max_slippage_bps": MAX_SLIP_BPS}]

        def buy(notional, tag):
            cid = self._cid(tag)
            self.pending = (cid, tag)
            return [{"side": "buy", "client_id": cid, "symbol": SYMBOL,
                     "notional_quote_units": notional, "max_slippage_bps": MAX_SLIP_BPS}]

        # exits first
        if self.core is not None and qty > 0:
            if c > self.core["peak"]:
                self.core["peak"] = c
            if (self.bps(self.core["peak"], c) >= CORE_TRAIL_BPS
                    or self.bps(self.core["entry"], c) >= CORE_STOP_BPS
                    or slope < CORE_EXIT_SLOPE):
                return sell(min(self.core["q"], qty), "sellcore")
        if self.hb is not None and qty > 0:
            gain = self.bps(c, self.hb["entry"])
            age = seq - self.hb["born"]
            if ((c >= ef and gain >= REV_MIN_BPS) or gain >= HB_TP_BPS
                    or gain <= -HB_SL_BPS or age >= HB_TTL):
                q = min(self.hb["q"], qty)
                if q < qty and state.value(SYMBOL, q, c) < MIN_NOTIONAL:
                    return sell(qty, "sellall")
                return sell(q, "sellhb")

        if self.pending is not None:
            return []

        # entries
        if self.core is None and seq >= self.core_cool_until and (
                trend_up or (breakout and slope >= -10.0)):
            notional = min(equity * CORE_PCT_NUM // 100, cash)
            if notional >= MIN_NOTIONAL:
                return buy(notional, "core")

        if seq < 240:
            cycle = HB_CYCLE_FAST if self.fills < HB_FILL_TARGET else HB_CYCLE_DONE
        else:
            cycle = HB_CYCLE_SLOW
        since_hb = seq - self.last_hb_buy
        if self.hb is None and since_hb >= cycle:
            if dip >= HB_DIP_BPS or since_hb >= cycle + HB_STARVE:
                size = min(HB_SIZE, cash)
                if size >= MIN_NOTIONAL:
                    return buy(size, "hb")
        return []


def main():
    bot = Bot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
