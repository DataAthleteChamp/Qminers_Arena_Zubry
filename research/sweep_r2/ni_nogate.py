"""Round 2 jump-aware maker (blueprint implementation).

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
USE_JUMP = 1  # logistic jump risk -> smaller cap/size
USE_VOL_CAP = 1  # cap = clip(150 / v30, 30, 100)
USE_TREND = 1  # one-sided cap when 10 s trend and 1 s flow agree
USE_IMPROVE = 0  # step inside when spread >= 2
USE_GATE = 0  # touch queue-ahead / thin-book gate
BASE_SIZE = 60
Q_AHEAD_MAX = 600
MIN_L1 = 150
TREND_TICKS = 3.0
TREND_CAP = 25

Z_B = (-3.949, 0.267, 0.383, -0.652, 0.526)
V5_MU, V5_SD = 1.644, 2.371
V30_MU, V30_SD = 2.040, 2.026
D_MU, D_SD = 7.383, 0.972
S_MU, S_SD = 1.186, 0.550


class Maker(BaseStrategy):
    def __init__(self) -> None:
        super().__init__()
        self.q = 0
        # oid -> (side, price, remaining, accepted, canceling)
        self.orders: dict[str, tuple[Side, int, int, bool, bool]] = {}
        self.flow: deque[tuple[int, int]] = deque()
        self.mids: deque[tuple[int, float]] = deque(maxlen=70)
        self.last_sample = -10**12
        self.v5 = 1.0
        self.v30 = 1.0
        self.trend10 = 0.0

    # ---- private feed -------------------------------------------------
    def on_private_order_update(self, event: PrivateOrderEvent) -> None:
        info = self.orders.get(event.order_id)
        if info is None:
            if event.filled_quantity:
                raise RuntimeError("Untracked fill")
            return
        side, price, _left, _acc, canceling = info
        if event.filled_quantity:
            self.q += event.filled_quantity * (1 if side == Side.BUY else -1)
        if event.status in (OrderStatus.FILLED, OrderStatus.CANCELED, OrderStatus.REJECTED):
            del self.orders[event.order_id]
        elif event.status in (
            OrderStatus.ACCEPTED,
            OrderStatus.PARTIALLY_FILLED,
            OrderStatus.MODIFIED,
        ):
            self.orders[event.order_id] = (side, price, event.remaining_quantity, True, canceling)

    # ---- public feed --------------------------------------------------
    def _sample(self, t: int, mid: float) -> None:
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
            self.update(None, None, 0, 0, 0)
            return
        spread = ask - bid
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

        # prices
        buy: int | None = None
        sell: int | None = None
        if USE_IMPROVE and spread >= 3:
            buy, sell = bid + 1, ask - 1
        else:
            if USE_IMPROVE and spread == 2:
                if self.q > 0:
                    sell = ask - 1
                elif self.q < 0:
                    buy = bid + 1
            if buy is None and (not USE_GATE or MIN_L1 <= bq <= Q_AHEAD_MAX):
                buy = bid
            if sell is None and (not USE_GATE or MIN_L1 <= aq <= Q_AHEAD_MAX):
                sell = ask
        self.update(buy, sell, size, cap_buy, cap_sell)

    def update(self, buy: int | None, sell: int | None, size: int, cap_buy: int, cap_sell: int) -> None:
        for side, target, allowed in (
            (Side.BUY, buy, cap_buy - self.q),
            (Side.SELL, sell, cap_sell + self.q),
        ):
            allowed = max(0, allowed)
            live = False
            for oid, (s, price, left, accepted, canceling) in list(self.orders.items()):
                if s != side:
                    continue
                live = True
                if accepted and not canceling and (target is None or price != target or left > allowed):
                    self.cancel_order(oid)
                    self.orders[oid] = (s, price, left, True, True)
            if live or target is None:
                continue
            qty = min(size, allowed)
            if qty < 1:
                continue
            oid = self.send_order(
                OrderRequest(side=side, price=target, quantity=qty, order_type=OrderType.LIMIT)
            )
            self.orders[oid] = (side, target, qty, False, False)
