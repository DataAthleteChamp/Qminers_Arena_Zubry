"""Follow-up diagnostics on the replay .npz: jumps, taker-with-latency, regime split.

Usage: uv run python research/round2/eda/extra.py <replay.npz> <out.json>
All conditioning uses information available at decision time t; entry is the
opposite best at the first 5 ms grid point >= t + 5 ms (official latency), exit is
either mid or the opposite best (liquidation) at t + 5 ms + h.
"""

from __future__ import annotations

import json
import sys

import numpy as np

G = 5_000
R: dict = {}


def f(x, n=4):
    return None if x is None or not np.isfinite(x) else round(float(x), n)


def batch_se(x, nb=100):
    x = x[np.isfinite(x)]
    m = np.array([b.mean() for b in np.array_split(x, nb)])
    return float(m.std(ddof=1) / np.sqrt(nb))


def main(npz, out):
    z = np.load(npz)
    gt = z["g_t"]
    bb = z["g_bb"].astype(float)
    ba = z["g_ba"].astype(float)
    for a in (bb, ba):
        a[a <= 0] = np.nan
        idx = np.where(np.isfinite(a), np.arange(len(a)), 0)
        np.maximum.accumulate(idx, out=idx)
        a[:] = a[idx]
        a[: np.argmax(np.isfinite(a))] = a[np.argmax(np.isfinite(a))]
    mid = (bb + ba) / 2
    n = len(mid)
    vb, va = z["g_vb"].astype(float), z["g_va"].astype(float)
    T = gt[-1] / 1e6

    def gi(t):
        return np.clip(np.ceil(np.asarray(t) / G).astype(np.int64) - 1, 0, n - 1)

    # ---- jumps on the 5 ms grid ----
    d = np.diff(mid)
    sav = np.diff(z["g_sav"].astype(float))
    nev = np.diff(z["g_nev"])
    ad = np.abs(d)
    rv = (d**2).sum()
    jumps = {}
    for k in (1, 2, 3, 5, 10):
        m = ad >= k
        jumps[str(k)] = {"n": int(m.sum()), "per_s": f(m.sum() / T, 3), "RV_share": f((d[m] ** 2).sum() / rv)}
    R["jumps_5ms_abs_dmid_ge_k"] = jumps
    big = ad >= 3
    R["big_jump_with_same_dir_aggr_vol_share"] = f(np.mean(np.sign(sav[big]) == np.sign(d[big])))
    R["big_jump_with_zero_aggr_vol_share"] = f(np.mean(sav[big] == 0))
    R["small_move_with_zero_aggr_vol_share"] = f(np.mean(sav[(ad > 0) & (ad < 3)] == 0))
    # what happens after big jumps: continuation or reversal (excluding the jump itself)
    jb = np.where(big)[0] + 1
    for h in (50, 200, 1000, 5000):
        k = h * 1000 // G
        jj = jb[jb + k < n]
        x = np.sign(d[jj - 1]) * (mid[jj + k] - mid[jj])
        R[f"post_jump_ge3_continuation_{h}ms"] = [f(x.mean(), 3), f(x.std() / np.sqrt(len(x)), 3), len(x)]
    r1s = np.diff(mid[199::200])
    R["kurtosis_1s"] = f(((r1s - r1s.mean()) ** 4).mean() / r1s.var() ** 2, 2)
    R["max_abs_1s_move"] = f(np.abs(r1s).max(), 1)
    # 1s realized variance autocorrelation (vol clustering)
    rv1 = np.add.reduceat(d**2, np.arange(0, len(d), 200))
    lrv = np.log(rv1 + 1e-9)
    R["acf_log_RV_1s_lags_1_10_60"] = [f(np.corrcoef(lrv[:-k], lrv[k:])[0, 1]) for k in (1, 10, 60)]

    # ---- taker following F with latency ----
    at, adr, atr, av, adep, anl = (z[f"ag_{k}"] for k in ("t", "dir", "traded", "vol", "depleted", "nlev"))
    ok = atr > 0
    at, adr, atr, av, adep, anl = at[ok], adr[ok], atr[ok], av[ok], adep[ok], anl[ok]
    e = gi(at + 5_000)
    entry = np.where(adr > 0, ba[e], bb[e])
    tk = {}
    groups = {
        "all": np.ones(len(at), bool),
        "depleting": adep > 0,
        "multi_level": anl > 1,
        "vol>=500": av >= 500,
        "vol>=1500": av >= 1500,
        "vol<50": av < 50,
    }
    for nm, m in groups.items():
        row = {"n": int(m.sum())}
        for h in (50, 200, 1000, 5000, 30000):
            x = gi(at[m] + 5_000 + h * 1000)
            xm = adr[m] * (mid[x] - entry[m])
            liq = np.where(adr[m] > 0, bb[x] - entry[m], entry[m] - ba[x])
            row[str(h)] = {"vs_mid": f(xm.mean(), 3), "se": f(batch_se(xm), 3), "liq": f(liq.mean(), 3)}
        tk[nm] = row
    R["taker_follow_F_latency5ms_ticks"] = tk

    # ---- momentum signals on a 50 ms decision grid ----
    step = 10  # 50 ms
    idx = np.arange(200, n - 1300, step)
    gsav = z["g_sav"].astype(float)
    sig = {
        "dmid_last_200ms": mid[idx] - mid[idx - 40],
        "dmid_last_1s": mid[idx] - mid[idx - 200],
        "aggvol_last_200ms": gsav[idx] - gsav[idx - 40],
        "aggvol_last_1s": gsav[idx] - gsav[idx - 200],
        "OBI1": (vb[0][idx] - va[0][idx]) / np.maximum(vb[0][idx] + va[0][idx], 1),
    }
    ent = idx + 1  # first grid >= t+5ms
    mom = {}
    for nm, s in sig.items():
        row = {}
        qs = np.quantile(s, [0.02, 0.1, 0.9, 0.98])
        for lab, m, dr in (("top2%", s >= qs[3], 1), ("top10%", s >= qs[2], 1), ("bot10%", s <= qs[1], -1), ("bot2%", s <= qs[0], -1)):
            m = m & (s != 0)
            ii, ee = idx[m], ent[m]
            entry_ = np.where(dr > 0, ba[ee], bb[ee])
            res = {"n": int(m.sum())}
            for h in (200, 1000, 5000):
                x = ee + h * 1000 // G
                res[f"{h}ms_vs_mid"] = f((dr * (mid[x] - entry_)).mean(), 3)
                res[f"{h}ms_mid_move"] = f((dr * (mid[x] - mid[ii])).mean(), 3)
            row[lab] = res
        corr = {str(h): f(np.corrcoef(s, mid[ent + h * 1000 // G] - mid[idx])[0, 1]) for h in (200, 1000, 5000)}
        row["corr_fwd"] = corr
        mom[nm] = row
    R["momentum_signals_50ms_grid"] = mom

    # ---- maker markout by 600 s window (where do passive losses come from?) ----
    mt, ms, mp, mq = z["mk_t"], z["mk_side"], z["mk_px"], z["mk_qty"].astype(float)
    sg = np.where(ms == 0, 1.0, -1.0)
    j = gi(mt + 5_000_000)
    mo5 = sg * (mid[j] - mp)
    j1 = gi(mt + 1_000_000)
    mo1 = sg * (mid[j1] - mp)
    wins = []
    for w0 in range(0, int(T), 600):
        m = (mt >= w0 * 1e6) & (mt < (w0 + 600) * 1e6)
        g0, g1 = w0 * 200, min(n - 1, (w0 + 600) * 200)
        wins.append({"t0": w0, "maker_vol": int(mq[m].sum()), "mo1s": f(np.average(mo1[m], weights=mq[m]), 3),
                     "mo5s": f(np.average(mo5[m], weights=mq[m]), 3),
                     "sig1s": f(np.diff(mid[g0:g1:200]).std(), 2),
                     "frac_jump_ge3_per_s": f((ad[g0:g1] >= 3).sum() / 600, 3)})
    R["maker_markout_by_window"] = wins
    # relation across 1 s buckets: markout vs local volatility (pooled 60 s blocks)
    blk = (mt // 60_000_000).astype(int)
    nb = blk.max() + 1
    vol_b = np.bincount(blk, weights=mq, minlength=nb)
    pnl_b = np.bincount(blk, weights=mq * mo5, minlength=nb)
    rv_b = np.array([np.diff(mid[b * 12000:(b + 1) * 12000:200]).std() if (b + 1) * 12000 <= n else np.nan for b in range(nb)])
    okb = np.isfinite(rv_b) & (vol_b > 0)
    R["corr_60s_block_maker_mo5s_vs_sig1s"] = f(np.corrcoef(pnl_b[okb] / vol_b[okb], rv_b[okb])[0, 1])
    q = np.quantile(rv_b[okb], [0.5])
    lo, hi = okb & (rv_b <= q[0]), okb & (rv_b > q[0])
    R["maker_mo5s_low_vs_high_vol_blocks"] = [f(pnl_b[lo].sum() / vol_b[lo].sum(), 3), f(pnl_b[hi].sum() / vol_b[hi].sum(), 3)]

    with open(out, "w") as fh:
        json.dump(R, fh, indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
