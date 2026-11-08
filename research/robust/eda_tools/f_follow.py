"""Observable version of the 'aggressive F' signal: what a strategy sees in the trades of one callback.
depth = ticks between the pre-event opposite best and the deepest trade price of that F (0 = filled at
the touch only). Also the true limit aggressiveness (tape-only, not observable) for comparison.
Trade: decide at event time t, act at t+5 ms on the book after the last event < t+5 ms, cross at the
touch in the F direction, exit by crossing at t+5 ms+H (+5 ms)."""
import csv, heapq, collections, sys, numpy as np, pandas as pd
tape = sys.argv[1]
orders = {}; lv = {'A': {}, 'B': {}}; lvq = {'A': {}, 'B': {}}; ha, hb = [], []
def best(side):
    if side == 'A':
        while ha and ha[0] not in lv['A']: heapq.heappop(ha)
        return ha[0] if ha else None
    while hb and -hb[0] not in lv['B']: heapq.heappop(hb)
    return -hb[0] if hb else None
def add(side, p, v):
    d = lv[side]
    if p not in d:
        d[p] = 0; heapq.heappush(ha, p) if side == 'A' else heapq.heappush(hb, -p)
    d[p] += v
def sub(side, p, v):
    d = lv[side]; d[p] -= v
    if d[p] <= 0: del d[p]
TS, BB, AA = [], [], []; F = []
with open(tape) as fh:
    r = csv.reader(fh); next(r)
    for t, op, oid, side, vol, price, life in r:
        tu = round(float(t) * 1e6)
        if op == 'Insert':
            vol = int(vol); price = int(price); opp = 'B' if side == 'A' else 'A'; rem = vol
            b0, a0 = best('B'), best('A'); deepest = None; filled = 0
            while rem > 0:
                b = best(opp)
                if b is None: break
                if (side == 'A' and price > b) or (side == 'B' and price < b): break
                q = lvq[opp][b]
                while rem > 0 and q:
                    o = orders.get(q[0])
                    if o is None: q.popleft(); continue
                    take = min(rem, o[2]); o[2] -= take; rem -= take; filled += take; sub(opp, b, take); deepest = b
                    if o[2] == 0: del orders[q[0]]; q.popleft()
                if not q: del lvq[opp][b]
            if rem > 0 and life == 'G':
                orders[oid] = [side, price, rem]; add(side, price, rem)
                lvq[side].setdefault(price, collections.deque()).append(oid)
            if life == 'F' and b0 is not None and a0 is not None:
                sg = 1 if side == 'B' else -1
                aggr = (price - a0) if sg > 0 else (b0 - price)
                depth = ((deepest - a0) if sg > 0 else (b0 - deepest)) if deepest is not None else -1
                F.append((tu, sg, aggr, depth, filled, a0 - b0))
        else:
            o = orders.pop(oid, None)
            if o is not None: sub(o[0], o[1], o[2])
        b, a = best('B'), best('A')
        TS.append(tu); BB.append(np.nan if b is None else b); AA.append(np.nan if a is None else a)
TS = np.array(TS); BB = np.array(BB); AA = np.array(AA)
def at(tus): return np.clip(np.searchsorted(TS, tus, side='left') - 1, 0, len(TS) - 1)
D = pd.DataFrame(F, columns=['t', 'sg', 'aggr', 'depth', 'filled', 'spread'])
ka = at(D.t.values + 5000)
for H in (0.5, 1, 2, 5):
    ke = at(D.t.values + 5000 + int(H * 1e6) + 5000)
    entry = np.where(D.sg > 0, AA[ka], BB[ka]); ex = np.where(D.sg > 0, BB[ke], AA[ke])
    D[f'n{H}'] = D.sg * (ex - entry)
D = D.dropna(); h1 = D.t < 3e9
print(f'F orders {len(D)}; executed {np.mean(D.depth>=0):.1%}')
def show(lbl, k):
    g = D[k]
    if len(g) < 30: return
    s = ' '.join(f'H{H}s {g[f"n{H}"].mean():+.2f}' for H in (0.5, 1, 2, 5))
    print(f'{lbl:34s} n={len(g):6d} | net per lot {s} | 1s halves {g[k & h1]["n1"].mean():+.2f}/{g[k & ~h1]["n1"].mean():+.2f} se {g["n1"].std()/np.sqrt(len(g)):.2f}')
print('-- OBSERVABLE: depth of the sweep seen in trades (ticks past the pre-event touch)')
for d in (0, 1, 2, 3, 4):
    show(f'depth == {d}', D.depth == d)
show('depth >= 3', D.depth >= 3); show('depth >= 5', D.depth >= 5)
show('depth >= 2 & filled >= 300', (D.depth >= 2) & (D.filled >= 300))
show('depth >= 3 & spread == 1', (D.depth >= 3) & (D.spread == 1))
print('-- TAPE-ONLY (not observable): limit aggressiveness, as in the document')
show('aggr >= 3', D.aggr >= 3); show('aggr >= 5', D.aggr >= 5)
show('aggr >= 3 but depth <= 1 (invisible part)', (D.aggr >= 3) & (D.depth <= 1))
D.to_pickle(sys.argv[2]); np.savez(sys.argv[2] + '.arr.npz', TS=TS, BB=BB, AA=AA)
