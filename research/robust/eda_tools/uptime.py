import sys; S = sys.argv[1]
import pandas as pd, numpy as np
e = pd.read_csv('logs/r2def-final/events.csv', dtype={'order_id': str, 'side': str})
u = e[e.source == 'user'].copy()
tr = pd.read_csv('logs/r2def-final/trades.csv', usecols=['timestamp_us', 'quantity', 'taker_side', 'maker_owner'])
f = tr[tr.maker_owner == 'user']
g = pd.read_pickle(S + '/r2_grid.pkl'); g['mid'] = (g.bid + g.ask) / 2
v30 = g.mid.diff(10).pow(2).rolling(300).mean().pow(.5).values; T = g.t.values
rows = []
for side in ('A', 'B'):
    a = u[(u.operation == 'add') & (u.side == side)][['timestamp_us', 'quantity']].assign(d=lambda x: x.quantity)
    c = u[(u.operation == 'cancel') & (u.side == side)][['timestamp_us', 'quantity']].assign(d=lambda x: -x.quantity)
    ff = f[f.taker_side == ('B' if side == 'A' else 'A')][['timestamp_us', 'quantity']].assign(d=lambda x: -x.quantity)
    ev = pd.concat([a[['timestamp_us', 'd']], c[['timestamp_us', 'd']], ff[['timestamp_us', 'd']]]).sort_values('timestamp_us', kind='stable')
    ev = ev.groupby('timestamp_us', sort=True).d.sum()
    live = ev.cumsum()
    rows.append((side, live))
    ts = live.index.values / 1e6; dur = np.diff(np.append(ts, 6000.0)); on = live.values > 0
    hot = v30[np.clip(np.searchsorted(T, ts, side='right') - 1, 0, len(T) - 1)] >= 3
    print(f'side {side}: live qty>0 {np.sum(dur[on]) / 6000:.1%} of time | calm: {np.sum(dur[on & ~hot]) / np.sum(dur[~hot]):.1%} | hot: {np.sum(dur[on & hot]) / max(np.sum(dur[hot]), 1e-9):.1%}')
    gaps = []; start = None
    for t_, q in zip(ts, live.values):
        if q <= 0 and start is None: start = t_
        elif q > 0 and start is not None: gaps.append(t_ - start); start = None
    gaps = np.array(gaps); 
    print(f'   empty spells: {len(gaps)}, median {np.median(gaps)*1000:.0f} ms, mean {gaps.mean()*1000:.0f} ms, share<50ms {np.mean(gaps<0.05):.0%}')
