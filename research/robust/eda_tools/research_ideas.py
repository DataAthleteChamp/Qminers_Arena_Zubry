import sys, numpy as np, pandas as pd
S = sys.argv[1]
def at(TS, tus): return np.clip(np.searchsorted(TS, tus, side='left') - 1, 0, len(TS) - 1)
for tag in ('r3', 'r2', 'r1', 's2'):
    a = np.load(f'{S}/{tag}_F2.pkl.arr.npz'); TS, BB, AA = a['TS'], a['BB'], a['AA']; D = pd.read_pickle(f'{S}/{tag}_F2.pkl').reset_index(drop=True)
    D = D[D.depth >= 0].reset_index(drop=True)          # executed F only (observable)
    t = D.t.values / 1e6; sg = D.sg.values
    depth_sig = (D.depth >= 3) | ((D.depth >= 2) & (D.filled >= 600)) | (D.filled >= 800)
    # ---- A: run of same-direction F (metaorder / back-running)
    run = np.zeros(len(D), int); cnt = np.zeros(len(D)); sl = np.zeros(len(D))
    j = 0
    for i in range(len(D)):
        while t[j] < t[i] - 3.0: j += 1
        w = slice(j, i + 1)
        same = (sg[w] == sg[i]); cnt[i] = same.sum() - (~same).sum()          # signed count of F in last 3 s, in direction of F i
        sl[i] = (sg[w] * D.filled.values[w]).sum() * sg[i]                    # signed lots, in F i direction
    D['cnt'] = cnt; D['sl'] = sl
    print(f'===== {tag}: executed F {len(D)}; baseline follow net/lot 2 s (all executed F, not in depth/big signal): {D[~depth_sig].n2.mean():+.2f}')
    rest = D[~depth_sig]
    for lo, hi in ((-99, 0), (1, 3), (4, 6), (7, 10), (11, 999)):
        k = rest[(rest.cnt >= lo) & (rest.cnt <= hi)]
        if len(k) >= 30: print(f'   A: signed F count in 3 s in [{lo},{hi}]: n={len(k):6d} net 1s {k.n1.mean():+.2f} 2s {k.n2.mean():+.2f} 5s {k.n5.mean():+.2f}  halves(2s) {k[k.t<3e9].n2.mean():+.2f}/{k[k.t>=3e9].n2.mean():+.2f}')
    for q in (500, 1500, 3000):
        k = rest[rest.sl >= q]
        if len(k) >= 30: print(f'   A: signed lots in 3 s >= {q}: n={len(k):6d} net 2s {k.n2.mean():+.2f} 5s {k.n5.mean():+.2f}  halves {k[k.t<3e9].n2.mean():+.2f}/{k[k.t>=3e9].n2.mean():+.2f}')
    # ---- B/C: drift-burst statistic T on 1 s mid returns; mu: mean of last 5 s returns, sigma: RMS over last 25 s
    MID = (BB + AA) / 2; grid = np.arange(0, TS[-1] / 1e6, 1.0); gi = at(TS, (grid * 1e6).astype(np.int64)); m = MID[gi]
    r = np.r_[0, np.diff(m)]; mu = pd.Series(r).rolling(5).mean().values; sd = pd.Series(r).pow(2).rolling(25).mean().pow(.5).values
    T = np.sqrt(5) * mu / np.where(sd > 0, sd, np.nan)
    ok = ~np.isnan(T); first = np.where(ok & (np.abs(T) >= 3.0) & ~np.r_[False, (np.abs(np.nan_to_num(T)) >= 3.0)[:-1]])[0]
    print(f'   B/C: drift bursts (|T|>=3, first crossing): {len(first)}')
    BBg, AAg = BB[gi], AA[gi]
    for h in (1, 5, 10, 30, 60, 120, 300):
        res_f = []; res_x = []
        for k in first:
            if k + 1 + h >= len(grid): continue
            d = np.sign(T[k]); e0 = AAg[k + 1] if d > 0 else BBg[k + 1]; ex = BBg[k + 1 + h] if d > 0 else AAg[k + 1 + h]
            res_f.append(d * (ex - e0))
            d2 = -d; e0b = AAg[k + 1] if d2 > 0 else BBg[k + 1]; exb = BBg[k + 1 + h] if d2 > 0 else AAg[k + 1 + h]
            res_x.append(d2 * (exb - e0b))
        rf, rx = np.array(res_f), np.array(res_x)
        if len(rf) > 5: print(f'      h={h:3d}s FOLLOW {np.nanmean(rf):+6.2f} ± {np.nanstd(rf)/np.sqrt(len(rf)):.2f} | FADE {np.nanmean(rx):+6.2f} ± {np.nanstd(rx)/np.sqrt(len(rx)):.2f}  (n={len(rf)})')
