import csv, heapq, collections, sys, json
import numpy as np, pandas as pd
f = sys.argv[1]; outp = sys.argv[2]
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
# rolling per-side flows near touch (within 3 ticks of best): kind in add/canc/exec
W = {k: collections.deque() for k in ('l', 's')}  # long 1s, short 0.2s
sums = {(w, k, s): 0 for w in ('l', 's') for k in ('add', 'canc', 'exec') for s in 'AB'}
def push(t, kind, side, v):
    for w in ('l', 's'):
        W[w].append((t, kind, side, v)); sums[(w, kind, side)] += v
def trim(t):
    for w, h in (('l', 1.0), ('s', 0.2)):
        q = W[w]
        while q and q[0][0] < t - h:
            _, k, s, v = q.popleft(); sums[(w, k, s)] -= v
def impact(side, b, X):
    # ticks from best until cumulative depth >= X (cap 30)
    d = lv[side]; c = 0
    for k in range(31):
        c += d.get(b - k if side == 'B' else b + k, 0)
        if c >= X: return k
    return 31
def gap(side, b):
    d = lv[side]
    for k in range(1, 31):
        if d.get(b - k if side == 'B' else b + k, 0) > 0: return k - 1
    return 30
grid = []; jumps = []; nxt = 0.0; lb = la = None
with open(f) as fh:
    r = csv.reader(fh); next(r)
    for t, op, oid, side, vol, price, life in r:
        t = float(t); bb0, aa0 = lb, la
        if op == 'Insert':
            vol = int(vol); price = int(price); opp = 'B' if side == 'A' else 'A'; rem = vol
            while rem > 0:
                b = best(opp)
                if b is None: break
                if (side == 'A' and price > b) or (side == 'B' and price < b): break
                q = lvq[opp][b]
                while rem > 0 and q:
                    o = orders.get(q[0])
                    if o is None: q.popleft(); continue
                    take = min(rem, o[2]); o[2] -= take; rem -= take; sub(opp, b, take); push(t, 'exec', opp, take)
                    if o[2] == 0: del orders[q[0]]; q.popleft()
                if not q: del lvq[opp][b]
            if rem > 0 and life == 'G':
                orders[oid] = [side, price, rem]; add(side, price, rem)
                lvq[side].setdefault(price, collections.deque()).append(oid)
                ref = bb0 if side == 'B' else aa0
                if ref is not None and abs(price - ref) <= 3: push(t, 'add', side, rem)
        else:
            o = orders.pop(oid, None)
            if o is not None:
                sub(o[0], o[1], o[2])
                ref = bb0 if o[0] == 'B' else aa0
                if ref is not None and abs(o[1] - ref) <= 3: push(t, 'canc', o[0], o[2])
        trim(t)
        bb, aa = best('B'), best('A')
        if bb is None or aa is None: continue
        if lb is not None:
            d = (bb + aa) / 2 - (lb + la) / 2
            if abs(d) >= 3: jumps.append((t, d))
        lb, la = bb, aa
        if t >= nxt:
            row = [t, bb, aa, lv['B'].get(bb, 0), lv['A'].get(aa, 0),
                   sum(lv['B'].get(bb - k, 0) for k in range(4)), sum(lv['A'].get(aa + k, 0) for k in range(4)),
                   gap('B', bb), gap('A', aa), impact('B', bb, 340), impact('A', aa, 340), impact('B', bb, 1500), impact('A', aa, 1500)]
            row += [sums[(w, k, s)] for w in ('l', 's') for k in ('add', 'canc', 'exec') for s in 'BA']
            grid.append(row); nxt = t + 0.1
cols = 't bid ask b1 a1 b4 a4 gapb gapa imb340 ima340 imb1500 ima1500'.split()
cols += [f'{w}_{k}_{s}' for w in ('l', 's') for k in ('add', 'canc', 'exec') for s in 'BA']
pd.DataFrame(grid, columns=cols).to_pickle(outp + '_grid.pkl')
pd.DataFrame(jumps, columns=['t', 'd']).to_pickle(outp + '_jumps.pkl')
print('done', len(grid), len(jumps))
