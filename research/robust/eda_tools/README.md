# Own order-book replay + EDA scripts (claude, 2026-11-07)

`jumps2.py <tape.csv> <out_prefix>` replays the event tape (price-time FIFO matching, market orders
only) and writes `<out_prefix>_grid.pkl` (100 ms grid: bid/ask, L1/L4 depth, gaps, impact costs,
rolling add/cancel/exec flows) and `<out_prefix>_jumps.pkl` (event-level mid moves >= 3 ticks).
It is a simplified replay, NOT the official simulator: use it for features, not for PnL.

`ana2.py <dir>`   quiet-regime jump-risk AUCs, lifts, logistic OOS (half1 -> half2), direction AUCs.
`fillcond.py <dir>` markout per fill conditional on book state (needs logs/<run>/trades.csv from a full-log run).
`uptime.py <dir>` live-quote uptime per side from logs/<run>/events.csv.
`attr.py`         PnL split hot/calm seconds between two logs/<run>/pnl.csv.
`ttm.py <dir>`    TTM squeeze / CHOP predictive test.
`<dir>` = folder with r2_grid.pkl / r2_jumps.pkl (the scripts hard-code the `r2_` prefix and the
log run names logs/r2def-final, logs/r2-gfl, logs/r2-koziol-ref; edit paths when reusing).
Pickles are generated, not committed.

`f_follow.py <tape> <out.pkl>` exact event replay: one row per F order (observable sweep depth, filled lots, tape-only limit
aggressiveness, net per lot after crossing both ways at +0.5/1/2/5 s) and `<out.pkl>.arr.npz` with per-event best bid/ask.
`verify_doc.py`, `gate_check.py`, `more_signals.py`, `sp_filter.py` read those files (scratch dir hard-coded as argv[1]; file
prefixes r3_/r1_/r2_/s2_). Used for the checks of "round3_skoki.md" and the volume gate in r3_sweep_taker.
