"""Round 2 jump-aware maker + research overlays (Fodra tilt, MLOFI drift, age hysteresis).

Standalone: official simulator API only. Mechanisms sit behind flags so each can
be ablated: jump classifier / vol-scaled cap, trend+flow side throttle,
spread>=2 inside quoting, touch queue/depth gate.
"""

from __future__ import annotations

import math
from collections import deque

from simulator.models import (
    OrderBookSnapshot,
    OrderRequest,
    OrderStatus,
    OrderType,
    PrivateOrderEvent,
    Side,
    Trade,
)
from simulator.strategy import BaseStrategy

HARD_CAP = 100  # penalty-free inventory; never exceed
USE_JUMP = 0  # logistic jump risk (public-fitted; off: better on all 6 local tapes) -> smaller cap/size
USE_VOL_CAP = 1  # cap = clip(150 / v30, 30, 100)
USE_TREND = 1  # one-sided cap when 10 s trend and 1 s flow agree
USE_IMPROVE = 0  # step inside when spread >= 2
USE_GATE = 0  # touch queue-ahead / thin-book gate
BASE_SIZE = 90  # robust lever on all local tapes (r2_public 59,787 -> 78,588); 120 saturates on r2
Q_AHEAD_MAX = 600
MIN_L1 = 150
TREND_TICKS = 3.0
TREND_CAP = 25
ETA = 0.05  # Fodra-Labadie quadratic inventory penalty; indifference shift = 2*ETA*q ticks
KAPPA = 0.0  # MLOFI drift, ticks per unit of (EMA MLOFI / L1 depth); 0 = off
MU_CLIP = 0.75
ROUND_NEAREST = 1  # 1: shift a quote one tick only once the tilt reaches 0.5 tick; 0: floor/ceil (any tilt moves it)
MIN_AGE_US = 0  # keep a stale-priced quote at least this long (queue priority)
# Defense mode: when a jump episode looks active, cap inventory at DEF_CAP (0 = quote only the
# risk-reducing side) and shrink quote size. Each trigger is off at 0.
DEF_V30 = 3.0  # trailing 30 s RMS of 1 s mid changes >= this (regime)
DEF_SPREAD = 0  # spread >= this ticks (second stage of a jump is under way)
DEF_DEPTH = 0  # touch depth bq+aq < this lots (liquidity vacuum)
DEF_JUMP_TICKS = 3  # a single book update moved the mid >= this ticks ...
DEF_COOL_US = 3_000_000  # ... then stay defensive this long (clustering)
DEF_CHOP = 0.0  # Choppiness Index over 2 s of 100 ms mid samples >= this (flickering book); 0 = off
DEF_CAP = 40
DEF_SIZE = 20
# Optional EMA trend inventory target (symmetric, nothing fitted): when EMA3-EMA30 and EMA30-EMA120
# agree in sign the indifference price aims at +/-TREND_TARGET lots instead of 0. 0 = off.
TREND_TARGET = 0
EMA_S = (3.0, 30.0, 120.0)
# Optional quote ladder: GRID_LEVELS quotes one tick apart per side (1 = single quote, original
# behaviour). LEVEL_SIZE caps each level (0 = BASE_SIZE / DEF_SIZE per level).
GRID_LEVELS = 1
LEVEL_SIZE = 0

Z_B = (-3.949, 0.267, 0.383, -0.652, 0.526)
V5_MU, V5_SD = 1.644, 2.371
V30_MU, V30_SD = 2.040, 2.026
D_MU, D_SD = 7.383, 0.972
S_MU, S_SD = 1.186, 0.550
MLOFI_W = (0.55, 0.30, 0.15)


class Maker(BaseStrategy):
    def __init__(self) -> None:
        super().__init__()
        self.q = 0
        # oid -> (side, price, remaining, accepted, canceling, created_us)
        self.orders: dict[str, tuple[Side, int, int, bool, bool, int]] = {}
        self.flow: deque[tuple[int, int]] = deque()
        self.mids: deque[tuple[int, float]] = deque(maxlen=70)
        self.last_sample = -10**12
        self.v5 = 1.0
        self.v30 = 1.0
        self.trend10 = 0.0
        self.pb: list[tuple[int, int]] = []
        self.pa: list[tuple[int, int]] = []
        self.ema = 0.0
        self.last_mid = 0.0
        self.cool_until = -1
        self.def_ticks = 0
        self.emas: list[float] | None = None
        self.fast_mids: deque[float] = deque(maxlen=21)
        self.last_fast = -10**12
        self.chop = 0.0
        self.target = 0

    # ---- private feed -------------------------------------------------
    def on_private_order_update(self, event: PrivateOrderEvent) -> None:
        info = self.orders.get(event.order_id)
        if info is None:
            if event.filled_quantity:
                raise RuntimeError("Untracked fill")
            return
        side, price, _left, _acc, canceling, created = info
        if event.filled_quantity:
            self.q += event.filled_quantity * (1 if side == Side.BUY else -1)
        if event.status in (OrderStatus.FILLED, OrderStatus.CANCELED, OrderStatus.REJECTED):
            del self.orders[event.order_id]
        elif event.status in (
            OrderStatus.ACCEPTED,
            OrderStatus.PARTIALLY_FILLED,
            OrderStatus.MODIFIED,
        ):
            self.orders[event.order_id] = (side, price, event.remaining_quantity, True, canceling, created)

    # ---- public feed --------------------------------------------------
    def _sample(self, t: int, mid: float) -> None:
        if self.emas is None:
            self.emas = [mid, mid, mid]
        else:
            dt = (t - self.last_sample) / 1e6
            for i, tau in enumerate(EMA_S):
                self.emas[i] += (1.0 - math.exp(-dt / tau)) * (mid - self.emas[i])
        fast, slow = self.emas[0] - self.emas[1], self.emas[1] - self.emas[2]
        self.target = TREND_TARGET if fast > 0 and slow > 0 else -TREND_TARGET if fast < 0 and slow < 0 else 0
        self.last_sample = t
        self.mids.append((t, mid))
        m = self.mids
        if len(m) >= 3:
            d2 = [(m[i][1] - m[i - 1][1]) ** 2 for i in range(1, len(m))]
            n5 = d2[-5:]
            n30 = d2[-30:]
            self.v5 = math.sqrt(sum(n5) / len(n5))
            self.v30 = math.sqrt(sum(n30) / len(n30))
        ref = None
        for ts, pm in reversed(m):
            if ts <= t - 10_000_000:
                ref = pm
                break
        self.trend10 = mid - ref if ref is not None else 0.0

    @staticmethod
    def _levels(book: list, depth: int = 3) -> list[tuple[int, int]]:
        res: list[tuple[int, int]] = []
        for o in book:
            if o.owner != "market":
                continue
            if res and res[-1][0] == o.price:
                res[-1] = (o.price, res[-1][1] + o.quantity)
            else:
                if len(res) == depth:
                    break
                res.append((o.price, o.quantity))
        return res

    def _mlofi_step(self, cb: list[tuple[int, int]], ca: list[tuple[int, int]]) -> float:
        out = 0.0
        if self.pb and self.pa:
            for m in range(min(len(cb), len(ca), len(self.pb), len(self.pa), 3)):
                (bp, bv), (pbp, pbv) = cb[m], self.pb[m]
                (ap, av), (pap, pav) = ca[m], self.pa[m]
                dw = bv if bp > pbp else (bv - pbv if bp == pbp else -pbv)
                dv = -pav if ap > pap else (av - pav if ap == pap else av)
                out += MLOFI_W[m] * (dw - dv)
        self.pb, self.pa = cb, ca
        return out

    def jump_prob(self, l1: int, spread: int) -> float:
        z = (
            Z_B[0]
            + Z_B[1] * (self.v5 - V5_MU) / V5_SD
            + Z_B[2] * (self.v30 - V30_MU) / V30_SD
            + Z_B[3] * (math.log(1.0 + l1) - D_MU) / D_SD
            + Z_B[4] * (spread - S_MU) / S_SD
        )
        if z > 15.0:
            return 1.0
        if z < -15.0:
            return 0.0
        return 1.0 / (1.0 + math.exp(-z))

    def on_order_book_change(self, snapshot: OrderBookSnapshot, trades: list[Trade]) -> None:
        t = snapshot.timestamp_us
        for trade in trades:
            if trade.taker_owner == "market" and trade.maker_owner == "market":
                self.flow.append((t, trade.quantity if trade.book_side == "ask" else -trade.quantity))
        while self.flow and self.flow[0][0] < t - 1_000_000:
            self.flow.popleft()

        bid = ask = None
        bq = aq = 0
        for o in snapshot.bids:
            if o.owner != "market":
                continue
            if bid is None:
                bid = o.price
            if o.price != bid:
                break
            bq += o.quantity
        for o in snapshot.asks:
            if o.owner != "market":
                continue
            if ask is None:
                ask = o.price
            if o.price != ask:
                break
            aq += o.quantity
        if bid is None or ask is None:
            self.update(None, None, 0, 0, 0, t)
            return
        spread = ask - bid
        mid_now = (bid + ask) / 2
        if DEF_JUMP_TICKS and self.last_mid and abs(mid_now - self.last_mid) >= DEF_JUMP_TICKS:
            self.cool_until = t + DEF_COOL_US
        self.last_mid = mid_now
        if DEF_CHOP and t - self.last_fast >= 100_000:
            self.last_fast = t
            fm = self.fast_mids
            fm.append(mid_now)
            if len(fm) == fm.maxlen:
                path = sum(abs(fm[i] - fm[i - 1]) for i in range(1, len(fm)))
                rng = max(fm) - min(fm)
                self.chop = 100.0 * math.log10(path / rng) / math.log10(len(fm) - 1) if rng > 0 else 0.0
        if t - self.last_sample >= 1_000_000:
            self._sample(t, (bid + ask) / 2)

        # capacity per side
        cap = HARD_CAP
        size = BASE_SIZE
        if USE_VOL_CAP:
            cap = int(max(30, min(HARD_CAP, math.floor(150.0 / max(1.0, self.v30)))))
        if USE_JUMP:
            p = self.jump_prob(bq + aq, spread)
            if p >= 0.15:
                cap, size = min(cap, 35), 20
            elif p >= 0.03:
                cap, size = min(cap, 70), 40
        cap_buy = cap_sell = cap
        if USE_TREND:
            flow1 = sum(v for _, v in self.flow)
            if self.trend10 < -TREND_TICKS and flow1 < 0:
                cap_buy = min(cap_buy, TREND_CAP)
            elif self.trend10 > TREND_TICKS and flow1 > 0:
                cap_sell = min(cap_sell, TREND_CAP)

        defense = (
            (DEF_V30 and self.v30 >= DEF_V30)
            or (DEF_SPREAD and spread >= DEF_SPREAD)
            or (DEF_DEPTH and bq + aq < DEF_DEPTH)
            or (DEF_CHOP and self.chop >= DEF_CHOP)
            or t < self.cool_until
        )
        if defense:
            cap_buy = min(cap_buy, DEF_CAP)
            cap_sell = min(cap_sell, DEF_CAP)
            size = min(size, DEF_SIZE)
            self.def_ticks += 1

        # prices: indifference price r = mid + mu - 2*ETA*q, quotes never cross the touch
        mu = 0.0
        if KAPPA:
            self.ema = 0.85 * self.ema + 0.15 * self._mlofi_step(self._levels(snapshot.bids), self._levels(snapshot.asks))
            mu = max(-MU_CLIP, min(MU_CLIP, KAPPA * self.ema / max(1.0, bq + aq)))
        r = (bid + ask) / 2 + mu - 2.0 * ETA * (self.q - self.target)
        e = 0.5 if ROUND_NEAREST else 0.0
        buy: int | None = max(1, min(bid, math.floor(r - 0.5 * spread + e)))
        sell: int | None = max(ask, math.ceil(r + 0.5 * spread - e))
        if USE_IMPROVE and spread >= 3:
            buy, sell = bid + 1, ask - 1
        if USE_GATE:
            if not MIN_L1 <= bq <= Q_AHEAD_MAX:
                buy = None
            if not MIN_L1 <= aq <= Q_AHEAD_MAX:
                sell = None
        self.update(buy, sell, size, cap_buy, cap_sell, t)

    def update(self, buy: int | None, sell: int | None, size: int, cap_buy: int, cap_sell: int, t: int) -> None:
        for side, target, allowed in (
            (Side.BUY, buy, cap_buy - self.q),
            (Side.SELL, sell, cap_sell + self.q),
        ):
            allowed = max(0, allowed)
            if GRID_LEVELS > 1:
                self._grid_side(side, target, allowed, size, t)
                continue
            live = False
            for oid, (s, price, left, accepted, canceling, created) in list(self.orders.items()):
                if s != side:
                    continue
                live = True
                stale = target is not None and price != target and (
                    t - created < MIN_AGE_US and abs(price - target) < 2 and left <= allowed
                )
                if accepted and not canceling and not stale and (
                    target is None or price != target or left > allowed
                ):
                    self.cancel_order(oid)
                    self.orders[oid] = (s, price, left, True, True, created)
            if live or target is None:
                continue
            qty = min(size, allowed)
            if qty < 1:
                continue
            oid = self.send_order(
                OrderRequest(side=side, price=target, quantity=qty, order_type=OrderType.LIMIT)
            )
            self.orders[oid] = (side, target, qty, False, False, t)

    def _grid_side(self, side: Side, target: int | None, allowed: int, size: int, t: int) -> None:
        """Ladder of GRID_LEVELS one-tick-apart quotes from `target` away from the touch.

        Every order on the side (pending, live or cancelling) keeps reserving capacity, so
        inventory + all same-side exposure never exceeds the side cap.
        """
        away = -1 if side == Side.BUY else 1
        prices = [max(1, target + away * k) for k in range(GRID_LEVELS)] if target is not None else []
        mine = [(oid, info) for oid, info in self.orders.items() if info[0] == side]
        active = []
        for oid, (s, price, left, accepted, canceling, created) in mine:
            if canceling:
                continue
            if accepted and price not in prices:
                self.cancel_order(oid)
                self.orders[oid] = (s, price, left, True, True, created)
            else:
                active.append((oid, price, left, accepted))
        # trim exposure from the deepest level when the cap shrank
        cum = 0
        for oid, price, left, accepted in sorted(active, key=lambda x: away * x[1]):
            cum += left
            if cum > allowed and accepted:
                info = self.orders[oid]
                self.cancel_order(oid)
                self.orders[oid] = (info[0], info[1], info[2], True, True, info[5])
        side_orders = [info for info in self.orders.values() if info[0] == side]
        occupied = {info[1] for info in side_orders}
        reserved = sum(info[2] for info in side_orders)
        slots = len(side_orders)
        lvl = min(LEVEL_SIZE, size) if LEVEL_SIZE else size
        for price in prices:
            if price in occupied:
                continue
            qty = min(lvl, allowed - reserved)
            if slots >= GRID_LEVELS or qty < 1:
                break
            oid = self.send_order(
                OrderRequest(side=side, price=price, quantity=qty, order_type=OrderType.LIMIT)
            )
            self.orders[oid] = (side, price, qty, False, False, t)
            reserved += qty
            slots += 1
