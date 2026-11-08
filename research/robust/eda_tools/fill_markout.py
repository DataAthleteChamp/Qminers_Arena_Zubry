"""Markout and attribution of OUR fills by type, from an official-simulator full-log run.

usage: fill_markout.py <logs/run dir> <book arrays .npz from f_follow.py (TS, BB, AA)>
Fill types are inferred from the position path: 'in' increases |position|, 'out' reduces it,
'flip' does both; 'taker' = our order was the aggressor (IOC), 'maker' = we rested (passive join exit).
markout_h = side * (mid(t+h) - fill price) per lot, mid from the market-only book replay.
"""

import sys

import numpy as np
import pandas as pd

logs, arr = sys.argv[1], sys.argv[2]
a = np.load(arr)
TS, BB, AA = a["TS"], a["BB"], a["AA"]
MID = (BB + AA) / 2


def at(tus):
    return np.clip(np.searchsorted(TS, tus, side="left") - 1, 0, len(TS) - 1)


tr = pd.read_csv(f"{logs}/trades.csv", usecols=["timestamp_us", "price", "taker_side", "quantity", "taker_owner", "maker_owner"])
u = tr[(tr.taker_owner == "user") | (tr.maker_owner == "user")].copy()
user_taker = (u.taker_owner == "user").values
# taker_side: 'A' = taker sold; our side: if we are taker, our side is the taker side; else the opposite
tside = np.where(u.taker_side.values == "A", -1, 1)
sgn = np.where(user_taker, tside, -tside)
q = u.quantity.values
t = u.timestamp_us.values
price = u.price.values

pos = 0
kind = []
for s, x in zip(sgn, q):
    before = pos
    pos += s * x
    if abs(pos) > abs(before) and (before == 0 or np.sign(before) == s):
        kind.append("in")
    elif abs(pos) < abs(before) and np.sign(pos) in (0, np.sign(before)):
        kind.append("out")
    else:
        kind.append("flip")
u["kind"] = np.where(user_taker, "taker-", "maker-") + np.array(kind)
u["s"] = sgn
print(f"fills {len(u)}, lots {q.sum()}, final position {pos}")
rows = []
m0 = MID[at(t)]
for k, g in u.groupby("kind"):
    idx = g.index
    ii = np.where(np.isin(u.index, idx))[0]
    w = q[ii]
    sc = sgn[ii] * (price[ii] - m0[ii])
    oks = ~np.isnan(sc)
    row = {"type": k, "fills": len(ii), "lots": int(w.sum()), "spread_cost_per_lot": float(np.average(sc[oks], weights=w[oks]))}
    for h in (0.05, 0.25, 1, 2, 5):
        mo = sgn[ii] * (MID[at(t[ii] + int(h * 1e6))] - price[ii])
        ok = ~np.isnan(mo)  # mid is NaN while one side of the market book is empty
        row[f"mo{h}s"] = float(np.average(mo[ok], weights=w[ok])) if ok.any() else float("nan")
    mo2 = sgn[ii] * (MID[at(t[ii] + 2_000_000)] - price[ii])
    ok2 = ~np.isnan(mo2)
    row["mo2s_total"] = float(np.sum(mo2[ok2] * w[ok2]))
    rows.append(row)
df = pd.DataFrame(rows).set_index("type")
pd.set_option("display.width", 220)
print(df.round(3).to_string())
