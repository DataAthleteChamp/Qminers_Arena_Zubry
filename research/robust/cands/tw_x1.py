"""Round 4 TWAP-160 rider (standalone).

A market agent sends aggressive orders of exactly 160 lots every 500.000 ms (92.9% of its inter-arrivals are
500 ms to the microsecond, 96.6% keep the direction) in programs of up to ~58 orders. On round4_public the mid
drifts +13.2 ticks (median +11.5) in its direction from 5 ms after its first order to 1 s after its last
(40 programs with >= 5 orders). A passive counterparty gains only for ~0.5 s (+0.32 at 100 ms, -1.75 at 5 s),
so we ride the program instead of standing in front of it.

Rules (all observable from the trades of one callback):
* a TWAP print = one market taker order whose fills in a callback sum to exactly TWAP_LOTS.
* program = consecutive prints 500 ms +- CLOCK_TOL_US apart in the same direction; from the START_N-th print the
  target is +-LOTS (IOC at touch + ENTRY_SLIP).
* the program has ended when no print arrived by the expected time + GRACE_US; we then hold EXTRA_HOLD_US and exit
  (IOC at touch -+ EXIT_SLIP). A print in the opposite direction ends the program at once.
"""

from __future__ import annotations

from simulator.models import OrderRequest, OrderStatus, OrderType, Side
from simulator.strategy import BaseStrategy

LOTS = 100
TWAP_LOTS = 160
PERIOD_US = 500_000
CLOCK_TOL_US = 1_000
START_N = 2
GRACE_US = 20_000
EXTRA_HOLD_US = 1_000_000
ENTRY_SLIP = 2
EXIT_SLIP = 3


class TwapRider(BaseStrategy):
    def __init__(self) -> None:
        super().__init__()
        self.pos = 0
        self.orders: dict[str, list] = {}  # oid -> [sign, remaining]
        self.target = 0
        self.exit_at = 0
        self.last_t = -(10**12)
        self.last_s = 0
        self.count = 0
        self.n_prints = 0
        self.n_programs = 0

    def on_private_order_update(self, event) -> None:
        o = self.orders.get(event.order_id)
        if o is None:
            if event.filled_quantity:
                raise RuntimeError("Untracked fill")
            return
        q = event.filled_quantity
        if q:
            self.pos += o[0] * q
            o[1] -= q
        if event.status in (OrderStatus.FILLED, OrderStatus.CANCELED, OrderStatus.REJECTED) or o[1] <= 0:
            del self.orders[event.order_id]

    def on_order_book_change(self, snapshot, trades) -> None:
        t = snapshot.timestamp_us
        if trades:
            fills: dict[str, list] = {}
            for tr in trades:
                if tr.taker_owner != "market" or tr.maker_owner != "market":
                    continue
                f = fills.setdefault(tr.taker_order_id, [0, 1 if tr.book_side == "ask" else -1])
                f[0] += tr.quantity
            for qty, s in fills.values():
                if qty == TWAP_LOTS:
                    self._print(t, s)
        if self.count >= START_N and t > self.last_t + PERIOD_US + GRACE_US:
            # the clock skipped a beat: the program is over
            self.count = 0
            self.exit_at = t + EXTRA_HOLD_US
        if self.target and self.count < START_N and t >= self.exit_at:
            self.target = 0
        if self.target != self.pos:
            bid = next((o.price for o in snapshot.bids if o.owner == "market"), 0)
            ask = next((o.price for o in snapshot.asks if o.owner == "market"), 0)
            if bid > 0 and ask > 0:
                self._reconcile(bid, ask)

    def _print(self, t: int, s: int) -> None:
        self.n_prints += 1
        on_clock = abs(t - self.last_t - PERIOD_US) <= CLOCK_TOL_US
        if on_clock and s == self.last_s:
            self.count += 1
        else:
            if self.count >= START_N and s != self.last_s:
                self.exit_at = t  # opposite print: leave now
            self.count = 1
        self.last_t = t
        self.last_s = s
        if self.count == START_N:
            self.n_programs += 1
        if self.count >= START_N:
            self.target = s * LOTS

    def _reconcile(self, bid: int, ask: int) -> None:
        if self.orders:
            return
        want = self.target - self.pos
        s = 1 if want > 0 else -1
        reducing = abs(self.target) < abs(self.pos)
        slip = EXIT_SLIP if reducing else ENTRY_SLIP
        limit = ask + slip if s > 0 else bid - slip
        if limit <= 0:
            return
        oid = self.send_order(
            OrderRequest(side=Side.BUY if s > 0 else Side.SELL, price=int(limit), quantity=abs(want), order_type=OrderType.IOC)
        )
        self.orders[oid] = [s, abs(want)]
