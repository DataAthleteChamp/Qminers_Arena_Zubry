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

## Tags v2-v5 (same harness)

| candidate (r2_gfl, USE_JUMP=0) | r2_public | round1 | sample_v2 | sum 4 | note |
|---|---|---|---|---|---|
| size 60 | 59,787 | 194,385 | 131,337 | 385,387 | base |
| EMA target 30 / 60 | 63,084 / 69,377 | 194,182 / 184,891 | 132,983 / 131,430 | 388,672 / 384,659 | unstable: r1 loses at 60 |
| no vol cap / no trend throttle | 59,301 / 53,386 | 194,385 / 197,309 | | 384,901 / 381,481 | keep both |
| size 40 / 90 / 120 | 43,537 / 78,588 / 79,121 | 149,751 / 240,143 / 272,959 | 104,850 / 162,662 / 184,045 | 299,208 / 481,469 / 536,201 | 120: q95 99-100, r2 mdd 3,669 |
| size 90, ETA 0.03 / 0.08 | 78,002 / 74,448 | 246,007 / 236,216 | | 490,156 / 468,755 | keep 0.05 |
| grid 3x(60) / 3x32 / 3x20 / 2x30 | 30,358 / 38,183 / 31,201 / 39,179 | 186,222 / 157,373 / 122,376 / 155,909 | | 339,325 / 308,037 / 242,556 / 301,294 | ladder hurts, deep levels hit in jumps |
| size 90 + CHOP>=40 / >=50 defense | 75,263 / 77,129 | 233,214 / 238,620 | | | CHOP trigger hurts slightly |

TTM squeeze / CHOP on r2_public (own replay, 100 ms grid, quiet v30<3): squeeze ON almost never
occurs (mid moves in whole ticks); high CHOP = flickering mid -> P(jump next 1 s) 7.6%/8.3% at
CHOP>=40 vs base 2.4%; quiet OOS AUC v30 0.787, +S+CHOP 0.870, v30+spread+depth 0.934, all 0.944.
Predictive lift does not translate into PnL as a defense trigger (same as spread/depth).

Decision: r2_gfl defaults BASE_SIZE=90 (USE_JUMP=0, GRID_LEVELS=1, TREND_TARGET=0, DEF_CHOP=0).
r2_public 78,588; round1 240,143; sample_v2 162,662; mirror-symmetric. sha256 of
strategies/r2_gfl.py at this checkpoint: eab7084a3edf6046d221d5dc165349e8dc8464edb82e2f54b227fe91c84b7f3f.
Caveat: validation edge per lot was ~0.02-0.06 for teammate makers vs ~0.16-0.24 locally; size
scales a thin or negative validation edge as well. Not validated on the server.

## Round 3 modules (tags r3a, r3b; `round3_public`, size 90, defense on unless noted)

Live-observability check: unfilled F orders and ghost cancels both give an unchanged snapshot
with no trades, so the EDA "unfilled F" signal is not visible to a strategy. Ladder-bot rungs
are visible (new ids, exact 2000 us spacing). Event-level replay: ladders always start >= 2 ticks
behind the touch; offset predicts 1 s mid move toward the ladder side (+0.83 at 2, +0.28 at 3,
-0.60 at 4-5, -1.01 at >5 ticks; 36,019 ladders, both halves) but crossing both ways loses
(-0.6 to -2.5 per lot). Our own r3 fills: markout +0.15 (0.2 s), -0.10 (1 s), -0.19 (5 s), then flat
-0.15..-0.17 up to 600 s: holding longer does not recover. Late jump fade: noise.

| variant | r3_public | r2_public | round1 |
|---|---|---|---|
| base (r2_gfl defaults) | -4,897 | 78,588 | 240,143 |
| no defense | -104,034 | | |
| + ladder skew K=0.5 | -7,569 | | |
| + flow skew K=0.5 | -12,523 | | |
| + thin-side guard 300/450 | +2,573 | 51,610 | 232,275 |
| + thin 150/250 / 500/700 | -4,323 / +4,234 (both blocks +) | | |
| + anti-fade 5 ticks/50 ms, 5 s | -4,288 | | |
| thin 300 + anti-fade | +4,620 | 58,249 | 232,275 |
| all four | +2,360 | | |
| all four, no defense | -72,753 | | |

Thin-side guard helps r3 (+7-9k, about 1 one-arm SE) but costs r2_public 20-27k and round1 ~8k.
Ladder/flow quote skews hurt despite their predictive content. Modules stay off by default.

## Round 3 sweep-follow taker (`strategies/r3_sweep_taker.py`, tag tk)

The document "round3_strategie claude.md" uses the limit price of other traders' F orders, which
the strategy cannot see (only their trades). Event-level replay on round3_public: its signal
(limit aggressiveness >= 3) reproduces (+1.03 ticks/lot at 1 s, crossing both ways), but 86% of those
F look like plain touch fills in the trades. Observable sweep depth (deepest trade vs previous
opposite best): depth 0-1 -> -0.74; depth >= 2 with >= 300 lots -> +1.55 (1 s) / +1.90 (2 s), halves
+1.61/+1.50, n=771; depth >= 3 -> +1.89 / +2.73, halves +2.14/+1.68, n=412.

Official simulator (IOC entry at touch+1, IOC exit after HOLD, cap 100, 100 ms cooldown):

| variant | r3_public | blocks | max dd |
|---|---|---|---|
| size 20, hold 2 s | 31,126 | +13,395 / +17,731 | 1,412 |
| size 50, hold 2 s / 3 s | 71,733 / 76,671 | all positive | 2,822 / 3,406 |
| size 100, hold 2 s / 3 s | 84,208 / 95,120 | +45,731 worst (3 s) | 5,275 / 5,490 |
| size 20, hold 1 s / depth>=3 only / spread 1 only | 23,586 / 24,243 / 25,890 | | |

Controls: r2_public +451 (size 20), round1 -1,776, sample_v2 -150 (size 50): almost no signals there.
Defaults SIZE=100, HOLD_US=3 s. Selected on the same tape (two blocks); not server-validated.

## Round 3: passive exit, sizing by sweep strength, maker + taker combination (tags tk2, cb, sh, sh2)

Baseline: `r3_sweep_taker.py` size 100, hold 3 s, IOC exit = 95,120 on round3_public (blocks +45,731 / +49,389).

1. Passive exit (LIMIT at own touch, cancel to IOC after wait): wait 0.5 s 93,704 (dd 4,695), wait 1 s
   89,827, wait 0.5 s with hold 2 s 93,405. No gain: continuation pays more than the saved spread.
2. Size by sweep depth: 30 normal / 100 for depth 3-4 = 79,763; 60 / 100 = 90,509; 60 / 100 with depth >= 3
   = 94,021. No gain over a flat size 100.
3. Maker (r2_gfl, THIN 500/700) + taker in one BaseStrategy (`build_combo.py`, parts are plain classes):
   - split caps (sum <= 100): maker 40 + taker 60 = 79,934 (r2 46,954, r1 194,481); maker 30 + taker 70 =
     90,961; taker alone cap 60 / 70 = 61,732 / 70,562. The maker adds +13-20k but the taker loses more cap.
   - shared budget (`strategies/r3_combo_shared.py`, total exposure incl. resting maker orders and pending
     IOC <= 100, maker defense keeps using its own position): see table.

| shared-budget combo | r3_public | r2_public | round1 | pen |
|---|---|---|---|---|
| maker THIN 500/700 | **99,908** (+50,211 / +49,761) | 57,089 | 215,556 | 0 |
| maker no thin guard | 88,396 | **80,714** | **238,269** | 0 |
| taker alone | 95,120 | ~451 | -1,776 | 0 |

Invalid run, kept for the record: ids `rob-sh-sh-thin-*` / `rob-sh-sh-nothin-*` were produced by a builder
whose --shared patch had a syntax error, so both parts had cap 100 (sum 200) and breached (penalty 0.5-0.8M).
They say nothing about the shared budget; the valid runs are tag `sh2`.

## Check of "round3_skoki.md" and improvements to the sweep taker (tags tk3, tk4, tk5, sh3)

Doc numbers reproduce on an exact replay: jump (both touches >= 4 ticks in 50 ms) 240 episodes (doc 237), same-direction F in
the window 92% (94%), follow net/lot +1.99 at 1 s, +2.56 at 2 s (doc +1.73 / +2.26), halves +2.57/+2.54; spread > 1 at entry -2.57
vs +4.20 for spread 1. aggressiveness >= 5 -> +2.57 at 2 s (doc +2.3..3.4), 4 -> +1.39, 3 -> +0.58. What does not carry over: the
strategy uses the limit price of other traders' F orders (not in the feed), its best variants hold 90-120 lots (> 100 penalty-free,
penalties not modelled) and its replay is not the official simulator.
Our observable sweep rule already covers 85% of the jump episodes (net 2 s +3.31 covered, -1.54 uncovered).
Filter on spread after the sweep: useless (98% of sweeps leave spread >= 3; spread 2 at activation is -1.85 but not knowable).

New observable trigger: a single F executing >= FILLED_BIG lots at any depth (depth 0-1 with >= 1200 lots: +0.95 / +1.48 per lot
at 2 s, halves consistent) and depth-2 sweeps only from FILLED_MIN = 600 lots (300-600: -0.35).
round3_public, size 100, hold 3 s: base 95,120 -> FILLED_MIN 600: 110,543 -> + FILLED_BIG 1200: 124,205 / 800: 135,451 /
600: 149,748 / 1000: 133,229 (800 with MIN 500 / 800: 135,090 / 124,945). Entry slip 0 / 2: 94,192 / 94,330; hold 4 s: 82,653.
But without a gate the volume trigger loses on calm tapes: round1 -111k, sample_v2 -82k, round2_public +12k.
Gate (GATE_MIN, GATE_N = 40): use the volume-only trigger only while the mean 1 s mid continuation of the last 40 such candidate
sweeps is >= GATE_MIN. Rolling-40 median of that continuation: r3 +1.71, r2 +1.18, r1 +0.66, s2 -0.29.

| taker (size 100, hold 3 s, FILLED_BIG 800, MIN 600) | r3_public | r2_public | round1 | sample_v2 |
|---|---|---|---|---|
| gate 1.3 (default) | **141,892** (+57,309 / +84,675) | 17,319 | -2,256 | -300 |
| gate 1.0 / 1.6 | 137,121 / 137,557 | 9,174 / 9,752 | -5,002 / -2,256 | -300 |
| FILLED_BIG 600, gate 1.3 | 153,194 | 23,931 | -2,256 | -300 |

Shared-budget combo with the updated taker (`strategies/r3_combo_shared.py`, built by `build_combo.py --shared`):

| maker | r3_public | r2_public | round1 | sample_v2 | blocks > 0 |
|---|---|---|---|---|---|
| THIN 500/700 | **148,609** | 61,007 | 216,355 | 162,929 | 10/10 |
| no thin guard | 141,769 | **90,890** | **238,640** | 161,768 | 10/10 |

All penalties 0. Parameters chosen on round3_public (2 blocks); thresholds sit on a plateau but are not out-of-sample.

## Literature survey "anatomia_skokow_cenowych.md": what is testable and what it gave

Mapping to what we already run: Avellaneda-Stoikov / Gueant inventory skew -> `ETA` tilt in r2_gfl; Cartea-Wang alpha
regimes (skew with flow; speculative market orders above a critical alpha) -> sweep taker (IOC on observable sweep
strength); Menkveld (<5 s positions earn, >5 s lose) -> 3 s hold, our maker fills have flat markout after 5 s;
Farmer gaps / Lehalle-Mounjid queue-reactive / Zheng LASSO jump prediction -> thin-side guard; Brogaard EPM
withdrawal -> v30 defense; VPIN -> measured no predictive power; Hawkes clustering -> cool-down after a jump.
Not applicable: latency sniping (5 ms fixed), spoofing (illegal / not our book), co-jumps (single asset), AMM LVR.

New tests (exact replay, cross the spread both ways, `research/robust/eda_tools/research_ideas.py`):
- A. Back-running / metaorder detection: signed count or signed lots of same-direction F in the last 3 s, among F that
  are not already sweep/volume signals. Every bucket is negative on every tape (round3_public -0.2..-1.5 per lot at
  2-5 s; baseline cost of an arbitrary follow trade is -0.7 (r3), -0.9 (r2/r1), -1.7 (s2)). Rejected.
- B/C. Drift-burst statistic T = sqrt(5) * mean(5 s returns) / rms(25 s returns), first crossing |T| >= 3: only 31 / 19 /
  7 / 10 events (r3 / r2 / r1 / s2); fade +6.0 +/- 3.3 at 10 s on r3 but follow +2.6 on r2 and noise on r1/s2: sign flips
  between tapes, no usable edge. Rejected.
No change to strategies; r3_combo_shared / r3_sweep_taker remain the candidates.

## Kuba's alpha follower (`strategies/r3_kuba_+411k.py`) and the gated hybrid (tags kb, hyA, hyB, hyC)

Kuba's strategy is a +-LOTS follower, not a maker: trigger A per market taker order (same-sign run position >= 4 with
>= 100 lots, or fill span >= 3 ticks, or >= 500 lots) -> IOC at the touch for 100 lots, hold 5 s (extended by a same-sign A),
passive join-touch exit for 1 s then IOC, opposite A flips only when a frozen ridge alpha model (25 O(1) features: A-sign EMAs,
flow EMAs, touch imbalance, spread and an insert-implied fair value from new market limit orders within 2 ticks of the touch;
fitted on r3_public t < 2400 s) predicts > 1 tick over 2 s in the new direction.
Reproduction (size 100): r3_public 330,208 (docstring 330,208), r2_public 109,317 (109,317). No gate: round1 -112,045,
sample_v2 -197,401 (always in a position). Variants (r3/r2/r1/s2): no alpha model (d1) 301,371 / 106,526 / -197,585 / -226,582;
symmetric ridge 295,511 / 114,867 / -111,440 / -200,102; A_SWEEP 2: 318,172 / 73,799; hold 3 s: 302,475 / 67,622 / -130k / -213k;
50 lots: 174,716 / 64,618 / -47,831 / -95,097. So most of the edge is the follower logic (d1 already 301k); the alpha model adds ~29k.
The +411k in the file name is not reproduced on our tapes.

Hybrid (`build_hybrid.py` -> `strategies/r3_kuba_hybrid.py`): the follower runs only while the mean 1 s mid continuation of its own
last GATE_N triggers is >= GATE_ON (off again below GATE_OFF); otherwise it is flat and the r2_gfl maker works. Shared position
budget (total incl. resting and pending <= 100); maker is held to risk-reducing quotes while the follower is active.
GATE_ON <= 0 reproduces Kuba exactly (330,208).

| gate on/off, N | r3_public | r2_public | round1 | sample_v2 | sum |
|---|---|---|---|---|---|
| none (Kuba) | 330,208 | 109,317 | -112,045 | -197,401 | 130,079 |
| 1.3 / 1.0, 40 | 262,924 | 172,321 | 239,561 | 162,662 | 837,468 |
| **1.0 / 0.7, 40 (default)** | **301,709** | 161,030 | 215,042 | 162,662 | 840,443 |
| 1.6 / 1.3, 40 | 262,219 | 151,300 | 240,143 | 162,662 | 816,324 |
| 0.8 / 0.5, 40 | 321,912 | 113,484 | 119,713 | 162,662 | 717,771 |
| 1.0 / 0.7, 20 / 80 | 271,956 / 302,402 | 136,296 / 144,979 | 193,941 / 230,026 | 162,662 | 764,855 / 840,069 |

All penalties 0; 10/10 blocks of 3000 s positive for every row except the ungated and 0.8/0.5 variants' calm tapes.
Caveats: alpha model fitted on r3_public (first 2400 s in-sample); gate thresholds chosen on these four tapes; the gate needs ~40 trigger
events to start (the follower is off, the maker works, until then).

## U7 burst suggestions (tag u8; round3_public only, 10-minute budget)

`strategies/r3_combo_u8.py` = r3_combo_u7_burst.py + flags T1_FULL_SCAN and ALPHA_EXIT (defaults off, parity 419,806).
Base 419,806 (blocks +204,286 / +215,520). TRIG1 full scan instead of the first-view shortcut: 419,806 (identical, the
shortcut skips nothing that matters). Alpha-based early exit under p1: EXIT_MARGIN -1.0 383,334; -0.5 331,648 (worse).
BURST gated: thr 2 / 100 ms 419,129; thr 1.5 / 100 ms 420,029; thr 2 / 200 ms 409,755; ungated thr 2.5 / 200 ms 398,815.
No suggestion beats the base; the burst mechanism changes the result by < 0.3%. Not done: cancel-flow features and markout
diagnostics (need a refit of the alpha model / new instrumentation), other tapes, dynamic holding, trailing exit.

## U7 base: other tapes, fill markouts, passive-exit wait (tags u8o, u8w; `eda_tools/fill_markout.py`)

Base r3_combo_u7_burst (= r3_combo_u8 defaults) on other tapes: r2_public 180,827, round1 -112,428, sample_v2 -183,038 (no regime
gate: same calm-tape losses as Kuba's U1; the u7 follower would need the build_hybrid gate).
Our fills on round3_public (full-log run `r3-u8-full`, 419,806; type inferred from the position path; markout per lot vs mid):
taker-flip 251,540 lots (62%), spread cost 0.87, markout 0.25 s +0.12, 2 s +1.16 -> 291k of 2 s markout; taker-in 77,864 lots,
2 s +0.48 (37k); taker-out 75,911 lots, 2 s +0.83 (63k); passive join exits only 23 fills / 1,385 lots (2 s +0.52).
So the edge is in the reversals; the 1 s passive join almost never fills. TOUCH_WAIT_S 0.2 / 0.0: 418,428 / 418,640 (no change).
Not done: cancel-flow features, new alpha targets, dynamic holding.

## r4_kuba_+1300k.py = U7 (identical to r3_kuba_+538k.py); round4_public (tags r4a, r4b)

`strategies/r4_kuba_+1300k.py` is byte-identical to `strategies/r3_kuba_+538k.py` (U7: pooled no-intercept alpha refit on
full R3 + R2 public, TRIG1 deep-FV flow trigger, FLOW_TRIG 600; no BURST). Only the score in the name differs.
Official simulator, size 100: round4_public **821,692** (+414,831 / +407,930, dd 13,119), round3_public 413,588, round2_public 167,166
(both docstring values reproduced), round1 -112,028, sample_v2 -183,038. Penalty 0 everywhere. The alpha model was fitted on R3 + R2
only, so round4_public is out of sample for it. research/round4/EDA_ROUND4.md: r4 trends on a 1-10 s scale (VR(50) = 2.78),
following a jump +4.7 (1 s) / +13 (5 s) per lot, generic momentum taker +13.2 per trade, 10/10 windows.
Fill markouts per lot (round4 vs round3): taker-flip 238,785 lots, 2 s +1.58 (r3 +1.16), 5 s +1.93; taker-in 69,320 lots, 2 s +1.60 (+0.48),
5 s +2.48; taker-out 69,298 lots, 2 s +1.99 (+0.83), 5 s +2.91. Passive exits: 25 fills (irrelevant).
Variants on round4_public: no alpha model (d1) 731,300; U6 (no TRIG1/FLOW_TRIG) 749,685; R3-only alpha (lin) 717,314;
hold 3 s 811,000; hold 8 s 831,114 (hold 5 s 821,692). Alpha model + triggers add ~70-100k on top of the follower;
the hold optimum is flat (3-8 s within 3%).

## R4 "unconventional ideas" -> new strategy from scratch: `strategies/r4_deep_insert.py` (tags di*, dl*)

Simulator facts checked in code: penalty is flat 10,000/s while |inventory| > 100 (any size); hard reject when
|inventory + resting same side + new| > 1000; the public feed shows levels < 20 ticks from the best only.
Exact replay (`eda_tools/snipe_replay.py`), G insert d ticks behind its own best, act at +5 ms, cross both ways, per lot:
round4_public d 10-14 (visible, n=432): +1.1 (0.1 s), +15.6 (1 s), +30.4 (5 s), halves positive; d 15-19 (visible, n=16): +12.8 (0.1 s);
d >= 20 (invisible, n=63): +23..+97. round3_public d 10-14: +7.9 (1 s), +11.7 (5 s); d 15-19 n=11.
So the "snipe with controlled breach" has only ~16 visible events per tape; deep inserts are mainly a direction signal.

Official simulator, round4_public (follower of deep inserts, +-100, IOC, hold 5 s):
D_MIN 10: 237,000; hold 1 / 3 / 10 s: 145,375 / 214,728 / 214,410; D_MIN 12: 92,954; D_MIN 9: 348,306; D_MIN 8: 449,125;
D_MIN 7: -382,360; D_MIN 6: -975,466 (normal quotes / ladder rungs). With the ladder-rung filter: D7 +93,324, D6 -237,579, D8 unchanged.
Snipe escalation to 400 / 900 lots for 200 ms (with or without the earn gate): penalty 6,335, PnL -2k vs base: rejected; the stale side
does not hold enough volume to fill much beyond the normal size.
Default D_MIN 9 (one tick of margin from the cliff): round4 348,306 (+211,212 / +137,094), round3 86,157, round2 -10,577;
D_MIN 8 on other tapes: round3 164,913, round2 -22,565; round1 / sample_v2: no signals (0).
Ideas 2-4 (passive intercept, age-based depth at risk, TWAP-160 exits) not implemented.

## TWAP-160 agent (round4 only) and `strategies/r4_twap_rider.py` (tags tw, tw2; `eda_tools/twap160.py`)

round4_public: 1,556 market F orders of exactly 160 lots; 92.9% of inter-arrivals are 500.000 ms to the microsecond; 96.6% keep the
direction; 98 programs, 40 with >= 5 orders (max 58). Limit at the touch (595) or touch + 1 (663); spread 1 before 83%.
Mid move in its direction +0.84 (1 s), +2.41 (5 s); program drift from 5 ms after the first to 1 s after the last order +13.2 (median +11.5).
Passive counterparty markout +0.41 (10 ms), +0.32 (100 ms), -0.17 (1 s), -1.75 (5 s): standing in front of it only pays for < 0.5 s
and the queue ahead at spread 1 is ~950 lots (it takes 160), so queue-front making was not built. round3_public: 76 unrelated 160-lot F.
Rider (program = prints 500 ms +- 1 ms apart same direction; enter from the 2nd print, exit when the clock skips): round4 55,474
(+22,936 / +32,538); start at 3rd / 4th print 46,327 / 41,345; extra 1 s hold 45,631; round3 / round2: no programs (0).
Overlap with the U7 follower (TWAP prints are same-sign runs, i.e. A events) not measured.

## U7 + TWAP-160 + deep inserts + penalty escalation: `strategies/r4_u7_plus.py` (tags up, up2, up3)

U7 unchanged plus flags (all off = U7): TWAP_SIG (160-lot prints on the 500 ms clock from the 2nd print act as A events),
DEEP_SIG (new market limit order 9-19 ticks behind its own best acts as an A event, ladder-rung filter), ESC_LOTS
(escalate to ESC_LOTS for ESC_US after a 5-tick/50 ms jump or a >= 15-tick deep insert in the position direction, then IOC back
to 100). Also fixes U7's `_send` exposure check, which blocked every order (including reducing ones) while |pos| > LOTS:
the first escalation run therefore sat at 900 lots for the rest of the tape (-57.7M, penalty 59M). With the fix U7 still gives 821,692.

round4_public: U7 821,692; +TWAP 809,565 (gated 819,410); +DEEP 823,377 (gated 820,972);
escalation 900/300 ms -1,033,912 (penalty 903,206); 900/100 ms -949,864 (396,475); 400/200 ms 8,125 (579,166);
900/300 ms deep-only 802,249 (9,553).
+DEEP on other tapes: round3 409,751 (U7 413,588), round2 173,333 (167,166), round1 / sample_v2 unchanged.
Conclusion: the TWAP prints and deep inserts are already in U7 (A runs; TRIG1 scans new inserts over all visible depth), so the
overlays move PnL by noise (+-1%); penalty escalation loses heavily (jump triggers are frequent, 800-lot exits walk the book).
Defaults stay off: r4_u7_plus = U7 + the exposure-check fix.
