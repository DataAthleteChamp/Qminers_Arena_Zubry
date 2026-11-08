import sys, numpy as np, pandas as pd
D = pd.read_pickle(sys.argv[1] + '/r3_F2.pkl'); D = D[D.depth >= 0]
bins = [0, 50, 150, 300, 600, 1200, 1e9]
print('net per lot at H=2 s (cross both ways); halves; n   [taken today: depth>=3, or depth>=2 & filled>=300]')
for dep in (0, 1, 2, 3):
    g = D[D.depth == dep] if dep < 3 else D[D.depth >= 3]
    for lo, hi in zip(bins[:-1], bins[1:]):
        k = g[(g.filled > lo) & (g.filled <= hi)]
        if len(k) < 40: continue
        h1 = k[k.t < 3e9].n2.mean(); h2 = k[k.t >= 3e9].n2.mean()
        print(f'depth {"3+" if dep==3 else dep}: filled ({lo:>5.0f},{hi:>10.0f}] n={len(k):6d} net2s {k.n2.mean():+.2f} se {k.n2.std()/np.sqrt(len(k)):.2f} halves {h1:+.2f}/{h2:+.2f}  x100 total {100*k.n2.sum():>10,.0f}')
