import sys, numpy as np, pandas as pd
S = sys.argv[1]
a = np.load(f'{S}/r3_F2.pkl.arr.npz'); TS, BB, AA = a['TS'], a['BB'], a['AA']; D = pd.read_pickle(f'{S}/r3_F2.pkl')
ok = ~(np.isnan(BB) | np.isnan(AA)); idx = np.where(ok)[0]
def at(tus): return np.clip(np.searchsorted(TS, tus, side='left') - 1, 0, len(TS) - 1)
# --- doc definition: best bid AND best ask both moved >= 4 ticks same direction within 50 ms (trigger at first such event), 1 s quiet
j50 = at(TS - 50000)
dB = BB - BB[j50]; dA = AA - AA[j50]
up = ok & (dB >= 4) & (dA >= 4); dn = ok & (dB <= -4) & (dA <= -4)
cand = np.where(up | dn)[0]; ep = []; last = -1e12
for k in cand:
    if TS[k] - last > 1e6: ep.append(k)
    last = TS[k]
ep = np.array(ep); dirn = np.where(up[ep], 1, -1)
print(f'episodes (doc definition): {len(ep)} (up {np.sum(dirn>0)}, down {np.sum(dirn<0)})   doc: 237 (122/115)')
# time from first move of the 50 ms window to trigger
t0 = np.array([TS[j50[k] + 1] if j50[k] + 1 < len(TS) else TS[k] for k in ep]); print(f'median trigger delay {np.median((TS[ep]-t0)/1000):.0f} ms (doc 16)')
# F in the same direction in [t-50ms, trigger]
Ft = D.t.values; Fs = D.sg.values
cov = np.array([np.any((Ft >= TS[k] - 50000 - 20000) & (Ft <= TS[k]) & (Fs == d)) for k, d in zip(ep, dirn)]); print(f'share with same-direction F in window: {cov.mean():.0%} (doc 94%)')
# --- follow trade: enter at t+5ms at the touch, exit after h (+5ms) at the opposite touch
ka = at(TS[ep] + 5000); sp_in = AA[ka] - BB[ka]; res = {}
for h in (0.1, 0.5, 1, 2, 5, 10, 30):
    ke = at(TS[ep] + 5000 + int(h * 1e6) + 5000)
    entry = np.where(dirn > 0, AA[ka], BB[ka]); ex = np.where(dirn > 0, BB[ke], AA[ke]); r = dirn * (ex - entry); res[h] = r
    h1 = TS[ep] < 3e9
    print(f'  h={h:5.1f}s net/lot {np.nanmean(r):+.2f}  t={np.nanmean(r)/(np.nanstd(r, ddof=1)/np.sqrt(len(r))):+.1f}  halves {np.nanmean(r[h1]):+.2f}/{np.nanmean(r[~h1]):+.2f}')
print('  (doc: 0.1s -0.65, 0.5s +0.93, 1s +1.73, 2s +2.26, 5s +1.81, 10s +0.62, 30s +0.79; halves +1.63/+1.82 at 2s)')
r2 = res[2]; print(f'  spread at entry >1: n={np.sum(sp_in>1)}, net 2 s {np.nanmean(r2[sp_in>1]):+.2f}; spread==1: {np.nanmean(r2[sp_in==1]):+.2f}')
# --- how many of these episodes does our observable sweep-depth rule already cover?
sig = D[(D.depth >= 3) | ((D.depth >= 2) & (D.filled >= 300))]
cov2 = np.array([np.any((sig.t.values >= TS[k] - 70000) & (sig.t.values <= TS[k] + 5000) & (sig.sg.values == d)) for k, d in zip(ep, dirn)])
print(f'episodes covered by our observable sweep signal (depth rule, -70..+5 ms): {cov2.mean():.0%}; net 2 s covered {np.nanmean(r2[cov2]):+.2f} (n={cov2.sum()}), uncovered {np.nanmean(r2[~cov2]):+.2f} (n={(~cov2).sum()}) se {np.nanstd(r2[~cov2], ddof=1)/np.sqrt((~cov2).sum()):.2f}')
print(f'our sweep signals total {len(sig)}; fraction inside doc-jump windows: {np.mean([np.any(np.abs(TS[ep]-t)<80000) for t in sig.t.values]):.0%}')
# --- doc section 3: net by F aggressiveness bucket (spread 1 at entry), tape-only quantity
d3 = D[(D.spread == 1)]
print('-- doc §3 table (H=2 s, spread==1 before F): net by aggressiveness [doc: 3 -> ~+0.7..1.8; 4 -> +1.3..2.0; >=5 -> +2.3..3.4]')
for lo, hi in ((3, 3), (4, 4), (5, 99)):
    g = d3[(d3.aggr >= lo) & (d3.aggr <= hi)]; print(f'   aggr {lo}-{hi if hi<99 else "+"}: n={len(g)} net2s {g["n2"].mean():+.2f} se {g["n2"].std()/np.sqrt(len(g)):.2f}')
