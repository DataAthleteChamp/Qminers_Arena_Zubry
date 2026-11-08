"""Non-overlapping momentum taker on the 5 ms replay grid (cross-round check).

Decision every 50 ms. Signal = mid(t) - mid(t - L) with fixed absolute thresholds X (ticks),
so the rule is causal and transferable between tapes (no in-sample quantiles).
Entry: 1 lot at the opposite best of the first grid point >= t + 5 ms (official latency).
Exit:  liquidation at the opposite best at entry + H (exit order also pays 5 ms latency via grid).
Only one position at a time (next decision after exit) -> trades are non-overlapping, and the
per-trade SE is a plain SE over trades (also reported: 600 s window means and tape halves).
Tape does not react to us; 1 lot only, so no depth walk.

Usage: uv run python research/round4/eda/momentum_taker.py <out.json> <tag=replay.npz> ...
"""

from __future__ import annotations

import json
import sys

import numpy as np

G = 5_000


def f(x, n=3):
    return None if x is None or not np.isfinite(x) else round(float(x), n)


def load(npz):
    z = np.load(npz)
    bb = z["g_bb"].astype(float)
    ba = z["g_ba"].astype(float)
    for a in (bb, ba):
        a[a <= 0] = np.nan
        idx = np.where(np.isfinite(a), np.arange(len(a)), 0)
        np.maximum.accumulate(idx, out=idx)
        a[:] = a[idx]
        a[: np.argmax(np.isfinite(a))] = a[np.argmax(np.isfinite(a))]
    return bb, ba


def run(bb, ba, L_ms, X, H_ms, contrarian=False):
    mid = (bb + ba) / 2
    n = len(mid)
    Lk, Hk = L_ms * 1000 // G, H_ms * 1000 // G
    i = max(Lk, 200)
    pnl, tt = [], []
    while i + 1 + Hk + 1 < n:
        s = mid[i] - mid[i - Lk]
        if abs(s) >= X:
            d = np.sign(s) * (-1 if contrarian else 1)
            e = i + 1
            x = e + Hk + 1
            ent = ba[e] if d > 0 else bb[e]
            ext = bb[x] if d > 0 else ba[x]
            pnl.append(d * (ext - ent))
            tt.append(i)
            i = x + 1
        else:
            i += 10
    pnl, tt = np.array(pnl), np.array(tt)
    if len(pnl) < 5:
        return {"n": len(pnl)}
    w = (tt * G // 600_000_000).astype(int)
    wm = [f(pnl[w == k].mean(), 2) if (w == k).any() else None for k in range(10)]
    half = tt < n // 2
    return {"n": len(pnl), "mean": f(pnl.mean()), "se": f(pnl.std(ddof=1) / np.sqrt(len(pnl))),
            "t": f(pnl.mean() / (pnl.std(ddof=1) / np.sqrt(len(pnl))), 1), "win": f((pnl > 0).mean()),
            "h1": f(pnl[half].mean(), 2), "h2": f(pnl[~half].mean(), 2),
            "sum_ticks": f(pnl.sum(), 0), "win600_pos": int(sum(1 for v in wm if v is not None and v > 0)),
            "win600": wm}


def main(out, *specs):
    R = {}
    for sp in specs:
        tag, npz = sp.split("=", 1)
        bb, ba = load(npz)
        rows = {}
        for L in (200, 1000, 5000):
            for X in (2, 5, 10):
                for H in (1000, 5000, 30000):
                    rows[f"L{L}_X{X}_H{H}"] = run(bb, ba, L, X, H)
        for L, X, H in ((1000, 5, 5000), (1000, 10, 5000), (5000, 10, 30000)):
            rows[f"FADE_L{L}_X{X}_H{H}"] = run(bb, ba, L, X, H, contrarian=True)
        R[tag] = rows
        print(tag, "done", flush=True)
    with open(out, "w") as fh:
        json.dump(R, fh, indent=1)
    for k in R[next(iter(R))]:
        print(k.ljust(22), "  ".join(f"{t}: {R[t][k].get('mean')}±{R[t][k].get('se')} n={R[t][k]['n']} w+={R[t][k].get('win600_pos')}" for t in R))


if __name__ == "__main__":
    main(*sys.argv[1:])
