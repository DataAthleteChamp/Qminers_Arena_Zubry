"""Deep-insert snipe study on an exact replay (market orders only, FIFO matching).

Event: a G insert at distance d >= 10 ticks behind its own side's best (bid below best bid / ask above best ask).
The strategy only sees it when d < 20 (public depth). We act at t + 5 ms on the book after the last event before
that time: hit the stale side (sell into the old bids for a deep bid insert, buy the old asks for a deep ask
insert) and buy/sell back at the opposite touch after hold h (+5 ms latency). Reports per-lot net after crossing,
stale volume available at the action time (old-side volume priced better than the new insert), and how long the
old touch survives.
usage: snipe_replay.py <tape.csv> <out.pkl>
"""

import collections
import csv
import heapq
import sys

import numpy as np
import pandas as pd

tape, out = sys.argv[1], sys.argv[2]
orders = {}
lv = {"A": {}, "B": {}}
lvq = {"A": {}, "B": {}}
ha, hb = [], []


def best(side):
    if side == "A":
        while ha and ha[0] not in lv["A"]:
            heapq.heappop(ha)
        return ha[0] if ha else None
    while hb and -hb[0] not in lv["B"]:
        heapq.heappop(hb)
    return -hb[0] if hb else None


def add(side, p, v):
    d = lv[side]
    if p not in d:
        d[p] = 0
        heapq.heappush(ha, p) if side == "A" else heapq.heappush(hb, -p)
    d[p] += v


def sub(side, p, v):
    d = lv[side]
    d[p] -= v
    if d[p] <= 0:
        del d[p]


TS, BB, AA = [], [], []
ev = []  # (t_us, side, insert price, best before, dist)
with open(tape) as fh:
    r = csv.reader(fh)
    next(r)
    for t, op, oid, side, vol, price, life in r:
        tu = round(float(t) * 1e6)
        if op == "Insert":
            vol = int(vol)
            price = int(price)
            opp = "B" if side == "A" else "A"
            rem = vol
            if life == "G":
                own = best(side)
                if own is not None:
                    dist = (own - price) if side == "B" else (price - own)
                    if dist >= 10:
                        ev.append((tu, side, price, own, dist))
            while rem > 0:
                b = best(opp)
                if b is None:
                    break
                if (side == "A" and price > b) or (side == "B" and price < b):
                    break
                q = lvq[opp][b]
                while rem > 0 and q:
                    o = orders.get(q[0])
                    if o is None:
                        q.popleft()
                        continue
                    take = min(rem, o[2])
                    o[2] -= take
                    rem -= take
                    sub(opp, b, take)
                    if o[2] == 0:
                        del orders[q[0]]
                        q.popleft()
                if not q:
                    del lvq[opp][b]
            if rem > 0 and life == "G":
                orders[oid] = [side, price, rem]
                add(side, price, rem)
                lvq[side].setdefault(price, collections.deque()).append(oid)
        else:
            o = orders.pop(oid, None)
            if o is not None:
                sub(o[0], o[1], o[2])
        b, a = best("B"), best("A")
        TS.append(tu)
        BB.append(np.nan if b is None else b)
        AA.append(np.nan if a is None else a)
TS = np.array(TS)
BB = np.array(BB)
AA = np.array(AA)


def at(tus):
    return np.clip(np.searchsorted(TS, tus, side="left") - 1, 0, len(TS) - 1)


rows = []
for tu, side, price, own, dist in ev:
    ka = at(tu + 5000)
    # for a deep BID insert the fair value fell: sell into the stale bids (at BB), buy back later at AA
    s = -1 if side == "B" else 1
    entry = BB[ka] if s < 0 else AA[ka]
    stale_edge = (entry - price) if s < 0 else (price - entry)  # how far the stale touch still is from the new insert
    row = {"t": tu, "side": side, "dist": dist, "stale_edge": stale_edge}
    for h in (0.02, 0.05, 0.1, 0.3, 1.0, 5.0):
        ke = at(tu + 5000 + int(h * 1e6) + 5000)
        ex = AA[ke] if s < 0 else BB[ke]
        row[f"n{h}"] = s * (ex - entry)
    # how long the stale touch survives: first time the own-side best is within 2 ticks of the insert
    k0 = at(tu)
    lim = min(len(TS) - 1, k0 + 20000)
    if s < 0:
        hit = np.where(BB[k0:lim] <= price + 2)[0]
    else:
        hit = np.where(AA[k0:lim] >= price - 2)[0]
    row["stale_ms"] = (TS[k0 + hit[0]] - tu) / 1000 if len(hit) else np.nan
    rows.append(row)
D = pd.DataFrame(rows)
D.to_pickle(out)
print(f"deep G inserts (dist >= 10): {len(D)}")
for lo, hi in ((10, 14), (15, 19), (20, 39), (40, 9999)):
    g = D[(D.dist >= lo) & (D.dist <= hi)]
    if len(g) == 0:
        continue
    vis = "visible" if hi < 20 else "INVISIBLE"
    h1 = g.t < 3e9
    msg = " ".join(f"{h}s {g[f'n{h}'].mean():+.2f}" for h in (0.02, 0.05, 0.1, 0.3, 1.0, 5.0))
    print(f"dist {lo}-{hi} ({vis}) n={len(g):5d} stale edge at action {g.stale_edge.median():+.1f} | stale touch lives median {g.stale_ms.median():.0f} ms | net/lot {msg} | 0.1 s halves {g[h1]['n0.1'].mean():+.2f}/{g[~h1]['n0.1'].mean():+.2f}")
