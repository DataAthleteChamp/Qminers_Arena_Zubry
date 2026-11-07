# Round 2 robustness checkpoint (claude, 2026-11-07)

Official simulator, `uv run --locked`, all runs recorded via `tools.run_experiment`
(`research/experiments/<id>`). Public PnL is not private/validation PnL; one-arm `pnl_se`
is not a paired-delta SE.

## Strategy lineage (strategies/)

- `s1_replace.py`: s1 + REPLACE_ON_MOVE (re-quote without waiting for cancel ack; cancelling
  orders still reserve capacity). r1: +4-6% at size 25/50; r2_public: neutral/negative.
  First version (no reservation) breached: penalty 246,770 (`r1-s1-replace`).
- `r2_blueprint.py`: blueprint maker. Full blueprint -193,950 on r2_public; inside-spread
  improvement and queue gate both harmful (ablations `r2bp-*`).
- `r2_gfl.py`: blueprint w/o improve/gate + Fodra-Labadie inventory tilt (ETA=0.05),
  optional MLOFI (KAPPA, no benefit), defense mode (v30>=3 or >=3-tick single-update jump
  -> cap 0 = quote only the risk-reducing side, 3 s cool-down), optional EMA trend target.

## Key measured results

| run | r2_public | round1 |
|---|---|---|
| r2_gfl no defense (`r2gfl-reta05`/`r1gfl-reta05`) | 17,003 | 183,093 |
| r2_gfl defense (`r2def-final`/`r1def-final`) | 54,315 | 183,093 |
| r2_gfl defense, USE_JUMP=0 (`rob-base-gfl-def-nojump-*`) | 59,787 | 194,385 |
| teammate trend grid (`r2-koziol-ref`/`r1-koziol-ref`) | 91,025 | 149,143 |

Defense attribution (r2_public, tape-proxy hot = v30>=3, 24.6% of time): PnL in hot seconds
-38,941 -> -1,846; calm seconds unchanged (+55,944 vs +56,161); max drawdown 18,894 -> 1,376.
Spread>=2 / depth<400 triggers did not help (10,789 / 16,415 vs 17,003 base).

Teammate trend grid earns +46,742 in hot seconds through directional inventory (fill markouts
in hot seconds ~0); its EMA trend signal is negative in the first public half and strongly
positive in the second (single crash/rebound episode).

Jump-risk features in quiet regime (v30<3, own replay, train half1 -> test half2):
vol+spread+depth logistic AUC 0.934 / AP 0.381 (base 0.022); gaps, cancellations and
depletion add nothing; jump direction unpredictable (AUC 0.45-0.56, unstable across halves).
Remaining loss around 50 quiet-regime jump onsets for r2_gfl defense: about -5.9k.

## Multi-tape evaluation (`robust_eval.py`, 3000 s continuous-inventory blocks)

Tapes: r2_public, round1, sample_v2, sample; plus price-mirrored r2/r1 (`make_mirror.py`,
p -> 20000-p, A<->B; files in data/derived/, not committed).

| candidate | sum 4 tapes | positive blocks | worst block |
|---|---|---|---|
| teammate trend | 347,591 | 9/9 | +481 |
| teammate neutral | 361,097 | 9/9 | +3,441 |
| r2_gfl defense | 365,135 | 8/9 | -283 |
| r2_gfl defense, USE_JUMP=0 | 385,387 | 9/9 | +1,201 |

Mirror: r2_gfl identical (symmetric); teammate trend 91,025 -> 89,365, neutral 57,317 -> 50,180.
The ridge intercept bias does not explain the validation drop (91k public -> 28.8k validation);
local tapes do not reproduce the validation difficulty, so they rank candidates but cannot
forecast validation magnitude.

Decision: USE_JUMP default set to 0 in r2_gfl.py. Next: EMA trend target, vol cap / trend
throttle ablations, size (tag v2).
