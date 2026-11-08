import numpy as np, pandas as pd, sys
S = sys.argv[1]
g = pd.read_pickle(S + '/r2_grid.pkl'); g['mid'] = (g.bid + g.ask) / 2
T = g.t.values; M = g.mid.values
v30 = g.mid.diff(10).pow(2).rolling(300).mean().pow(.5).values
def ix(ts): return np.clip(np.searchsorted(T, ts, side='right') - 1, 0, len(T) - 1)
tr = pd.read_csv('logs/r2def-final/trades.csv', usecols=['timestamp_us', 'price', 'taker_side', 'quantity', 'taker_owner', 'maker_owner'])
u = tr[tr.maker_owner == 'user'].copy()
u['s'] = np.where(u.taker_side == 'A', 1, -1)          # we bought if taker sold
t = u.timestamp_us.values / 1e6; i = ix(t - 0.001)       # book state just before the fill
u['calm'] = v30[i] < 3
own = np.where(u.s == 1, g.b1.values[i], g.a1.values[i]); opp = np.where(u.s == 1, g.a1.values[i], g.b1.values[i])
u['own_d'] = own; u['opp_d'] = opp; u['spread'] = (g.ask - g.bid).values[i]
u['qi_own'] = (own - opp) / (own + opp + 1)          # >0: our side heavier (we are the thick side)
u['mom1'] = u.s * (M[i] - M[ix(t - 1.0)])               # >0: price moving in our favour before the fill
u['mom5'] = u.s * (M[i] - M[ix(t - 5.0)])
u['gap_own'] = np.where(u.s == 1, g.gapb.values[i], g.gapa.values[i])
for h in (0.2, 1, 5):
    u[f'mo{h}'] = u.s * (M[ix(t + h)] - u.price.values)
u['w'] = u.quantity
cal = u[u.calm]
print(f'fills {len(u)} (calm {len(cal)}), lots {u.w.sum()}')
for h in (0.2, 1, 5):
    print(f'  markout +{h}s per lot: all {np.average(u[f"mo{h}"], weights=u.w):+.3f}  calm {np.average(cal[f"mo{h}"], weights=cal.w):+.3f}')
def tab(col, bins=None, q=5):
    d = cal.copy()
    d['b'] = pd.cut(d[col], bins) if bins is not None else pd.qcut(d[col], q, duplicates='drop')
    r = d.groupby('b', observed=True).apply(lambda x: pd.Series({'n': len(x), 'lots': x.w.sum(), 'mo1': np.average(x['mo1'], weights=x.w), 'mo5': np.average(x['mo5'], weights=x.w), 'mo1_total': (x['mo1'] * x.w).sum()}))
    print(f'-- {col}'); print(r.round(3).to_string())
tab('own_d'); tab('opp_d'); tab('qi_own'); tab('spread', bins=[0, 1, 2, 100]); tab('mom1'); tab('mom5'); tab('gap_own', bins=[-1, 0, 1, 100])
