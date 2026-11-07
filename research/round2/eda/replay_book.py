"""Causal LOB replay of a tape with the official engine's matching semantics.

Mirrors simulator._process_market_event / _execute_taker for market-only flow:
every Insert first crosses (price-time FIFO, fill at resting price), a G remainder
rests, an F remainder dies; Cancel removes the remaining quantity (no-op if the
order was already filled). No strategy orders. Output is a compressed .npz with:

- 5 ms grid snapshots (state after all events with time <= grid point),
- one row per aggressive insert (F or crossing G),
- one row per maker-side trade,
- order lifecycles (cancel / full-fill times),
- best-level episodes (how long a best price survives and why it ended).

Usage: uv run python research/round2/eda/replay_book.py <tape.csv> <out.npz>
"""

from __future__ import annotations

import csv
import heapq
import sys
from collections import deque

import numpy as np

GRID_US = 5_000
NLEV = 5
SCAN_TICKS = 60


def main(path: str, out: str) -> None:
    # per side: price -> deque[oid]; level qty; heaps (lazy)
    q = {0: {}, 1: {}}  # 0 = bid, 1 = ask
    lv = {0: {}, 1: {}}
    heap = {0: [], 1: []}  # bid heap stores -price
    orders: dict[str, list] = {}  # oid -> [side, price, remaining, t_ins, touch_flag]

    def best(s: int):
        h = heap[s]
        d = lv[s]
        while h:
            p = -h[0] if s == 0 else h[0]
            if d.get(p, 0) > 0:
                return p
            heapq.heappop(h)
        return None

    def levels(s: int, bp):
        out_ = [0] * NLEV
        if bp is None:
            return out_
        d = lv[s]
        step = -1 if s == 0 else 1
        k = 0
        p = bp
        for _ in range(SCAN_TICKS):
            v = d.get(p, 0)
            if v > 0:
                out_[k] = v
                k += 1
                if k == NLEV:
                    break
            p += step
        return out_

    # outputs
    g_t, g_bb, g_ba = [], [], []
    g_vb = [[] for _ in range(NLEV)]
    g_va = [[] for _ in range(NLEV)]
    g_ofi, g_sav, g_nev, g_nb, g_na = [], [], [], [], []

    ag = {k: [] for k in ("t", "dir", "vol", "traded", "nlev", "bb", "ba", "vopp1", "life", "px", "depleted")}
    mk = {k: [] for k in ("t", "side", "px", "qty", "cleared", "taker_life")}
    lc_t_ins, lc_t_end, lc_kind, lc_touch, lc_side, lc_vol = [], [], [], [], [], []
    ep = {s: [] for s in (0, 1)}  # (start, end, start_kind, end_kind, price)

    cum_ofi = 0.0
    cum_sav = 0  # cumulative signed aggressive traded volume
    nev = 0
    nins_b = nins_a = 0
    next_grid = GRID_US
    prev_bb = prev_ba = None
    prev_vb = prev_va = 0
    ep_start = {0: None, 1: None}
    ep_kind = {0: "init", 1: "init"}
    cancels_missing = 0

    def snapshot(gt):
        bb = best(0)
        ba = best(1)
        g_t.append(gt)
        g_bb.append(bb if bb is not None else -1)
        g_ba.append(ba if ba is not None else -1)
        vb = levels(0, bb)
        va = levels(1, ba)
        for i in range(NLEV):
            g_vb[i].append(vb[i])
            g_va[i].append(va[i])
        g_ofi.append(cum_ofi)
        g_sav.append(cum_sav)
        g_nev.append(nev)
        g_nb.append(len(lv[0]))
        g_na.append(len(lv[1]))

    def remove_level_if_empty(s, p):
        if lv[s].get(p, 0) <= 0:
            lv[s].pop(p, None)
            q[s].pop(p, None)

    with open(path, newline="") as fh:
        rd = csv.reader(fh)
        hdr = next(rd)
        ci = {n: i for i, n in enumerate(hdr)}
        it, io, ii, isd, iv, ip, il = (ci[k] for k in ("Time", "Operation", "OrderId", "Side", "Volume", "Price", "Lifespan"))
        for row in rd:
            t = int(round(float(row[it]) * 1_000_000))
            while next_grid < t:
                snapshot(next_grid)
                next_grid += GRID_US
            nev += 1
            op = row[io]
            oid = row[ii]
            cause = None
            if op == "Insert":
                s = 0 if row[isd] == "B" else 1
                vol = int(row[iv])
                px = int(row[ip])
                life = row[il]
                o = 1 - s
                bb0, ba0 = best(0), best(1)
                _ob = ba0 if s == 0 else bb0
                vopp_pre = lv[o].get(_ob, 0) if _ob is not None else 0
                remaining = vol
                nlev = 0
                last_lvl = None
                depleted = 0
                while remaining > 0:
                    bp = best(o)
                    if bp is None:
                        break
                    if (s == 0 and px < bp) or (s == 1 and px > bp):
                        break
                    if bp != last_lvl:
                        nlev += 1
                        last_lvl = bp
                    dq = q[o][bp]
                    while remaining > 0 and dq:
                        moid = dq[0]
                        mo = orders[moid]
                        tr = min(remaining, mo[2])
                        remaining -= tr
                        mo[2] -= tr
                        lv[o][bp] -= tr
                        cleared = 1 if lv[o][bp] == 0 else 0
                        mk["t"].append(t)
                        mk["side"].append(o)
                        mk["px"].append(bp)
                        mk["qty"].append(tr)
                        mk["cleared"].append(cleared)
                        mk["taker_life"].append(1 if life == "F" else 0)
                        if mo[2] == 0:
                            dq.popleft()
                            del orders[moid]
                            lc_t_ins.append(mo[3])
                            lc_t_end.append(t)
                            lc_kind.append(1)  # filled
                            lc_touch.append(mo[4])
                            lc_side.append(mo[0])
                            lc_vol.append(mo[5])
                    if lv[o].get(bp, 0) <= 0:
                        depleted += 1
                        remove_level_if_empty(o, bp)
                traded = vol - remaining
                if traded > 0:
                    cum_sav += traded if s == 0 else -traded
                    ag["t"].append(t)
                    ag["dir"].append(1 if s == 0 else -1)
                    ag["vol"].append(vol)
                    ag["traded"].append(traded)
                    ag["nlev"].append(nlev)
                    ag["bb"].append(bb0 if bb0 is not None else -1)
                    ag["ba"].append(ba0 if ba0 is not None else -1)
                    ag["vopp1"].append(vopp_pre)
                    ag["life"].append(1 if life == "F" else 0)
                    ag["px"].append(px)
                    ag["depleted"].append(depleted)
                    cause = "trade"
                elif life == "F":
                    # unfilled F: record with traded 0 for completeness
                    ag["t"].append(t)
                    ag["dir"].append(1 if s == 0 else -1)
                    ag["vol"].append(vol)
                    ag["traded"].append(0)
                    ag["nlev"].append(0)
                    ag["bb"].append(bb0 if bb0 is not None else -1)
                    ag["ba"].append(ba0 if ba0 is not None else -1)
                    ag["vopp1"].append(vopp_pre)
                    ag["life"].append(1)
                    ag["px"].append(px)
                    ag["depleted"].append(0)
                if life == "G" and remaining > 0:
                    cur_best = best(s)
                    touch = 1 if (cur_best is None or (s == 0 and px >= cur_best) or (s == 1 and px <= cur_best)) else 0
                    orders[oid] = [s, px, remaining, t, touch, remaining]
                    if px not in q[s]:
                        q[s][px] = deque()
                        lv[s][px] = 0
                        heapq.heappush(heap[s], -px if s == 0 else px)
                    q[s][px].append(oid)
                    lv[s][px] += remaining
                    if s == 0:
                        nins_b += 1
                    else:
                        nins_a += 1
                    if cause is None:
                        cause = "insert"
            else:  # Cancel
                mo = orders.pop(oid, None)
                if mo is None:
                    cancels_missing += 1
                else:
                    s, p = mo[0], mo[1]
                    lv[s][p] -= mo[2]
                    try:
                        q[s][p].remove(oid)
                    except ValueError:
                        pass
                    remove_level_if_empty(s, p)
                    lc_t_ins.append(mo[3])
                    lc_t_end.append(t)
                    lc_kind.append(0)  # cancelled
                    lc_touch.append(mo[4])
                    lc_side.append(s)
                    lc_vol.append(mo[5])
                    cause = "cancel"

            # OFI (Cont-Kukanov-Stoikov) on L1 and best-level episodes
            bb, ba = best(0), best(1)
            vb = lv[0].get(bb, 0) if bb is not None else 0
            va = lv[1].get(ba, 0) if ba is not None else 0
            if prev_bb is not None and prev_ba is not None and bb is not None and ba is not None:
                e = 0
                if bb >= prev_bb:
                    e += vb
                if bb <= prev_bb:
                    e -= prev_vb
                if ba <= prev_ba:
                    e -= va
                if ba >= prev_ba:
                    e += prev_va
                cum_ofi += e
            for s_, newp, oldp in ((0, bb, prev_bb), (1, ba, prev_ba)):
                if newp != oldp:
                    if ep_start[s_] is not None and oldp is not None:
                        if newp is None:
                            end_kind = "empty"
                        elif (s_ == 0 and newp > oldp) or (s_ == 1 and newp < oldp):
                            end_kind = "improved"
                        else:
                            end_kind = cause or "?"
                        ep[s_].append((ep_start[s_], t, ep_kind[s_], end_kind, oldp))
                    if newp is not None:
                        ep_start[s_] = t
                        if oldp is None:
                            ep_kind[s_] = "init"
                        elif (s_ == 0 and newp > oldp) or (s_ == 1 and newp < oldp):
                            ep_kind[s_] = "improve"
                        else:
                            ep_kind[s_] = "revert"
                    else:
                        ep_start[s_] = None
            prev_bb, prev_ba, prev_vb, prev_va = bb, ba, vb, va

    snapshot(next_grid)

    kinds = {"init": 0, "improve": 1, "revert": 2, "improved": 3, "trade": 4, "cancel": 5, "insert": 6, "empty": 7, "?": 8}
    ep_arr = {}
    for s_ in (0, 1):
        a = np.array([(x[0], x[1], kinds[x[2]], kinds[x[3]], x[4]) for x in ep[s_]], dtype=np.int64)
        ep_arr[f"ep{s_}"] = a

    np.savez_compressed(
        out,
        g_t=np.array(g_t, np.int64), g_bb=np.array(g_bb, np.int32), g_ba=np.array(g_ba, np.int32),
        g_vb=np.array(g_vb, np.int32), g_va=np.array(g_va, np.int32),
        g_ofi=np.array(g_ofi, np.float64), g_sav=np.array(g_sav, np.int64), g_nev=np.array(g_nev, np.int64),
        g_nb=np.array(g_nb, np.int32), g_na=np.array(g_na, np.int32),
        **{f"ag_{k}": np.array(v, np.int64) for k, v in ag.items()},
        **{f"mk_{k}": np.array(v, np.int64) for k, v in mk.items()},
        lc_t_ins=np.array(lc_t_ins, np.int64), lc_t_end=np.array(lc_t_end, np.int64),
        lc_kind=np.array(lc_kind, np.int8), lc_touch=np.array(lc_touch, np.int8),
        lc_side=np.array(lc_side, np.int8), lc_vol=np.array(lc_vol, np.int32),
        **ep_arr,
        meta=np.array([nev, cancels_missing, nins_b, nins_a, len(orders)], np.int64),
    )
    print(f"events={nev} cancels_of_missing={cancels_missing} resting_at_end={len(orders)} grid={len(g_t)}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
