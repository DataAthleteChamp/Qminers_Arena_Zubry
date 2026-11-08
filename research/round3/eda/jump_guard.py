"""Can a maker see a jump coming early enough? Thin-side guard and early-cancel escape.

Uses the event-level replay (jump_events.py) and the same episode definition as jump_anatomy.py.
Guard signal at grid time tt (causal): thin = min over sides of (L1+L2 qty); the thin side
predicts the jump direction (thin ask -> up). Label: episode trigger in (tt+5 ms, tt+55 ms].

Escape: for each episode, F volume that hits the retreating side in (pre, t0+50ms] is split by
whether it arrives before or after (signal time + 5 ms), signal = first grid time the guard fires
within the 300 ms before t0 (or first mid move of >=2 ticks in jump direction).

Usage: uv run python research/round3/eda/jump_guard.py <events.npz> <out.json>
"""

from __future__ import annotations

import json
import sys

import numpy as np

LAT = 5_000


def f(x, n=4):
    return None if x is None or not np.isfinite(x) else round(float(x), n)


def main(path, out, J=5.0, W=50_000):
    z = np.load(path)
    t = z["t"]
    two = (z["bb"] > 0) & (z["ba"] > 0)
    idx = np.where(two, np.arange(len(t)), 0)
    np.maximum.accumulate(idx, out=idx)
    idx[: np.argmax(two)] = np.argmax(two)
    bb, ba = z["bb"][idx].astype(float), z["ba"][idx].astype(float)
    mid = (bb + ba) / 2
    kind, side, traded = z["kind"], z["side"], z["traded"]
    tb = z["vb1"] + z["vb2"]
    ta = z["va1"] + z["va2"]

    def upto(x):
        return np.clip(np.searchsorted(t, x, side="right") - 1, 0, len(t) - 1)

    dm = mid - mid[upto(t - W)]
    ti = np.where(np.abs(dm) >= J)[0]
    eps, last = [], -10**18
    for i in ti:
        if t[i] - last > 1_000_000:
            eps.append(i)
        last = t[i]
    eps = np.array(eps)
    d0 = np.sign(dm[eps])
    R = {"n_episodes": len(eps)}

    gt = np.arange(W, t[-1], 5_000)
    g = upto(gt)
    thin = np.minimum(tb[g], ta[g])
    thin_dir = np.where(ta[g] < tb[g], 1, -1)
    lab = np.zeros(len(gt), bool)
    lab_dir = np.zeros(len(gt), int)
    for e, dd in zip(eps, d0):
        lo = np.searchsorted(gt, t[e] - 55_000)
        hi = np.searchsorted(gt, t[e] - 5_000)
        lab[lo:hi] = True
        lab_dir[lo:hi] = dd
    rows = []
    for X in (50, 100, 150, 200, 300, 500, 800):
        m = thin < X
        rows.append({"thin_L1L2_lt": X, "time_share": f(m.mean()), "precision": f(lab[m].mean()),
                     "lift": f(lab[m].mean() / lab.mean(), 1), "recall_grid": f(m[lab].mean()),
                     "dir_accuracy_when_hit": f(np.mean(thin_dir[m & lab] == lab_dir[m & lab]))})
    R["thin_side_guard_table"] = rows
    R["base_rate"] = f(lab.mean(), 5)

    # escape analysis
    res = {}
    for nm, X in (("guard_thin<150", 150), ("guard_thin<300", 300), ("first_2tick_move", None)):
        saved, total, lead = 0.0, 0.0, []
        for e, dd in zip(eps, d0):
            pre = upto(t[e] - W)
            hi = upto(t[e] + 50_000)
            sl = np.arange(pre + 1, hi + 1)
            aggr_side = 0 if dd > 0 else 1
            m = (kind[sl] == 1) & (side[sl] == aggr_side)
            vol_t = t[sl][m]
            vol_q = traded[sl][m].astype(float)
            total += vol_q.sum()
            # signal time
            if X is None:
                k = np.where(dd * (mid[sl] - mid[pre]) >= 2)[0]
                ts = t[sl][k[0]] if len(k) else t[e]
            else:
                w0 = np.searchsorted(gt, t[e] - 300_000)
                w1 = np.searchsorted(gt, t[e])
                retreat_thin = (ta[g[w0:w1]] if dd > 0 else tb[g[w0:w1]]) < X
                k = np.where(retreat_thin)[0]
                ts = gt[w0 + k[0]] if len(k) else t[e]
            lead.append((t[e] - ts) / 1e3)
            saved += vol_q[vol_t >= ts + LAT].sum()
        res[nm] = {"share_of_hitting_F_volume_after_cancel_lands": f(saved / max(total, 1)),
                   "signal_lead_ms_before_trigger_q10_50_90": [f(np.quantile(lead, q), 1) for q in (0.1, 0.5, 0.9)]}
    R["escape"] = res
    with open(out, "w") as fh:
        json.dump(R, fh, indent=1)
    print(json.dumps(R, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:3])
