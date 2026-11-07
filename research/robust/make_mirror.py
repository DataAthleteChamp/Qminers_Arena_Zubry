"""Write a price-mirrored copy of an event tape: price p -> 2*C - p, sides A<->B.

Keeps every row, timestamp, id, volume and lifespan, so book warmup and state are preserved;
only the direction of all price moves is reversed. Raw input is read-only.
"""
import csv, sys
src, dst, C = sys.argv[1], sys.argv[2], int(sys.argv[3])
with open(src, newline='') as fi, open(dst, 'w', newline='') as fo:
    r = csv.reader(fi); w = csv.writer(fo, lineterminator='\n')
    w.writerow(next(r))
    for t, op, oid, side, vol, price, life in r:
        if op == 'Insert':
            side = 'B' if side == 'A' else 'A'
            price = str(2 * C - int(price))
        w.writerow((t, op, oid, side, vol, price, life))
