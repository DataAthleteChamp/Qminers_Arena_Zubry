"""Round 3 sweep-follow taker (standalone, IOC only).

Signal (observable live): a market F order whose trades in one callback reach DEPTH_THR ticks past
the previous opposite best (or DEPTH_THR2 ticks with at least FILLED_MIN lots executed). On
round3_public such sweeps are followed by continuation large enough to pay the spread both ways
(own event-level replay: depth >= 3 -> +1.9 ticks/lot at 1 s, +2.7 at 2 s; depth >= 2 with
>= 300 lots -> +1.6 / +1.9; both halves positive). The limit price of other traders' F orders
is NOT visible, only their trades.

Execution: IOC in the sweep direction with limit = touch + ENTRY_SLIP; each filled lot is closed
by an opposite IOC HOLD_US later (limit = touch -/+ EXIT_SLIP, retried until done). Inventory
plus all pending same-side IOC quantity never exceeds CAP.
"""

from __future__ import annotations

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

CAP = 100
SIZE = 100  # r3_public: 20 -> 31,126; 50 -> 71,733; 100 -> 84,208 (hold 2 s)
DEPTH_THR = 3  # sweep depth (ticks past previous opposite best) that triggers alone
DEPTH_THR2 = 2  # ... or this depth together with FILLED_MIN executed lots
FILLED_MIN = 300
SPREAD_MAX = 0  # require previous spread <= this (0 = no condition)
HOLD_US = 3_000_000  # 3 s with size 100: 95,120
ENTRY_SLIP = 1
EXIT_SLIP = 3
COOLDOWN_US = 100_000  # minimum time between entries in the same direction


class SweepTaker(BaseStrategy):
    def __init__(self) -> None:
        super().__init__()
        self.q = 0
        self.pending: dict[str, tuple[Side, int, str]] = {}  # oid -> (side, remaining, kind entry/exit)
        self.exits: deque[list] = deque()  # [due_us, side_to_close_with, qty]
        self.prev_bid: int | None = None
        self.prev_ask: int | None = None
        self.last_entry = {1: -10**12, -1: -10**12}
        self.n_signals = 0

    def _pending_qty(self, side: Side) -> int:
        return sum(r for s, r, _ in self.pending.values() if s == side)

    def on_private_order_update(self, event: PrivateOrderEvent) -> None:
        info = self.pending.get(event.order_id)
        if info is None:
            if event.filled_quantity:
                raise RuntimeError("Untracked fill")
            return
        side, rem, kind = info
        if event.filled_quantity:
            f = event.filled_quantity
            self.q += f if side == Side.BUY else -f
            rem -= f
            if kind == "entry":
                close = Side.SELL if side == Side.BUY else Side.BUY
                self.exits.append([event.timestamp_us + HOLD_US, close, f])
        if event.status in (OrderStatus.FILLED, OrderStatus.CANCELED, OrderStatus.REJECTED) or rem <= 0:
            if kind == "exit" and rem > 0:
                # unfilled part of an exit: retry soon
                self.exits.appendleft([event.timestamp_us, side, rem])
            del self.pending[event.order_id]
        else:
            self.pending[event.order_id] = (side, rem, kind)

    def _send(self, side: Side, price: int, qty: int, kind: str) -> None:
        oid = self.send_order(OrderRequest(side=side, price=max(1, price), quantity=qty, order_type=OrderType.IOC))
        self.pending[oid] = (side, qty, kind)

    def on_order_book_change(self, snapshot: OrderBookSnapshot, trades: list[Trade]) -> None:
        t = snapshot.timestamp_us
        bid = next((o.price for o in snapshot.bids if o.owner == "market"), None)
        ask = next((o.price for o in snapshot.asks if o.owner == "market"), None)
        pb, pa = self.prev_bid, self.prev_ask
        # --- signal from market-vs-market trades of this event ---
        if trades and pb is not None and pa is not None:
            agg: dict[str, list[int]] = {}
            for tr in trades:
                if tr.taker_owner != "market" or tr.maker_owner != "market":
                    continue
                a = agg.setdefault(tr.taker_order_id, [0, 0, 0])  # dir, deepest depth, filled
                d = 1 if tr.book_side == "ask" else -1
                depth = (tr.price - pa) if d > 0 else (pb - tr.price)
                a[0] = d
                a[1] = max(a[1], depth)
                a[2] += tr.quantity
            for d, depth, filled in agg.values():
                if not (depth >= DEPTH_THR or (depth >= DEPTH_THR2 and filled >= FILLED_MIN)):
                    continue
                if SPREAD_MAX and pa - pb > SPREAD_MAX:
                    continue
                if bid is None or ask is None or t - self.last_entry[d] < COOLDOWN_US:
                    continue
                self.n_signals += 1
                side = Side.BUY if d > 0 else Side.SELL
                room = (CAP - self.q - self._pending_qty(Side.BUY)) if d > 0 else (CAP + self.q - self._pending_qty(Side.SELL))
                qty = min(SIZE, room)
                if qty >= 1:
                    self._send(side, ask + ENTRY_SLIP if d > 0 else bid - ENTRY_SLIP, qty, "entry")
                    self.last_entry[d] = t
        # --- exits ---
        if bid is not None and ask is not None:
            while self.exits and self.exits[0][0] <= t:
                _, side, qty = self.exits.popleft()
                # never close more than the open position in that direction
                avail = self.q if side == Side.SELL else -self.q
                avail -= self._pending_qty(side)
                qty = min(qty, max(0, avail))
                if qty >= 1:
                    self._send(side, bid - EXIT_SLIP if side == Side.SELL else ask + EXIT_SLIP, qty, "exit")
        if bid is not None:
            self.prev_bid = bid
        if ask is not None:
            self.prev_ask = ask
