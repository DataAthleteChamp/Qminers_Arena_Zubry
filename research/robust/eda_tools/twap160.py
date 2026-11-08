"""TWAP-160 agent study: market F orders of exactly 160 lots.

usage: twap160.py <tape.csv> <book arrays .npz from f_follow.py (TS, BB, AA)>
Prints clock regularity, programs (runs of same-direction orders spaced ~0.5 s), the touch it hits, and what a
passive counterparty (filled by it at the touch) or a front-runner (same direction, entered before it) earns.
"""

import csv
import sys

import numpy as np
import pandas as pd

tape, arr = sys.argv[1], sys.argv[2]
a = np.load(arr)
TS, BB, AA = a["TS"], a["BB"], a["AA"]
MID = (BB + AA) / 2


def at(tus):  # book after the last event strictly before tus
    return np.clip(np.searchsorted(TS, tus, side="left") - 1, 0, len(TS) - 1)


rows = []
nF = 0
with open(tape) as fh:
    r = csv.reader(fh)
    next(r)
    for t, op, oid, side, vol, price, life in r:
        if op == "Insert" and life == "F":
            nF += 1
            if vol == "160":
                rows.append((round(float(t) * 1e6), 1 if side == "B" else -1, int(price)))
D = pd.DataFrame(rows, columns=["t", "s", "lim"])
print(f"F orders {nF}; exactly 160 lots: {len(D)}")
dt = np.diff(D.t.values) / 1e3
print(f"inter-arrival ms: q05 {np.percentile(dt, 5):.1f} q50 {np.median(dt):.3f} q95 {np.percentile(dt, 95):.1f}; share within 500 +- 1 ms: {np.mean(np.abs(dt - 500) <= 1):.1%}")
print(f"  share within 500 +- 0.01 ms: {np.mean(np.abs(dt - 500) <= 0.01):.1%}; phase of t mod 500 ms (q05/q50/q95): {np.percentile(D.t.values % 500000 / 1e3, [5, 50, 95]).round(2)}")
# programs: consecutive orders with gap <= 0.6 s and same direction
prog = np.zeros(len(D), int)
for i in range(1, len(D)):
    prog[i] = prog[i - 1] + (0 if (D.t.values[i] - D.t.values[i - 1] <= 600_000 and D.s.values[i] == D.s.values[i - 1]) else 1)
D["prog"] = prog
P = D.groupby("prog").agg(n=("t", "size"), s=("s", "first"), t0=("t", "first"), t1=("t", "last"))
print(f"programs: {len(P)}; orders per program q50 {P.n.median():.0f} q90 {P.n.quantile(.9):.0f} max {P.n.max()}; same direction share overall {np.mean(D.s.values[1:] == D.s.values[:-1]):.1%}")
k0 = at(D.t.values)
ka = at(D.t.values + 1)
bb0, aa0 = BB[k0], AA[k0]
touch = np.where(D.s > 0, aa0, bb0)  # the price level it hits first
D["lim_vs_touch"] = D.s * (D.lim - touch)
print(f"limit vs touch (ticks): {D.lim_vs_touch.value_counts().sort_index().head(8).to_dict()}")
print(f"spread before: {pd.Series(aa0 - bb0).value_counts().sort_index().head(5).to_dict()}")
# passive counterparty at the touch (filled at `touch`): markout in its own direction (-s)
for h in (0.01, 0.1, 0.5, 1, 2, 5):
    m = MID[at(D.t.values + int(h * 1e6))]
    cp = -D.s.values * (m - touch)
    fr = D.s.values * (m - MID[k0])
    print(f"  h={h:5.2f}s passive counterparty markout/lot {np.nanmean(cp):+.2f} | mid move in TWAP direction {np.nanmean(fr):+.2f}")
# front-running within a program: enter at order i (cross), exit at order i+1 / end of program
gain = []
for _, g in D.groupby("prog"):
    if len(g) < 3:
        continue
    s = g.s.iloc[0]
    tt = g.t.values
    for i in range(len(tt) - 1):
        ke = at(tt[i] + 5000)  # our IOC 5 ms after we see order i
        kx = at(tt[i + 1] + 5000)  # exit 5 ms after order i+1
        entry = AA[ke] if s > 0 else BB[ke]
        ex = BB[kx] if s > 0 else AA[kx]
        gain.append(s * (ex - entry))
gain = np.array(gain)
print(f"cross-in / cross-out between consecutive program orders (0.5 s hold): n={len(gain)} net/lot {np.nanmean(gain):+.2f} +- {np.nanstd(gain) / np.sqrt(len(gain)):.2f}")
# whole-program drift
drift = []
for _, g in D.groupby("prog"):
    if len(g) < 5:
        continue
    s = g.s.iloc[0]
    drift.append(s * (MID[at(g.t.values[-1] + 1_000_000)] - MID[at(g.t.values[0] + 5000)]))
drift = np.array(drift)
print(f"program drift from 5 ms after the first order to 1 s after the last, in TWAP direction: n={len(drift)} mean {np.nanmean(drift):+.2f} median {np.nanmedian(drift):+.2f}")
