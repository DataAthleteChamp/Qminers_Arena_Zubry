import numpy as np, pandas as pd, sys
from sklearn.metrics import roc_auc_score as AUC
g = pd.read_pickle(sys.argv[1] + '/r2_grid.pkl'); m = ((g.bid + g.ask) / 2).values; t = g.t.values; n = len(m)
H = 10; up = np.full(n, np.nan); dn = np.full(n, np.nan)
for i in range(n - H):
    w = m[i+1:i+H+1] - m[i]; up[i] = w.max(); dn[i] = w.min()
J = ((up >= 5) | (dn <= -5)).astype(float)
s = pd.Series(m); tr = s.diff().abs()
v30 = s.diff(10).pow(2).rolling(300).mean().pow(.5)
for N in (20, 100):  # 20 x 100ms = 2 s (doc), 100 = 10 s
    sig = s.rolling(N).std(ddof=0); atr = tr.rolling(N).mean()
    S = (2 * sig) / (1.5 * atr)
    on = (S < 1.0); fire = (~on) & on.shift(1, fill_value=False)
    rng = s.rolling(N).max() - s.rolling(N).min(); chop = 100 * np.log10(tr.rolling(N).sum() / rng) / np.log10(N)
    fire15 = fire.rolling(15, min_periods=1).max().astype(bool)  # fire valid 1.5 s
    slope = s.diff(N)
    df = pd.DataFrame({'J': J, 'v30': v30, 'S': S, 'chop': chop, 'on': on, 'fire15': fire15, 'slope': slope, 'up': up, 'dn': dn, 't': t}).iloc[:n-H].replace([np.inf, -np.inf], np.nan).dropna()
    q = df[df.v30 < 3]
    print(f'== N={N} ({N/10:.0f} s)  base P(jump) all {df.J.mean():.3f}, quiet {q.J.mean():.3f}')
    print(f'   squeeze ON share {df.on.mean():.1%}: P(jump|on) {df[df.on].J.mean():.3f} | quiet {q[q.on].J.mean():.3f}')
    print(f'   fire<=1.5s share {df.fire15.mean():.1%}: P(jump|fire) {df[df.fire15].J.mean():.3f} | quiet {q[q.fire15].J.mean():.3f}')
    for c, sg in (('S', 1), ('chop', -1)):
        print(f'   AUC jump {c} (sign {sg:+d}): all {AUC(df.J, sg*df[c]):.3f}  quiet h1/h2 {AUC(q[q.t<3000].J, sg*q[q.t<3000][c]):.3f}/{AUC(q[q.t>=3000].J, sg*q[q.t>=3000][c]):.3f}   (v30 quiet h1/h2 {AUC(q[q.t<3000].J, q[q.t<3000].v30):.3f}/{AUC(q[q.t>=3000].J, q[q.t>=3000].v30):.3f})')
    for lo, hi in ((0, 38.2), (38.2, 61.8), (61.8, 1e9)):
        k = (q.chop >= lo) & (q.chop < hi)
        print(f'   quiet CHOP in [{lo},{hi}): share {k.mean():.1%}  P(jump) {q[k].J.mean():.3f}')
    f = df[df.fire15 & (df.J == 1) & (df.slope != 0)]
    d = np.sign(np.where(f.up.abs() > f.dn.abs(), 1, -1)); acc = (np.sign(f.slope) == d).mean()
    print(f'   direction after fire (slope): {acc:.1%} n={len(f)}')
from sklearn.linear_model import LogisticRegression
s2 = s; N = 20
sig = s2.rolling(N).std(ddof=0); atr = tr.rolling(N).mean(); Sx = (2*sig)/(1.5*atr)
rng = s2.rolling(N).max()-s2.rolling(N).min(); chop = 100*np.log10(tr.rolling(N).sum()/rng)/np.log10(N)
spread = (g.ask-g.bid).values; logd = np.log1p(g.b1+g.a1).values
d = pd.DataFrame({'J': J, 'v30': v30, 'S': Sx, 'chop': chop, 'spread': spread, 'logd': logd, 't': t}).iloc[:n-H].replace([np.inf,-np.inf],np.nan)
d[['S','chop']] = d[['S','chop']].fillna(0); d = d.dropna(); q = d[d.v30 < 3]
tr_, te_ = q[q.t < 3000], q[q.t >= 3000]
for F in (['v30'], ['v30','S','chop'], ['v30','spread','logd'], ['v30','spread','logd','S','chop']):
    mu, sd = tr_[F].mean(), tr_[F].std()+1e-9
    p = LogisticRegression(max_iter=2000).fit((tr_[F]-mu)/sd, tr_.J).predict_proba((te_[F]-mu)/sd)[:,1]
    print(f'   quiet OOS {"+".join(F):28s} AUC {AUC(te_.J, p):.3f}')
print('   S thresholds (quiet): share, P(jump) half1 | half2')
for th in (1.0, 1.5, 2.0, 2.5, 3.0):
    k1 = tr_.S >= th; k2 = te_.S >= th
    print(f'   S>={th}: {(q.S>=th).mean():.1%}  {tr_[k1].J.mean():.3f} | {te_[k2].J.mean():.3f}')
for th in (30, 40, 50):
    k1 = tr_.chop >= th; k2 = te_.chop >= th
    print(f'   CHOP>={th}: {(q.chop>=th).mean():.1%}  {tr_[k1].J.mean():.3f} | {te_[k2].J.mean():.3f}')
