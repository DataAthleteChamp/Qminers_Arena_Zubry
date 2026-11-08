"""Event-level causal replay for jump anatomy (official matching semantics, market flow only).

Records, for EVERY tape row, the book state after the row: best bid/ask, L1/L2 qty per side,
number of levels per side, plus the row kind (0 G insert, 1 F insert, 2 cancel), side, traded qty,
levels depleted, and the F limit distance through the opposite best.

Usage: uv run python research/round3/eda/jump_events.py <tape.csv> <out.npz>
"""

from __future__ import annotations

import csv
import heapq
import sys
from collections import deque

import numpy as np


def main(path: str, out: str) -> None:
    q = {0: {}, 1: {}}
    lv = {0: {}, 1: {}}
    heap = {0: [], 1: []}
    orders: dict[str, list] = {}

    def best(s):
        h, d = heap[s], lv[s]
        while h:
            p = -h[0] if s == 0 else h[0]
            if d.get(p, 0) > 0:
                return p
            heapq.heappop(h)
        return None

    def second(s, bp):
        if bp is None:
            return 0, 0
        d = lv[s]
        step = -1 if s == 0 else 1
        p = bp + step
        for k in range(1, 200):
            v = d.get(p, 0)
            if v > 0:
                return v, k
            p += step
        return 0, 0

    cols = {k: [] for k in ("t", "bb", "ba", "vb1", "va1", "vb2", "va2", "gb", "ga", "nb", "na", "kind", "side", "traded", "dep", "thr", "vol")}
    with open(path, newline="") as fh:
        rd = csv.reader(fh)
        hdr = next(rd)
        ci = {n: i for i, n in enumerate(hdr)}
        it, io, ii, isd, iv, ip, il = (ci[k] for k in ("Time", "Operation", "OrderId", "Side", "Volume", "Price", "Lifespan"))
        for row in rd:
            t = int(round(float(row[it]) * 1_000_000))
            traded = dep = thr = 0
            vol = 0
            if row[io] == "Insert":
                s = 0 if row[isd] == "B" else 1
                vol = int(row[iv])
                px = int(row[ip])
                life = row[il]
                kind = 1 if life == "F" else 0
                o = 1 - s
                ob = best(o)
                if ob is not None:
                    thr = (px - ob) if s == 0 else (ob - px)
                rem = vol
                while rem > 0:
                    bp = best(o)
                    if bp is None or (s == 0 and px < bp) or (s == 1 and px > bp):
                        break
                    dq = q[o][bp]
                    while rem > 0 and dq:
                        mo = orders[dq[0]]
                        tr = min(rem, mo[2])
                        rem -= tr
                        mo[2] -= tr
                        lv[o][bp] -= tr
                        if mo[2] == 0:
                            del orders[dq.popleft()]
                    if lv[o][bp] <= 0:
                        dep += 1
                        lv[o].pop(bp, None)
                        q[o].pop(bp, None)
                traded = vol - rem
                if kind == 0 and rem > 0:
                    orders[row[ii]] = [s, px, rem]
                    if px not in q[s]:
                        q[s][px] = deque()
                        lv[s][px] = 0
                        heapq.heappush(heap[s], -px if s == 0 else px)
                    q[s][px].append(row[ii])
                    lv[s][px] += rem
            else:
                kind = 2
                mo = orders.pop(row[ii], None)
                s = -1
                if mo is not None:
                    s, p = mo[0], mo[1]
                    vol = mo[2]
                    lv[s][p] -= mo[2]
                    try:
                        q[s][p].remove(row[ii])
                    except ValueError:
                        pass
                    if lv[s][p] <= 0:
                        lv[s].pop(p, None)
                        q[s].pop(p, None)
            bb, ba = best(0), best(1)
            vb2, gb = second(0, bb)
            va2, ga = second(1, ba)
            c = cols
            c["t"].append(t); c["bb"].append(bb or -1); c["ba"].append(ba or -1)
            c["vb1"].append(lv[0].get(bb, 0) if bb else 0); c["va1"].append(lv[1].get(ba, 0) if ba else 0)
            c["vb2"].append(vb2); c["va2"].append(va2); c["gb"].append(gb); c["ga"].append(ga)
            c["nb"].append(len(lv[0])); c["na"].append(len(lv[1]))
            c["kind"].append(kind); c["side"].append(s); c["traded"].append(traded); c["dep"].append(dep)
            c["thr"].append(thr); c["vol"].append(vol)
    np.savez_compressed(out, **{k: np.array(v, np.int64) for k, v in cols.items()})
    print("rows", len(cols["t"]))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
