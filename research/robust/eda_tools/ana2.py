import numpy as np, pandas as pd, sys
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score as AUC, average_precision_score as AP
S = sys.argv[1]
g = pd.read_pickle(S + '/r2_grid.pkl'); jp = pd.read_pickle(S + '/r2_jumps.pkl')
g['mid'] = (g.bid + g.ask) / 2; g['spread'] = g.ask - g.bid
m = g.mid.values; n = len(m); H = 10
ex = np.full(n, np.nan); up = np.full(n, np.nan); dn = np.full(n, np.nan)
for i in range(n - H):
    w = m[i+1:i+H+1] - m[i]; up[i] = w.max(); dn[i] = w.min()
g['J'] = ((up >= 5) | (dn <= -5)).astype(float); g.loc[np.isnan(up), 'J'] = np.nan
g['dir'] = (np.abs(up) > np.abs(dn)).astype(float)
g['v30'] = g.mid.diff(10).pow(2).rolling(300).mean().pow(.5)
g['W'] = g.spread - g.spread.rolling(300).median()
g['logd1'] = np.log1p(g.b1 + g.a1); g['logd4'] = np.log1p(g.b4 + g.a4)
g['gapmax'] = g[['gapb', 'gapa']].max(axis=1)
g['imp340'] = g[['imb340', 'ima340']].max(axis=1); g['imp1500'] = g[['imb1500', 'ima1500']].max(axis=1)
g['canc_l'] = (g.l_canc_B + g.l_canc_A) / (g.b4 + g.a4 + 1); g['canc_s'] = (g.s_canc_B + g.s_canc_A) / (g.b4 + g.a4 + 1)
g['Rb'] = (g.l_exec_B + g.l_canc_B - g.l_add_B) / (g.b4 + 1); g['Ra'] = (g.l_exec_A + g.l_canc_A - g.l_add_A) / (g.a4 + 1)
g['Rmax'] = g[['Rb', 'Ra']].max(axis=1)
g['exec_l'] = (g.l_exec_B + g.l_exec_A) / (g.b4 + g.a4 + 1)
g = g.dropna(subset=['J', 'v30', 'W']).reset_index(drop=True)
half = g.t < 3000
q = g[g.v30 < 3.0]                       # where r2_gfl defense is OFF
print(f'quiet share {len(q)/len(g):.1%}, base jump rate quiet {q.J.mean():.4f} / hot {g[g.v30>=3].J.mean():.4f}')
print('\n== jump-risk AUC inside QUIET regime (half1 / half2), sign: higher=riskier')
feats = {'v30': 1, 'spread': 1, 'W': 1, 'logd1': -1, 'logd4': -1, 'gapmax': 1, 'imp340': 1, 'imp1500': 1,
         'canc_l': 1, 'canc_s': 1, 'Rmax': 1, 'exec_l': 1}
for c, sg in feats.items():
    a = [AUC(x.J, sg * x[c]) for x in (q[q.t < 3000], q[q.t >= 3000])]
    print(f'  {c:8s} {a[0]:.3f} / {a[1]:.3f}')
print('\n== lift in QUIET regime: P(jump next 1s) when condition holds (half1 | half2), n')
conds = {'spread>=2': q.spread >= 2, 'spread>=3': q.spread >= 3, 'imp340>=2': q.imp340 >= 2, 'imp340>=3': q.imp340 >= 3,
         'gapmax>=1': q.gapmax >= 1, 'gapmax>=2': q.gapmax >= 2, 'logd1 low10%': q.logd1 <= q.logd1.quantile(.1),
         'Rmax top5%': q.Rmax >= q.Rmax.quantile(.95), 'canc_s top5%': q.canc_s >= q.canc_s.quantile(.95),
         'v30 in [2,3)': q.v30 >= 2}
for k, c in conds.items():
    r = [(q[c & (q.t < 3000)].J.mean(), (c & (q.t < 3000)).sum()), (q[c & (q.t >= 3000)].J.mean(), (c & (q.t >= 3000)).sum())]
    print(f'  {k:14s} {r[0][0]:.3f} (n={r[0][1]:5d}) | {r[1][0]:.3f} (n={r[1][1]:5d})   time share {c.mean():.2%}')
print('\n== logistic, train half1 -> test half2, QUIET regime')
sets = {'vol': ['v30'], 'vol+spread+depth': ['v30', 'spread', 'W', 'logd1'],
        '+gaps/impact': ['v30', 'spread', 'W', 'logd1', 'gapmax', 'imp340', 'imp1500'],
        '+flows': ['v30', 'spread', 'W', 'logd1', 'gapmax', 'imp340', 'imp1500', 'canc_l', 'canc_s', 'Rmax', 'exec_l']}
tr, te = q[q.t < 3000], q[q.t >= 3000]
for k, F in sets.items():
    mu, sd = tr[F].mean(), tr[F].std() + 1e-9
    lr = LogisticRegression(max_iter=2000).fit((tr[F] - mu) / sd, tr.J)
    p = lr.predict_proba((te[F] - mu) / sd)[:, 1]
    print(f'  {k:18s} AUC {AUC(te.J, p):.3f}  AP {AP(te.J, p):.3f} (base {te.J.mean():.3f})')
print('\n== DIRECTION among quiet-regime jump windows (AUC, 0.5 = coin), half1 / half2; >0.5 means feature>0 -> up')
jq = q[q.J == 1].copy(); print('  n windows', len(jq), 'up share', round(jq.dir.mean(), 3))
dfe = {'qi1 (b1-a1)': (jq.b1 - jq.a1) / (jq.b1 + jq.a1 + 1), 'qi4': (jq.b4 - jq.a4) / (jq.b4 + jq.a4 + 1),
       'imp asym (imb-ima)': jq.imb340 - jq.ima340, 'gap asym (gapb-gapa)': jq.gapb - jq.gapa,
       'depletion asym (Rb-Ra)': jq.Rb - jq.Ra, 'exec flow (sells hit bid - buys lift ask)': jq.l_exec_B - jq.l_exec_A,
       'cancel asym (bid-ask)': jq.l_canc_B - jq.l_canc_A}
for k, x in dfe.items():
    a = [AUC(jq.dir[h], x[h]) for h in (jq.t < 3000, jq.t >= 3000)]
    print(f'  {k:42s} {a[0]:.3f} / {a[1]:.3f}')
# onsets: jump events while v30 < 3
jp['v30'] = np.interp(jp.t, g.t, g.v30)
on = jp[jp.v30 < 3]
print(f'\n== jump events >=3 ticks: {len(jp)}, of which in quiet regime (onsets) {len(on)}')
def around(log, ts, pre=1, post=3):
    p = pd.read_csv(log).set_index('elapsed_s').pnl
    tot = 0
    for t0 in ts:
        a, b = int(t0) - pre, int(t0) + post
        if a in p.index and b in p.index: tot += p[b] - p[a]
    return tot
for nm, lg in (('r2_gfl base (no defense)', 'logs/r2-gfl/pnl.csv'), ('r2_gfl defense (54k)', 'logs/r2def-final/pnl.csv'), ('koziol', 'logs/r2-koziol-ref/pnl.csv')):
    try:
        print(f'  {nm:26s} PnL [t-1s, t+3s] around onsets: {around(lg, on.t):9.0f} | around all jumps: {around(lg, jp.t):9.0f}')
    except Exception as e:
        print(nm, 'n/a', e)
