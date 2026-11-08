"""Jump anatomy on the event-level replay (jump_events.py output).

Episode definition (causal, detectable by a strategy at the triggering event):
  t0 = first event at which |mid(t0) - mid(t0 - W)| >= J, mid taken from two-sided book states.
  After an episode, the next one can start only after Q seconds without a trigger.
Reaction model: a strategy sees the t0 event, its order activates at t0 + 5 ms against the book
state after the last event < t0 + 5 ms (official latency rule). Entry = opposite best then,
exit = opposite best (liquidation) or mid at entry time + h.

Usage: uv run python research/round3/eda/jump_anatomy.py <events.npz> <out.json> [J=5] [W_ms=50]
"""

from __future__ import annotations

import json
import sys

import numpy as np

LAT = 5_000


def f(x, n=3):
    return None if x is None or not np.isfinite(x) else round(float(x), n)


def auc(score, label):
    o = np.argsort(score, kind="mergesort")
    r = np.empty(len(score))
    r[o] = np.arange(1, len(score) + 1)
    # average ranks for ties
    s_sorted = score[o]
    _, start, cnt = np.unique(s_sorted, return_index=True, return_counts=True)
    for st, c in zip(start, cnt):
        if c > 1:
            r[o[st:st + c]] = st + (c + 1) / 2
    n1 = label.sum()
    n0 = len(label) - n1
    return (r[label].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)


def main(path, out, J=5.0, W_ms=50):
    J = float(J)
    W = int(W_ms) * 1000
    z = np.load(path)
    t = z["t"]
    two = (z["bb"] > 0) & (z["ba"] > 0)
    # keep last-known two-sided quotes (forward fill)
    idx = np.where(two, np.arange(len(t)), 0)
    np.maximum.accumulate(idx, out=idx)
    first = np.argmax(two)
    idx[:first] = first
    bb = z["bb"][idx].astype(float)
    ba = z["ba"][idx].astype(float)
    mid = (bb + ba) / 2
    T = t[-1] / 1e6
    kind, side, traded, dep, thr, vol = (z[k] for k in ("kind", "side", "traded", "dep", "thr", "vol"))
    vb1, va1, vb2, va2, gb, ga, nb, na = (z[k] for k in ("vb1", "va1", "vb2", "va2", "gb", "ga", "nb", "na"))

    def at(times):  # state after last event with time < times  (activation rule)
        return np.clip(np.searchsorted(t, times, side="left") - 1, 0, len(t) - 1)

    def upto(times):  # state after last event with time <= times
        return np.clip(np.searchsorted(t, times, side="right") - 1, 0, len(t) - 1)

    # trigger: |mid(i) - mid(state at t_i - W)| >= J
    ref = mid[upto(t - W)]
    dm = mid - ref
    trig = np.abs(dm) >= J
    ti = np.where(trig)[0]
    Q = 1_000_000
    eps = []
    last = -10**18
    for i in ti:
        if t[i] - last > Q:
            eps.append(i)
        last = t[i]
    eps = np.array(eps)
    R = {"params": {"J_ticks": J, "W_ms": W_ms, "quiet_s": Q / 1e6}, "n_episodes": len(eps),
         "per_100s": f(len(eps) / T * 100, 2)}
    d0 = np.sign(dm[eps])
    R["up_share"] = f(np.mean(d0 > 0))

    # inter-arrival / clustering
    te = t[eps] / 1e6
    ia = np.diff(te)
    R["interarrival_s_q10_50_90_mean_cv"] = [f(np.quantile(ia, q), 2) for q in (0.1, 0.5, 0.9)] + [f(ia.mean(), 2), f(ia.std() / ia.mean(), 2)]
    R["P(next_episode_within_10s)"] = f(np.mean(ia < 10))
    R["poisson_P(within_10s)_same_rate"] = f(1 - np.exp(-10 / ia.mean()))
    R["episodes_per_600s_window"] = np.bincount((te // 600).astype(int), minlength=10).tolist()
    R["same_direction_as_previous_episode"] = f(np.mean(d0[1:] == d0[:-1]))

    # size & speed: move measured from pre-state (t0 - W) to t0 + h
    pre = upto(t[eps] - W)
    pre_mid = mid[pre]
    size = {}
    for h in (0, 5, 50, 200, 1000, 5000, 30000, 60000, 300000):
        j = upto(t[eps] + h * 1000)
        x = d0 * (mid[j] - pre_mid)
        size[str(h)] = [f(np.median(x), 2), f(x.mean(), 2), f(np.quantile(x, 0.9), 1)]
    R["signed_move_from_pre_median_mean_q90_by_h_ms"] = size
    # how many events does the triggering move take, and how much is in the single largest event
    nev, frac1, dur = [], [], []
    for e, p in zip(eps, pre):
        seg = mid[p:e + 1]
        steps = np.diff(seg) * d0[np.searchsorted(eps, e)]
        tot = mid[e] - mid[p]
        nev.append(e - p)
        frac1.append(np.max(np.abs(np.diff(seg))) / max(abs(tot), 1e-9) if len(seg) > 1 else 1.0)
        # time from first event that moved mid in jump direction to t0
        mv = np.where(steps > 0)[0]
        dur.append((t[e] - t[p + 1 + mv[0]]) / 1e3 if len(mv) else 0.0)
    nev, frac1, dur = map(np.array, (nev, frac1, dur))
    R["events_in_window_median"] = f(np.median(nev), 1)
    R["largest_single_event_share_of_move_q50_q90"] = [f(np.median(frac1)), f(np.quantile(frac1, 0.9))]
    R["share_single_event_jumps(>=80%_in_one_event)"] = f(np.mean(frac1 >= 0.8))
    R["build_up_ms_first_move_to_trigger_q50_q90"] = [f(np.median(dur), 2), f(np.quantile(dur, 0.9), 2)]
    R["share_build_up_lt_5ms"] = f(np.mean(dur < 5))

    # cause: events in (pre, e]
    cause = {"F_traded_with_dir": [], "F_n": [], "cancel_vol_retreat_side": [], "max_thr": [], "depleted_levels": []}
    for e, p, dd in zip(eps, pre, d0):
        sl = slice(p + 1, e + 1)
        k, s, tr, dp, th, vv = kind[sl], side[sl], traded[sl], dep[sl], thr[sl], vol[sl]
        aggr_side = 0 if dd > 0 else 1  # up move: buys (side 0) hit asks
        fm = (k == 1) & (s == aggr_side)
        cause["F_traded_with_dir"].append(tr[fm].sum())
        cause["F_n"].append(fm.sum())
        retreat = 1 if dd > 0 else 0  # up move: asks retreat
        cause["cancel_vol_retreat_side"].append(vv[(k == 2) & (s == retreat)].sum())
        cause["max_thr"].append(th[fm].max() if fm.any() else 0)
        cause["depleted_levels"].append(dp[fm].sum())
    cz = {k: np.array(v) for k, v in cause.items()}
    R["cause_share_with_F_in_dir"] = f(np.mean(cz["F_n"] > 0))
    R["cause_share_F_absent_cancel_driven"] = f(np.mean((cz["F_n"] == 0) & (cz["cancel_vol_retreat_side"] > 0)))
    R["F_traded_in_window_q50_q90"] = [f(np.median(cz["F_traded_with_dir"]), 0), f(np.quantile(cz["F_traded_with_dir"], 0.9), 0)]
    R["max_F_limit_ticks_through_q50_q90"] = [f(np.median(cz["max_thr"]), 0), f(np.quantile(cz["max_thr"], 0.9), 0)]
    R["levels_depleted_q50_q90"] = [f(np.median(cz["depleted_levels"]), 0), f(np.quantile(cz["depleted_levels"], 0.9), 0)]

    # precursors: state just before the window (pre) vs unconditional (5ms grid)
    gtimes = np.arange(W, t[-1], 5_000)
    g = upto(gtimes)
    gmid = mid[g]
    # causal features on grid
    def feats(ix, tt):
        thin_side = np.minimum(vb1[ix] + vb2[ix], va1[ix] + va2[ix])
        sp = ba[ix] - bb[ix]
        m1 = mid[upto(tt - 1_000_000)]
        m200 = mid[upto(tt - 200_000)]
        rv = np.abs(mid[ix] - m1)
        mom = np.abs(mid[ix] - m200)
        gap = np.maximum(gb[ix], ga[ix])
        lev = np.minimum(nb[ix], na[ix])
        return {"spread": sp, "-thin_L1L2": -thin_side, "abs_dmid_1s": rv, "abs_dmid_200ms": mom, "max_gap_L1_L2": gap, "-min_levels": -lev}
    # label: an episode trigger in (tt+5ms, tt+55ms]  (actionable after latency)
    lab = np.zeros(len(gtimes), bool)
    for e in eps:
        lo = np.searchsorted(gtimes, t[e] - 55_000, side="left")
        hi = np.searchsorted(gtimes, t[e] - 5_000, side="left")
        lab[lo:hi] = True
    # also label for any trigger (not just episode starts)
    F = feats(g, gtimes)
    R["precursor_label_rate"] = f(lab.mean(), 5)
    au = {}
    for k_, v in F.items():
        au[k_] = f(auc(v.astype(float), lab))
    R["precursor_AUC_trigger_in_next_5_55ms"] = au
    # trailing-hour-free regime: time since last episode
    tse = np.full(len(gtimes), 1e9)
    j = np.searchsorted(t[eps], gtimes, side="right") - 1
    ok = j >= 0
    tse[ok] = (gtimes[ok] - t[eps][j[ok]]) / 1e6
    lab_any = np.zeros(len(gtimes), bool)
    for e in eps:
        lo = np.searchsorted(gtimes, t[e] - 10_000_000, side="left")
        hi = np.searchsorted(gtimes, t[e] - 5_000, side="left")
        lab_any[lo:hi] = True
    R["AUC_-time_since_last_episode_vs_episode_in_next_10s"] = f(auc(-tse, lab_any))
    R["P(episode_in_next_10s | last_episode<30s_ago)"] = f(lab_any[tse < 30].mean())
    R["P(episode_in_next_10s | last_episode>300s_ago)"] = f(lab_any[tse > 300].mean())

    # reaction trades: follow the jump direction (momentum) and fade it (reversion), 1 lot
    ent = at(t[eps] + LAT)
    e_buy = ba[ent]
    e_sell = bb[ent]
    entry_follow = np.where(d0 > 0, e_buy, e_sell)
    entry_fade = np.where(d0 > 0, e_sell, e_buy)
    re = {}
    half = t[eps] < (t[-1] / 2)
    for h in (50, 200, 1000, 5000, 30000, 60000, 300000):
        x = at(t[eps] + LAT + h * 1000 + LAT)  # exit order also pays latency
        liq_follow = np.where(d0 > 0, bb[x] - entry_follow, entry_follow - ba[x])
        liq_fade = np.where(d0 > 0, entry_fade - ba[x], bb[x] - entry_fade)
        midx = d0 * (mid[x] - mid[ent])
        row = {}
        for nm, v in (("follow_liq", liq_follow), ("fade_liq", liq_fade), ("mid_cont_after_entry", midx)):
            row[nm] = {"mean": f(v.mean(), 2), "se": f(v.std(ddof=1) / np.sqrt(len(v)), 2), "median": f(np.median(v), 2),
                       "win": f(np.mean(v > 0), 2), "h1": f(v[half].mean(), 2), "h2": f(v[~half].mean(), 2)}
        re[str(h)] = row
    R["reaction_1lot_after_5ms_latency_ticks"] = re
    # maker damage: market F volume traded against the retreating side in (t0-W, t0+50ms]
    dmg = []
    for e, p, dd in zip(eps, pre, d0):
        hi = upto(t[e] + 50_000)
        sl = slice(p + 1, hi + 1)
        aggr_side = 0 if dd > 0 else 1
        m = (kind[sl] == 1) & (side[sl] == aggr_side)
        dmg.append(traded[sl][m].sum())
    dmg = np.array(dmg)
    R["F_volume_hitting_retreating_side_per_episode_q50_q90"] = [f(np.median(dmg), 0), f(np.quantile(dmg, 0.9), 0)]
    sz = d0 * (mid[upto(t[eps] + 1_000_000)] - pre_mid)
    R["stale_touch_quote_loss_per_lot_if_filled(median_move_1s)"] = f(np.median(sz), 2)

    with open(out, "w") as fh:
        json.dump(R, fh, indent=1)
    print(json.dumps(R, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:])
