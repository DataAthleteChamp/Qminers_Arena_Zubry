import sys, numpy as np, pandas as pd
S = sys.argv[1]
a = np.load(f'{S}/r3_F2.pkl.arr.npz'); TS, BB, AA = a['TS'], a['BB'], a['AA']; D = pd.read_pickle(f'{S}/r3_F2.pkl')
def at(tus): return np.clip(np.searchsorted(TS, tus, side='left') - 1, 0, len(TS) - 1)
sig = D[(D.depth >= 3) | ((D.depth >= 2) & (D.filled >= 300))].copy()
ka = at(sig.t.values + 5000); sig['sp_act'] = AA[ka] - BB[ka]
# spread right after the event itself (what the strategy sees in the same callback)
ke = at(sig.t.values + 1); sig['sp_evt'] = AA[ke] - BB[ke]
print(f'sweep signals {len(sig)}; spread at action time distribution: {sig.sp_act.value_counts().sort_index().head(6).to_dict()}')
for col in ('sp_evt', 'sp_act'):
    for lbl, k in ((f'{col} == 1', sig[col] == 1), (f'{col} == 2', sig[col] == 2), (f'{col} >= 3', sig[col] >= 3)):
        g = sig[k]
        if len(g) < 10: continue
        print(f'  {lbl:12s} n={len(g):4d}  net/lot  1s {g["n1"].mean():+.2f}  2s {g["n2"].mean():+.2f}  5s {g["n5"].mean():+.2f}   2s halves {g[g.t<3e9]["n2"].mean():+.2f}/{g[g.t>=3e9]["n2"].mean():+.2f}  x100 lots total 2s {100*g["n2"].sum():,.0f}')
