"""Microstructure EDA on the replay .npz (see replay_book.py) plus raw-tape hygiene.

Usage: uv run python research/round2/eda/analyze.py <tape.csv> <replay.npz> <out.json>
Prices are integer tape units; tick size is verified below. Time: tape seconds,
replay arrays in microseconds. Grid = 5 ms, state after events with time <= grid.
"""

from __future__ import annotations

import csv
import json
import math
import sys
from functools import reduce

import numpy as np

G = 5_000  # grid step, us
R: dict = {}


def put(sec: str, key: str, val) -> None:
    R.setdefault(sec, {})[key] = val


def f(x, n=4):
    if isinstance(x, (np.floating, float)):
        return None if not np.isfinite(x) else round(float(x), n)
    if isinstance(x, (np.integer,)):
        return int(x)
    return x


def batch_se(x: np.ndarray, nb: int = 100) -> float:
    """Batch-means SE for a time-ordered series (robust to short-range dependence)."""
    x = x[np.isfinite(x)]
    if len(x) < nb * 5:
        return float(np.std(x) / math.sqrt(max(1, len(x))))
    m = np.array([b.mean() for b in np.array_split(x, nb)])
    return float(m.std(ddof=1) / math.sqrt(nb))


def wavg(x, w):
    return float(np.average(x, weights=w)) if len(w) and w.sum() > 0 else float("nan")


def acf(x: np.ndarray, k: int) -> float:
    x = x - x.mean()
    return float(np.dot(x[:-k], x[k:]) / np.dot(x, x))


def main(tape: str, npz: str, out: str) -> None:
    # ---------------- raw tape hygiene ----------------
    ts, vols_g, vols_f, prices = [], [], [], []
    oids = []
    with open(tape, newline="") as fh:
        rd = csv.reader(fh)
        next(rd)
        for row in rd:
            ts.append(float(row[0]))
            if row[1] == "Insert":
                p = int(row[5])
                prices.append(p)
                oids.append(int(row[2]))
                (vols_f if row[6] == "F" else vols_g).append(int(row[4]))
    ts = np.array(ts)
    prices = np.array(prices)
    up = np.unique(prices)
    tick = int(reduce(math.gcd, np.diff(up).astype(int).tolist()))
    dt = np.diff(ts)
    put("hygiene", "duration_s", f(ts[-1] - ts[0], 3))
    put("hygiene", "rows", len(ts))
    put("hygiene", "tick_gcd", tick)
    put("hygiene", "price_min_max", [int(up[0]), int(up[-1])])
    put("hygiene", "dt_quantiles_ms", {q: f(np.quantile(dt, q / 100) * 1e3, 4) for q in (50, 90, 99, 99.9)})
    put("hygiene", "dt_zero_frac", f(np.mean(dt == 0)))
    put("hygiene", "dt_lt_1us_frac", f(np.mean(dt < 1e-6)))
    put("hygiene", "time_monotonic", bool(np.all(dt >= 0)))
    oids = np.array(oids)
    put("hygiene", "insert_oid_strictly_increasing", bool(np.all(np.diff(oids) > 0)))
    # periodicity: event counts in 1 ms bins -> FFT peaks; phase within 1 s / 100 ms
    cnt = np.bincount((ts * 1000).astype(np.int64))
    spec = np.abs(np.fft.rfft(cnt - cnt.mean())) ** 2
    freqs = np.fft.rfftfreq(len(cnt), d=1e-3)
    sel = freqs > 0.05
    top = np.argsort(spec[sel])[-6:][::-1]
    med = np.median(spec[sel])
    put("hygiene", "fft_top_peaks_hz_and_ratio_to_median", [[f(freqs[sel][i], 4), f(spec[sel][i] / med, 1)] for i in top])
    for per in (1.0, 0.1):
        ph = np.floor((ts % per) / per * 20).astype(int)
        c = np.bincount(ph, minlength=20)
        e = len(ts) / 20
        put("hygiene", f"phase_chi2_20bins_period_{per}s", f(((c - e) ** 2 / e).sum(), 1))
    for name, v in (("G", np.array(vols_g)), ("F", np.array(vols_f))):
        u, c = np.unique(v, return_counts=True)
        o = np.argsort(c)[-8:][::-1]
        put("hygiene", f"vol_{name}_top_values", [[int(u[i]), f(c[i] / len(v), 4)] for i in o])
        put("hygiene", f"vol_{name}_mean_med_q99_max", [f(v.mean(), 2), f(np.median(v)), f(np.quantile(v, 0.99)), int(v.max())])

    # ---------------- replay arrays ----------------
    z = np.load(npz)
    gt = z["g_t"]
    bb = z["g_bb"].astype(float)
    ba = z["g_ba"].astype(float)
    vb = z["g_vb"].astype(float)
    va = z["g_va"].astype(float)
    T_s = gt[-1] / 1e6
    two = (bb > 0) & (ba > 0)
    put("hygiene", "time_frac_one_sided_or_empty", f(1 - two.mean(), 6))
    put("hygiene", "time_frac_crossed", f(np.mean(two & (bb >= ba)), 6))
    bbf = np.where(bb > 0, bb, np.nan)
    baf = np.where(ba > 0, ba, np.nan)
    # forward-fill missing sides for mid
    def ffill(a):
        idx = np.where(np.isfinite(a), np.arange(len(a)), 0)
        np.maximum.accumulate(idx, out=idx)
        a = a[idx]
        a[: np.argmax(np.isfinite(a))] = a[np.argmax(np.isfinite(a))]  # backfill start
        return a
    bbf, baf = ffill(bbf), ffill(baf)
    mid = (bbf + baf) / 2
    spr = baf - bbf

    def gi(t_us):  # index of first grid point with time >= t_us
        return np.clip(np.ceil(np.asarray(t_us) / G).astype(np.int64) - 1, 0, len(gt) - 1)

    # ---------------- Module II: spread & geometry ----------------
    s = spr[two] / tick
    put("geometry", "spread_tw_mean_ticks", f(s.mean()))
    u, c = np.unique(s, return_counts=True)
    put("geometry", "spread_dist_ticks", {str(int(k)): f(v / len(s), 4) for k, v in zip(u, c) if v / len(s) > 0.0005})
    put("geometry", "mean_depth_bid_L1..5", [f(vb[i][two].mean(), 2) for i in range(5)])
    put("geometry", "mean_depth_ask_L1..5", [f(va[i][two].mean(), 2) for i in range(5)])
    put("geometry", "median_depth_bid_L1..5", [f(np.median(vb[i][two]), 1) for i in range(5)])
    cum = np.cumsum([(vb[i][two] + va[i][two]).mean() for i in range(5)])
    put("geometry", "cumvol_L1,2,3,5", [f(cum[0], 1), f(cum[1], 1), f(cum[2], 1), f(cum[4], 1)])
    V = [(vb[i][two] + va[i][two]).mean() / 2 for i in range(5)]
    put("geometry", "slope_L5_per_level", f(np.mean([(V[i] - V[0]) / i for i in range(1, 5)]), 2))
    put("geometry", "mean_levels_per_side", [f(z["g_nb"].mean(), 1), f(z["g_na"].mean(), 1)])
    put("geometry", "frac_L1_le_5lots", [f(np.mean(vb[0][two] <= 5)), f(np.mean(va[0][two] <= 5))])
    obi1 = (vb[0] - va[0]) / np.maximum(vb[0] + va[0], 1)
    sb3, sa3 = vb[:3].sum(0), va[:3].sum(0)
    obi3 = (sb3 - sa3) / np.maximum(sb3 + sa3, 1)
    for nm, o in (("OBI1", obi1), ("OBI3", obi3)):
        oo = o[two]
        m, sd = oo.mean(), oo.std()
        put("geometry", f"{nm}_mean_sd_skew", [f(m), f(sd), f(((oo - m) ** 3).mean() / sd**3)])
        put("geometry", f"{nm}_acf_10ms_100ms_1s", [f(acf(oo, k)) for k in (2, 20, 200)])

    # ---------------- Module V: returns, VR, vol signature, drift ----------------
    def samp(step_ms):
        k = step_ms * 1000 // G
        return mid[k - 1 :: k]
    for step in (100, 1000, 5000):
        m = samp(step)
        r = np.diff(m)
        put("returns", f"rho1,2,5_step_{step}ms", [f(acf(r, k)) for k in (1, 2, 5)])
        put("returns", f"frac_zero_returns_{step}ms", f(np.mean(r == 0)))
    for base in (100, 1000):
        r1 = np.diff(samp(base))
        out_vr = {}
        for qq in (2, 5, 10, 50, 300):
            mq = samp(base)[::qq]
            rq = np.diff(mq)
            out_vr[str(qq)] = f(rq.var() / (qq * r1.var()))
        put("returns", f"VR_base_{base}ms", out_vr)
    sig = {}
    for step in (5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 30000, 60000):
        m = samp(step) if step >= 5 else mid
        r = np.diff(m)
        sig[str(step)] = f((r**2).sum() / T_s, 4)  # RV per second, ticks^2/s
    put("returns", "vol_signature_RV_per_s_ticks2", sig)
    r1s = np.diff(samp(1000))
    put("returns", "sigma_1s_ticks", f(r1s.std()))
    put("returns", "sigma2_per_s_from_60s", f(np.diff(samp(60000)).var() / 60))
    total = mid[-1] - mid[0]
    put("returns", "mid_start_end_change", [f(mid[0], 1), f(mid[-1], 1), f(total, 1)])
    sig_long = math.sqrt(np.diff(samp(60000)).var() / 60)
    put("returns", "drift_ticks_per_s", f(total / T_s, 5))
    put("returns", "drift_tstat_vs_60s_vol", f(total / (sig_long * math.sqrt(T_s)), 2))
    nw = 10
    edges = np.linspace(0, len(mid) - 1, nw + 1).astype(int)
    win = []
    for a, b in zip(edges[:-1], edges[1:]):
        mm = mid[a:b]
        rr = np.diff(mm[199::200])
        win.append({"t0_s": f(gt[a] / 1e6, 0), "dmid": f(mm[-1] - mm[0], 1), "sig1s": f(rr.std(), 3),
                    "spread": f(spr[a:b][two[a:b]].mean() / tick, 3),
                    "L1": f((vb[0][a:b] + va[0][a:b]).mean() / 2, 1)})
    put("returns", "windows_600s", win)

    # ---------------- Module III: aggression & impact ----------------
    at, ad, atr, av, alife, adep, anl, av1 = (z[f"ag_{k}"] for k in ("t", "dir", "traded", "vol", "life", "depleted", "nlev", "vopp1"))
    abb, aba = z["ag_bb"].astype(float), z["ag_ba"].astype(float)
    ok = (atr > 0) & (abb > 0) & (aba > 0)
    nF = int((alife == 1).sum())
    put("aggression", "n_F_inserts", nF)
    put("aggression", "n_F_unfilled", int(((alife == 1) & (atr == 0)).sum()))
    put("aggression", "n_crossing_G_inserts", int(((alife == 0) & (atr > 0)).sum()))
    put("aggression", "F_rate_per_s", f(nF / T_s, 3))
    put("aggression", "mean_interarrival_aggr_ms", f(T_s / ok.sum() * 1e3, 2))
    agt = np.diff(at[ok]) / 1e3
    put("aggression", "interarrival_q10_50_90_ms", [f(np.quantile(agt, q), 3) for q in (0.1, 0.5, 0.9)])
    put("aggression", "traded_over_oppL1_mean_med", [f((atr[ok] / np.maximum(av1[ok], 1)).mean()), f(np.median(atr[ok] / np.maximum(av1[ok], 1)))])
    put("aggression", "frac_depleting_best", f(np.mean(adep[ok] > 0)))
    put("aggression", "frac_multi_level", f(np.mean(anl[ok] > 1)))
    put("aggression", "buy_share", f(np.mean(ad[ok] > 0)))
    pre_mid = (abb + aba) / 2
    hs = (5, 20, 50, 100, 200, 500, 1000, 5000, 30000)
    imp = {}
    for nm, msk in (("all", ok), ("F", ok & (alife == 1)), ("G_cross", ok & (alife == 0)),
                    ("depleting", ok & (adep > 0)), ("non_depleting", ok & (adep == 0)),
                    ("buy", ok & (ad > 0)), ("sell", ok & (ad < 0))):
        row = {}
        for h in hs:
            j = gi(at[msk] + h * 1000)
            x = ad[msk] * (mid[j] - pre_mid[msk]) / tick
            se = batch_se(x)
            row[str(h)] = [f(x.mean()), f(se), f(x.mean() / se if se > 0 else np.nan, 1)]
        imp[nm] = row
    put("aggression", "impact_mean_se_t_by_h_ms[ticks]", imp)
    # VPIN (bucket = total/600 aggressive volume, window 20)
    sv = (ad * atr)[ok]
    vv = atr[ok]
    Vb = vv.sum() / 600
    cv = np.cumsum(vv)
    bid_ = (cv // Vb).astype(int)
    nbk = bid_.max() + 1
    buyv = np.bincount(bid_, weights=np.where(sv > 0, vv, 0), minlength=nbk)
    sellv = np.bincount(bid_, weights=np.where(sv < 0, vv, 0), minlength=nbk)
    imb = np.abs(buyv - sellv)[:-1]
    vpin = np.convolve(imb, np.ones(20) / 20, "valid") / Vb
    put("aggression", "VPIN_bucket_lots_q10_50_90", [f(Vb, 1)] + [f(np.quantile(vpin, q)) for q in (0.1, 0.5, 0.9)])
    # bucket end times -> forward |dmid| over next bucket, corr with vpin
    bend = np.searchsorted(bid_, np.arange(nbk), side="right") - 1
    tb = at[ok][bend[:-1]]
    fwd = np.abs(mid[gi(np.r_[tb[1:], tb[-1]])] - mid[gi(tb)])
    put("aggression", "corr_VPIN_vs_next_bucket_abs_dmid", f(np.corrcoef(vpin[:-1], fwd[19:-1])[0, 1]))

    # ---------------- Module IV: OFI ----------------
    ofi = z["g_ofi"]
    sav = z["g_sav"].astype(float)
    for w in (50, 200, 1000, 5000):
        k = w * 1000 // G
        mm, oo, ss = mid[k - 1 :: k], ofi[k - 1 :: k], sav[k - 1 :: k]
        dm, do, ds = np.diff(mm), np.diff(oo), np.diff(ss)
        beta = np.dot(do, dm) / np.dot(do, do)
        r2 = np.corrcoef(do, dm)[0, 1] ** 2
        r2p = np.corrcoef(do[:-1], dm[1:])[0, 1]
        r2s = np.corrcoef(ds[:-1], dm[1:])[0, 1]
        put("ofi", f"w{w}ms", {"beta_contemp_ticks_per_lot": f(beta / tick, 6), "R2_contemp": f(r2),
                               "corr_OFI_t_vs_dmid_t+1": f(r2p), "corr_signedAggVol_t_vs_dmid_t+1": f(r2s),
                               "corr_dmid_t_vs_dmid_t+1": f(np.corrcoef(dm[:-1], dm[1:])[0, 1])})

    # ---------------- Module IV: lifecycles / hazard ----------------
    lt0, lt1, lk, ltouch = z["lc_t_ins"], z["lc_t_end"], z["lc_kind"], z["lc_touch"]
    life_ms = (lt1 - lt0) / 1e3
    nc, nfill = int((lk == 0).sum()), int((lk == 1).sum())
    mk_t, mk_side, mk_px, mk_q, mk_cl, mk_tl = (z[f"mk_{k}"] for k in ("t", "side", "px", "qty", "cleared", "taker_life"))
    put("lifecycle", "cancels", nc)
    put("lifecycle", "full_fills", nfill)
    put("lifecycle", "maker_trade_prints", len(mk_t))
    put("lifecycle", "cancel_to_fill_ratio(orders)", f(nc / max(nfill, 1), 2))
    for nm, m in (("cancelled_all", lk == 0), ("cancelled_touch", (lk == 0) & (ltouch == 1)),
                  ("cancelled_away", (lk == 0) & (ltouch == 0)), ("filled_all", lk == 1), ("filled_touch", (lk == 1) & (ltouch == 1))):
        x = life_ms[m]
        put("lifecycle", f"{nm}_ms_q10_50_90", [f(np.quantile(x, q), 2) for q in (0.1, 0.5, 0.9)])
        put("lifecycle", f"{nm}_frac_lt_5ms", f(np.mean(x < 5)))
    put("lifecycle", "frac_inserts_at_touch", f(np.mean(ltouch == 1)))
    # best-level episodes
    kinds = ["init", "improve", "revert", "improved", "trade", "cancel", "insert", "empty", "?"]
    for sd in (0, 1):
        e = z[f"ep{sd}"]
        d = (e[:, 1] - e[:, 0]) / 1e3
        put("lifecycle", f"best_episode_side{sd}_n_q10_50_90_ms", [len(d)] + [f(np.quantile(d, q), 2) for q in (0.1, 0.5, 0.9)])
        put("lifecycle", f"best_episode_side{sd}_frac_lt_5ms", f(np.mean(d < 5)))
        ek = np.bincount(e[:, 3], minlength=9)
        put("lifecycle", f"best_episode_side{sd}_end_kinds", {kinds[i]: f(ek[i] / len(e), 3) for i in range(9) if ek[i]})
        dk = e[:, 3]
        put("lifecycle", f"best_episode_side{sd}_median_ms_by_end", {kinds[i]: f(np.median(d[dk == i]), 2) for i in (3, 4, 5) if (dk == i).any()})
    # stale-quote risk: after the first trade print on a level that did not clear it,
    # P(level cleared by trade within 5 ms) -> a cancel triggered by that print arrives too late
    o = np.lexsort((mk_t, mk_px, mk_side))
    s_, p_, t_, c_ = mk_side[o], mk_px[o], mk_t[o], mk_cl[o]
    grp = np.r_[True, (s_[1:] != s_[:-1]) | (p_[1:] != p_[:-1])]
    gid = np.cumsum(grp)
    # next cleared time within group (backward fill)
    nxt = np.full(len(t_), np.iinfo(np.int64).max)
    cur = np.iinfo(np.int64).max
    for i in range(len(t_) - 1, -1, -1):
        if i + 1 < len(t_) and gid[i + 1] != gid[i]:
            cur = np.iinfo(np.int64).max
        if c_[i]:
            cur = t_[i]
        nxt[i] = cur
    nxt_after = np.r_[nxt[1:], np.iinfo(np.int64).max]
    same_grp_next = np.r_[gid[1:] == gid[:-1], False]
    nxt_after = np.where(same_grp_next, nxt_after, np.iinfo(np.int64).max)
    nc_ = c_ == 0
    dtc = (nxt_after[nc_] - t_[nc_]) / 1e3
    put("latency", "share_partial_prints_cleared_by_same_aggressor", f(np.mean(dtc == 0)))
    dtc = dtc[dtc > 0]  # level survived the hitting event; a reactive cancel could matter
    put("latency", "P(level cleared by later trade within 5ms | partial hit survived)", f(np.mean(dtc <= 5)))
    put("latency", "P(... within 10ms)", f(np.mean(dtc <= 10)))
    put("latency", "P(... within 100ms)", f(np.mean(dtc <= 100)))
    put("latency", "P(... within 1s)", f(np.mean(dtc <= 1000)))
    # same-millisecond multi-print sweeps: fraction of aggressive volume arriving <5 ms after previous aggr print on same side
    for sd, nm in ((1, "buys"), (-1, "sells")):
        tt = at[ok & (ad == sd)]
        put("latency", f"aggr_{nm}_frac_within_5ms_of_prev_same_dir", f(np.mean(np.diff(tt) < 5000)))

    # ---------------- Maker markout (key for passive strategy) ----------------
    sg = np.where(mk_side == 0, 1.0, -1.0)  # bid maker buys
    w = mk_q.astype(float)
    pre_idx = np.clip(mk_t // G - 1, 0, len(gt) - 1)
    mkt = {}
    for h in (0, 5, 50, 500, 1000, 5000, 30000, 60000, 300000):
        j = gi(mk_t + h * 1000) if h > 0 else gi(mk_t)
        mv = sg * (mid[j] - mk_px) / tick
        liq = np.where(mk_side == 0, bbf[j] - mk_px, mk_px - baf[j]) / tick
        row = {}
        for nm, m in (("all", np.ones(len(w), bool)), ("cleared_level(tail)", mk_cl == 1), ("non_clearing", mk_cl == 0),
                      ("taker_F", mk_tl == 1), ("taker_Gcross", mk_tl == 0)):
            row[nm] = [f(wavg(mv[m], w[m]), 3), f(wavg(liq[m], w[m]), 3)]
        mkt[str(h)] = row
    put("maker_markout", "per_lot_ticks_[mid,liquidation]_by_h_ms", mkt)
    put("maker_markout", "volume_share_cleared_level", f(w[mk_cl == 1].sum() / w.sum()))
    put("maker_markout", "maker_volume_per_s_per_side", f(w.sum() / T_s / 2, 2))
    # markout by own-side OBI before fill (grid point strictly before)
    own = np.where(mk_side == 0, obi1[pre_idx], -obi1[pre_idx])
    j5 = gi(mk_t + 5_000_000)
    j500 = gi(mk_t + 500_000)
    mv5 = sg * (mid[j5] - mk_px) / tick
    mv05 = sg * (mid[j500] - mk_px) / tick
    tbl = []
    bins = [-1.01, -0.8, -0.65, -0.5, -0.3, -0.1, 0.1, 0.3, 0.5, 0.65, 0.8, 1.01]
    for a, b in zip(bins[:-1], bins[1:]):
        m = (own >= a) & (own < b)
        if m.sum() < 50:
            continue
        tbl.append({"own_OBI1": f"[{a:.2f},{b:.2f})", "vol_share": f(w[m].sum() / w.sum(), 4),
                    "mo500ms": f(wavg(mv05[m], w[m]), 3), "mo5s": f(wavg(mv5[m], w[m]), 3)})
    put("maker_markout", "by_own_side_OBI1_prefill", tbl)

    # ---------------- H5: OBI -> adverse move within 50 ms ----------------
    k = 50_000 // G
    nxt_m = np.r_[mid[k:], np.full(k, np.nan)]
    dmv = nxt_m - mid
    tb_ = []
    for a, b in zip(bins[:-1], bins[1:]):
        m = two & (obi1 >= a) & (obi1 < b) & np.isfinite(dmv)
        if m.sum() < 100:
            continue
        mv = dmv[m]
        moved = mv != 0
        tb_.append({"OBI1": f"[{a:.2f},{b:.2f})", "time_share": f(m.mean() / two.mean(), 4),
                    "P(move)": f(moved.mean(), 4), "P(up|move)": f(np.mean(mv[moved] > 0), 4),
                    "E[dmid]": f(mv.mean() / tick, 4)})
    put("H5_obi", "OBI1_vs_mid_move_50ms", tb_)
    for nm, o_ in (("OBI1", obi1), ("OBI3", obi3)):
        put("H5_obi", f"corr_{nm}_vs_dmid_50ms", f(np.corrcoef(o_[two & np.isfinite(dmv)], dmv[two & np.isfinite(dmv)])[0, 1]))
    # spread==1 only (queue contest)
    m1 = two & (spr == tick) & np.isfinite(dmv)
    put("H5_obi", "corr_OBI1_vs_dmid_50ms_spread1", f(np.corrcoef(obi1[m1], dmv[m1])[0, 1]))

    # ---------------- H4: gamma calibration ----------------
    s2 = np.diff(samp(60000)).var() / 60
    put("H4_gamma", "sigma2_ticks2_per_s(60s)", f(s2))
    for qmax, dtar, tau in ((60, 1.0, 1.0), (60, 1.0, 10.0), (60, 0.5, 10.0)):
        g_ = dtar / (qmax * s2 * tau)
        put("H4_gamma", f"gamma*_Q{qmax}_D{dtar}_tau{tau}", {"gamma": f(g_, 5), "skew_ticks_per_lot": f(g_ * s2 * tau, 5)})

    with open(out, "w") as fh:
        json.dump(R, fh, indent=1)
    print(json.dumps(R, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:4])
