"""Build strategies/r3_kuba_hybrid.py: Kuba's alpha follower + r2_gfl maker in ONE BaseStrategy.

The follower trades only while a self-calibrating regime gate says sweeps are followed by continuation
(mean 1 s mid continuation of its own trigger events over the last GATE_N >= GATE_ON; off below GATE_OFF);
otherwise the follower is flat and the maker (shared position budget) works. GATE_ON <= 0 -> follower always on.
"""

import ast
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2]
fol = (root / "strategies" / "r3_kuba_+411k.py").read_text()
mak = (root / "strategies" / "r2_gfl.py").read_text()
marker = "from simulator.strategy import BaseStrategy\n"
fb = fol.split(marker, 1)[1]
mb = mak.split(marker, 1)[1]


def names(src):
    return {t.id for n in ast.parse(src).body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}


clash = names(fb) & names(mb)
assert not clash, clash


def sub(src, old, new, count=1):
    assert old in src, old
    return src.replace(old, new, count)


NL = "\n"


def lines(*ls):
    return NL.join(ls) + NL


fb = sub(fb, "class AlphaFollower(BaseStrategy):", "class _FollowerPart(_Part):")
mb = sub(mb, "class Maker(BaseStrategy):", "class _MakerPart(_Part):")

# ---------------- follower patches
fb = sub(
    fb,
    "        self.fill_stats: dict = {}\n",
    lines(
        "        self.fill_stats: dict = {}",
        "        self.maker = None",
        "        self.active = GATE_ON <= 0",
        "        self.gate_on = False",
        "        self.gate_cand: deque = deque()",
        "        self.gate_cont: deque = deque(maxlen=GATE_N)",
    ),
)
fb = sub(
    fb,
    "        if self.pos + buys > self.L or sells - self.pos > self.L:\n",
    lines(
        "        mq = 0",
        "        mb_ = 0",
        "        ms_ = 0",
        "        if self.maker is not None:",
        "            mq = self.maker.q",
        "            for mi in self.maker.orders.values():",
        "                if mi[0] == Side.BUY:",
        "                    mb_ += mi[2]",
        "                else:",
        "                    ms_ += mi[2]",
        "        if self.pos + mq + mb_ + buys > self.L or sells + ms_ - self.pos - mq > self.L:",
    ),
)
fb = sub(
    fb,
    "        if sig:\n            self._on_signal(t, sig)\n        else:\n",
    lines(
        "        self._gate_update(t, sig)",
        "        if sig:",
        "            if self.active:",
        "                self._on_signal(t, sig)",
        "        else:",
    ),
)
fb = sub(
    fb,
    "    def _scan(self, t: int, bid: int, ask: int, bids, asks) -> None:\n",
    lines(
        "    def _gate_update(self, t: int, sig: int) -> None:",
        "        gc = self.gate_cand",
        "        while gc and gc[0][0] <= t:",
        "            _, s_, m0 = gc.popleft()",
        "            self.gate_cont.append(s_ * (self.mid - m0))",
        "        if sig:",
        "            gc.append((t + GATE_HORIZON_US, sig, self.mid))",
        "        if GATE_ON <= 0:",
        "            return",
        "        n = len(self.gate_cont)",
        "        if n >= GATE_N:",
        "            m = sum(self.gate_cont) / n",
        "            if not self.gate_on and m >= GATE_ON:",
        "                self.gate_on = True",
        "            elif self.gate_on and m < GATE_OFF:",
        "                self.gate_on = False",
        "        if self.active and not self.gate_on:",
        "            self.target = 0",
        "            self.deadline = t",
        "        self.active = self.gate_on",
        "",
        "    def _scan(self, t: int, bid: int, ask: int, bids, asks) -> None:",
    ),
)
fb = (
    "GATE_ON = 1.0  # follower on while the mean 1 s continuation of its last GATE_N triggers >= this (<= 0: always on)\n"
    "GATE_OFF = 0.7  # follower off again below this\n"
    "GATE_N = 40\n"
    "GATE_HORIZON_US = 1_000_000\n" + fb
)

# ---------------- maker patches (shared position budget; maker only reduces while the follower is active)
mb = sub(
    mb,
    "            (Side.BUY, buy, cap_buy - self.q),\n            (Side.SELL, sell, cap_sell + self.q),",
    lines(
        "            (Side.BUY, buy, min(cap_buy - self.q, TOTAL_CAP - self.q - self.f_net(Side.BUY))),",
        "            (Side.SELL, sell, min(cap_sell + self.q, TOTAL_CAP + self.q + self.f_net(Side.SELL))),",
    ).rstrip(NL),
)
mb = sub(
    mb,
    "    def update(self, buy:",
    lines(
        "    def f_net(self, side):",
        "        f = self.follower",
        "        if f is None:",
        "            return 0",
        "        pend_b = sum(o[1] for o in f.orders.values() if o[0] > 0)",
        "        pend_s = sum(o[1] for o in f.orders.values() if o[0] < 0)",
        "        return (f.pos + pend_b) if side == Side.BUY else (f.pos - pend_s)",
        "",
        "    def follower_active(self):",
        "        f = self.follower",
        "        return f is not None and f.active",
        "",
        "    def update(self, buy:",
    ).rstrip(NL),
)
mb = sub(mb, "        if defense:\n            cap_buy = min(cap_buy, DEF_CAP)", "        if defense or self.follower_active():\n            cap_buy = min(cap_buy, DEF_CAP)")
mb = "TOTAL_CAP = 100\n" + mb

header = '''"""Round 3 hybrid: Kuba's alpha follower (regime-gated) + jump-defended passive maker, one BaseStrategy.

Generated by research/robust/build_hybrid.py from strategies/r3_kuba_+411k.py and strategies/r2_gfl.py.
The follower holds +-LOTS in the direction of aggressive sweeps only while its own triggers show 1 s
continuation (regime gate); otherwise it is flat and the maker works under a shared position budget.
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


class _Part:
    def __init__(self) -> None:
        self._host = None

    def send_order(self, order):
        return self._host.send_order(order)

    def cancel_order(self, order_id):
        self._host.cancel_order(order_id)

    def modify_order(self, order_id, new_quantity):
        self._host.modify_order(order_id, new_quantity)

    def now_us(self):
        return self._host.now_us()

'''
footer = '''

class HybridStrategy(BaseStrategy):
    def __init__(self) -> None:
        super().__init__()
        self.follower = _FollowerPart()
        self.maker = _MakerPart()
        self.follower._host = self
        self.maker._host = self
        self.follower.maker = self.maker
        self.maker.follower = self.follower

    def on_order_book_change(self, snapshot: OrderBookSnapshot, trades: list[Trade]) -> None:
        self.follower.on_order_book_change(snapshot, trades)
        self.maker.on_order_book_change(snapshot, trades)

    def on_private_order_update(self, event: PrivateOrderEvent) -> None:
        if event.order_id in self.follower.orders:
            self.follower.on_private_order_update(event)
        elif event.order_id in self.maker.orders:
            self.maker.on_private_order_update(event)
        elif event.filled_quantity:
            # a late event for an order we no longer track must not carry a fill
            raise RuntimeError("Untracked fill")
'''
out = root / (sys.argv[1] if len(sys.argv) > 1 else "strategies/r3_kuba_hybrid.py")
out.write_text(header + fb + NL + mb + footer)
print("wrote", out)
