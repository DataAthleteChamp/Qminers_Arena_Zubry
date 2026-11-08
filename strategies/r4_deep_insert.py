"""Round 4 deep-insert follower with optional penalty-priced snipe escalation (built from scratch).

Signal (observable live): a NEW market limit order that appears in the public book D_MIN..19 ticks behind
its own side's best (a bid far below the best bid, or an ask far above the best ask). The agent that posts it
already quotes around a new fair value, while the old touch is stale. On an exact replay of round4_public a
deep insert 10-14 ticks behind is followed by +15.6 ticks/lot at 1 s and +30 at 5 s after crossing both ways
(n = 432, both halves positive; round3_public +7.9 / +11.7). Inserts >= 20 ticks behind are invisible
(public depth 20).

Rules:
* deep bid insert -> FV fell -> target -LOTS; deep ask insert -> target +LOTS; hold HOLD_S, extended by a
  same-direction signal, flipped by an opposite one.
* optional snipe escalation (SNIPE_LOTS > LOTS): an insert >= SNIPE_MIN ticks behind raises the target to
  SNIPE_LOTS for SNIPE_US, hitting the stale side down/up to the insert price + SNIPE_EDGE. The penalty is
  flat (10,000 per second while |position| > 100), so a short, large edge can pay for it. Escalation is earned:
  it starts only after EARN_N observed snipe candidates averaged >= EARN_MIN ticks 100 ms later.
* IOC only; position plus in-flight orders never exceed HARD_CAP (exchange rejects beyond 1000).
"""

from __future__ import annotations

from collections import deque

from simulator.models import OrderRequest, OrderStatus, OrderType, Side
from simulator.strategy import BaseStrategy

LOTS = 100
D_MIN = 9  # ticks behind own best (visible up to 19). r4: 7 +93k, 8 +449k, 9 +348k, 10 +237k; 6 loses (normal quotes)
HOLD_S = 5.0
ENTRY_SLIP = 2  # IOC limit beyond the touch when entering / flipping
EXIT_SLIP = 5  # IOC limit beyond the touch when reducing
SNIPE_LOTS = 0  # > LOTS enables escalation (0 = off)
SNIPE_MIN = 15
SNIPE_US = 200_000
SNIPE_EDGE = 2  # snipe IOC limit: insert price +- this
EARN_N = 2  # observed snipe candidates required before escalating (0 = escalate at once)
EARN_MIN = 8.0  # mean ticks per lot 100 ms after a candidate (stale touch vs later mid)
LADDER_FILTER = True  # skip ladder-bot rungs: a same-side insert exactly 2000 us after one on an adjacent price
HARD_CAP = 950  # |position + in-flight| ceiling (exchange hard limit 1000)


class DeepInsertStrategy(BaseStrategy):
    def __init__(self) -> None:
        super().__init__()
        self.pos = 0
        self.orders: dict[str, list] = {}  # oid -> [sign, remaining]
        self.target = 0
        self.deadline = 0
        self.snipe_until = 0
        self.snipe_px = 0
        self.max_id = 0
        self.nb = 0
        self.na = 0
        self.earn: list[float] = []
        self.earn_q: deque = deque()  # (due_us, sign, ref_price)
        self.n_deep = 0
        self.n_snipe = 0
        self.warm = False
        self.last_new = {-1: (0, 0), 1: (0, 0)}  # side -> (t_us, price) of the latest new visible insert
        self.n_rung = 0

    # ---------------- private feed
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

    # ---------------- public feed
    def on_order_book_change(self, snapshot, trades) -> None:
        t = snapshot.timestamp_us
        bids, asks = snapshot.bids, snapshot.asks
        bid = next((o.price for o in bids if o.owner == "market"), 0)
        ask = next((o.price for o in asks if o.owner == "market"), 0)
        new = []
        mx = self.max_id
        if len(bids) > self.nb:
            for o in bids:
                if o.owner == "market":
                    i = int(o.order_id)
                    if i > mx:
                        new.append((-1, bid - o.price, o.price, i))
        if len(asks) > self.na:
            for o in asks:
                if o.owner == "market":
                    i = int(o.order_id)
                    if i > mx:
                        new.append((1, o.price - ask, o.price, i))
        self.nb, self.na = len(bids), len(asks)
        for _, _, _, i in new:
            if i > self.max_id:
                self.max_id = i
        if not self.warm:  # the first snapshot's orders are not new inserts
            self.warm = True
            return
        if bid <= 0 or ask <= 0:
            return
        mid = 0.5 * (bid + ask)
        q = self.earn_q
        while q and q[0][0] <= t:
            _, s_, ref = q.popleft()
            self.earn.append(s_ * (mid - ref))
        for s, dist, px, _ in new:
            lt, lp = self.last_new[s]
            rung = t - lt == 2000 and abs(px - lp) == 1
            self.last_new[s] = (t, px)
            if rung and LADDER_FILTER:
                self.n_rung += 1
                continue
            if dist >= D_MIN:
                self._signal(t, s, dist, px, bid, ask)
        # snipe window over -> back to the normal size in the same direction
        if self.snipe_until and t >= self.snipe_until:
            self.snipe_until = 0
            if self.target > LOTS:
                self.target = LOTS
            elif self.target < -LOTS:
                self.target = -LOTS
        if self.target and t >= self.deadline:
            self.target = 0
        if self.target != self.pos:
            self._reconcile(bid, ask)

    def _signal(self, t: int, s: int, dist: int, px: int, bid: int, ask: int) -> None:
        self.n_deep += 1
        cur = 1 if self.target > 0 else (-1 if self.target < 0 else 0)
        if cur == s:
            self.deadline = max(self.deadline, t + int(HOLD_S * 1e6))
        else:
            self.target = s * LOTS
            self.deadline = t + int(HOLD_S * 1e6)
        if dist >= SNIPE_MIN:
            ref = ask if s > 0 else bid  # the stale touch we would hit
            self.earn_q.append((t + 100_000, s, ref))
            if SNIPE_LOTS > LOTS:
                ok = len(self.earn) >= EARN_N and (EARN_N == 0 or sum(self.earn[-EARN_N:]) / EARN_N >= EARN_MIN)
                if ok:
                    self.n_snipe += 1
                    self.target = s * SNIPE_LOTS
                    self.snipe_until = t + SNIPE_US
                    self.snipe_px = px

    def _reconcile(self, bid: int, ask: int) -> None:
        if self.orders:
            return  # one IOC in flight at a time
        want = self.target - self.pos
        s = 1 if want > 0 else -1
        qty = abs(want)
        # hard ceiling on |position + in-flight|
        room = HARD_CAP - s * self.pos
        qty = min(qty, room)
        if qty <= 0:
            return
        reducing = abs(self.target) < abs(self.pos) and (self.target == 0 or (self.target > 0) == (self.pos > 0))
        if self.snipe_until and abs(self.target) > LOTS:
            # escalate into the stale side, but never past the new insert price
            limit = (self.snipe_px - SNIPE_EDGE) if s > 0 else (self.snipe_px + SNIPE_EDGE)
        elif reducing:
            limit = ask + EXIT_SLIP if s > 0 else bid - EXIT_SLIP
        else:
            limit = ask + ENTRY_SLIP if s > 0 else bid - ENTRY_SLIP
        if limit <= 0:
            return
        oid = self.send_order(
            OrderRequest(
                side=Side.BUY if s > 0 else Side.SELL,
                price=int(limit),
                quantity=int(qty),
                order_type=OrderType.IOC,
            )
        )
        self.orders[oid] = [s, qty]
