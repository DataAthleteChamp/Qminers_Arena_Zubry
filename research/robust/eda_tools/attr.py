import pandas as pd, numpy as np
a = pd.read_csv('logs/r2def-final/pnl.csv'); b = pd.read_csv('logs/r2-koziol-ref/pnl.csv')
t = pd.read_csv('logs/r2def-final/trades.csv', usecols=['timestamp_us','price'])
t['s'] = (t.timestamp_us // 1_000_000).astype(int)
px = t.groupby('s').price.last().reindex(range(6001)).ffill()
d = px.diff(); v30 = d.pow(2).rolling(30).mean().pow(.5)
hot = (v30 >= 3.0).reindex(a.elapsed_s.astype(int)).fillna(False).values
n = min(len(a), len(b)); da = a.pnl.diff().fillna(0).values[:n]; db = b.pnl.diff().fillna(0).values[:n]; hot = hot[:n]
print('final base %.0f  def %.0f' % (a.pnl.iloc[-1], b.pnl.iloc[-1]))
print('share of time v30>=3 (tape proxy): %.1f%%' % (100 * hot.mean()))
print('PnL in hot  seconds: base %9.0f  def %9.0f' % (da[hot].sum(), db[hot].sum()))
print('PnL in calm seconds: base %9.0f  def %9.0f' % (da[~hot].sum(), db[~hot].sum()))
print('worst 1s PnL step: base %.0f def %.0f' % (da.min(), db.min()))
print('max drawdown: base %.0f def %.0f' % ((a.pnl.cummax() - a.pnl).max(), (b.pnl.cummax() - b.pnl).max()))
print('window(300s)  base_dPnL  def_dPnL  price_chg')
for s in range(0, 6000, 300):
    e = s + 300
    print('%4d-%4d %9.0f %9.0f %8.0f' % (s, e, a.pnl.iloc[min(e, n-1)] - a.pnl.iloc[s], b.pnl.iloc[min(e, n-1)] - b.pnl.iloc[s], px[min(e, 6000)] - px[s]))
