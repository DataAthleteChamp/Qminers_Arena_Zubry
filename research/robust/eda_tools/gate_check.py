import sys, numpy as np, pandas as pd
S = sys.argv[1]
for tag in ('r3', 'r2', 'r1', 's2'):
    a = np.load(f'{S}/{tag}_F2.pkl.arr.npz'); TS, BB, AA = a['TS'], a['BB'], a['AA']; MID = (BB + AA) / 2; D = pd.read_pickle(f'{S}/{tag}_F2.pkl')
    def at(tus): return np.clip(np.searchsorted(TS, tus, side='left') - 1, 0, len(TS) - 1)
    depth_sig = (D.depth >= 3) | ((D.depth >= 2) & (D.filled >= 600))
    big_only = (D.filled >= 800) & ~depth_sig & (D.depth >= 0)
    for nm, k in (('depth-rule', depth_sig), ('big-only', big_only)):
        g = D[k]; 
        if len(g) < 5: print(f'{tag} {nm}: n={len(g)}'); continue
        m0 = MID[at(g.t.values + 1)]; m1 = MID[at(g.t.values + 1_000_000)]
        cont = g.sg.values * (m1 - m0)                       # gross mid continuation over the next 1 s
        # rolling mean over the last 40 signals
        rm = pd.Series(cont).rolling(40, min_periods=40).mean().dropna()
        print(f'{tag} {nm:10s}: n={len(g):5d} mean cont 1s {cont.mean():+.2f} | net2s {g.n2.mean():+.2f} | rolling-40 mean: min {rm.min():+.2f} median {rm.median():+.2f} max {rm.max():+.2f}  share(<0.5) {(rm<0.5).mean():.0%}' if len(rm) else f'{tag} {nm}: n={len(g)} cont {cont.mean():+.2f}')
