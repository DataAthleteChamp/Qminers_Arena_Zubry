# Round 3 public tape: microstructure EDA with a focus on price jumps (`round3_public.csv`)

**Research only. No strategy changed, no simulator run, no upload.** Public tape ≠ private tape.
Same protocol as `research/round2/EDA_ROUND2.md`. Round2 is the comparison column.

## Provenance

| Item | Value |
|---|---|
| Tape | `data/round0/round3_public.csv`, SHA-256 `1021586b92a3d9dfdb70096e6b0af34d460813b139f1f51f56b73871cb5a2d15`, 2 412 805 rows, 0–6000 s |
| Reference | `data/round0/round2_public.csv` (SHA-256 `88ff641e…`) |
| Code base | HEAD `6bc1672`. Grid scripts are reused unchanged from `research/round2/eda/`; the event-level jump scripts are new in `research/round3/eda/` |
| Units | tick = 1; tape seconds; markouts in ticks per lot |
| Episode | t0 = first event where \|mid(t0) − mid(t0 − 50 ms)\| ≥ 5 ticks; next episode only after 1 s without a trigger. Detectable causally at t0. |
| Reaction model | order activates at t0 + 5 ms against the book state after the last event < t0 + 5 ms (official rule); the exit also pays 5 ms; valued at the opposite best (liquidation) |

Commands (`$SP` = scratch dir for npz caches):

```
uv run python research/round2/eda/replay_book.py data/round0/round3_public.csv $SP/r3.npz
uv run python research/round2/eda/analyze.py data/round0/round3_public.csv $SP/r3.npz research/round3/eda/results/r3_analyze.json
uv run python research/round2/eda/extra.py $SP/r3.npz research/round3/eda/results/r3_extra.json
uv run python research/round2/eda/{empty_side_and_F_limits,maker_depth_size,vol_gate}.py $SP/r3.npz
uv run python research/round3/eda/jump_events.py data/round0/round3_public.csv $SP/ev3.npz
uv run python research/round3/eda/jump_anatomy.py $SP/ev3.npz research/round3/eda/results/r3_jumps_J5.json 5 50
uv run python research/round3/eda/jump_guard.py $SP/ev3.npz research/round3/eda/results/r3_jump_guard.json
```
(the jump scripts were also run on round2 → `results/r2_jumps_J5.json`, `results/r2_jump_guard.json`).

---

## 0. Executive summary

1. **Flow generator unchanged again** (F 9.4/s, F median 60 / q99 1528, C/F 6.6, cancel-lifetime median 296 ms).
   Mid variance is as high as r2 (σ² = 19.4 tick²/s, σ(1 s) = 4.5, kurtosis 216, max 1 s move 122 ticks).
2. **What changed is book depth.** L3–L5 hold about 550–750 lots (r2: 300 / 95 / 36), with 8.1 levels per side (r2: 3.9). Despite that, jumps are just as frequent:
   146 episodes ≥ 5 ticks in 50 ms (2.4 per 100 s, same as r2). The 44 steps of ≥ 10 ticks in 5 ms carry 77 % of RV.
3. **Jumps in r3 are F sweeps, not void relocations.** 90 % of episodes have F in the jump direction (r2: 79 %). Median F volume in the window is 835 lots (r2: 376),
   about 5 levels depleted, and the F limit runs a median 5 ticks through the best.
4. **Jumps build up over tens of ms, not in one event.** Median 22 ms from the first move to the trigger. Only 23 % build up in < 5 ms, and only 18.5 % are ≥ 80 % in a single event.
5. **Strong precursor: a thin side.** min(L1+L2) predicts a trigger in the next 5–55 ms with AUC 0.90 (r2: 0.93). The thin side gives the jump direction 69–72 % of the time.
   Withdrawing the quote on the side with L1+L2 < 300 would have avoided **87 %** of the F volume that hit the retreating side; the guard is on 16 % of the time.
   Reacting to the price itself (first 2-tick move) is too late: only 12 % avoided.
6. **After a jump, price continues, and in r3 that is tradable after costs.** Following the jump with 1 lot (latency on entry and exit, liquidation pricing)
   gives **+1.14 ± 0.50 ticks at 1 s** (halves +1.17 / +1.11, win 53 %) and +1.9 ± 1.1 at 5 s (halves +0.05 / +3.31, unstable).
   The same rule in r2: −2.0 ± 0.96. Fading the jump loses −5 to −7 in both rounds.
7. **Passive making at the touch loses even more than in r2** (1 s: −0.91 vs −0.40). But **r3 shows a reversion of maker losses at longer horizons**:
   touch markout −0.59 at 5 s → −0.19 at 30 s → −0.03 at 60 s → +0.36 at 300 s. VR(50 s) on a 1 s base is 0.82.

---

## 1. Hygiene and the price space

| Metric | r3 | r2 |
|---|---:|---:|
| Rows / duration | 2 412 805 / 6000 s | 2 193 064 / 6000 s |
| Tick / price range | 1 / 9732–10160 | 1 / 9444–10017 |
| Δt q50 / q90 / q99 / q99.9 [ms] | 1.62 / 5.83 / 12.9 / 21.7 | 1.79 / 6.36 / 14.0 / 23.8 |
| Phase χ² (1 s / 100 ms, 19 dof) | 14.8 / 8.8 | 21.4 / 12.2 |
| One-sided book (time) | 0.032 % | 0.068 % |
| Crossed book / marketable G inserts | 0 / 0 | 0 / 0 |
| Empty side episodes per 100 s | 1.52 | 3.57 |
| Max mid change across an empty-side episode | 124 | 53 |
| F limit ≥ 2 ticks through the best | 25.4 % | 16 % |

No periodic artifacts: phase is uniform and the FFT peaks at 0.09–0.15 Hz are activity clusters. OrderId and Time are monotone.
The G volume body is slightly shifted (1 lot = 9.6 % vs 10.6 %, median 18 vs 14). The F body is unchanged.

## 2. Book geometry

| Metric | r3 | r2 |
|---|---:|---:|
| Mean spread | 1.249 | 1.230 |
| P(S=1) / P(S=2) / P(S≥3) | 81.6 / 14.0 / 4.4 % | 83.9 / 11.6 / 4.5 % |
| Mean depth bid L1..L5 | 978 / 1036 / 755 / 605 / 533 | 1112 / 1085 / 302 / 95 / 36 |
| Median depth bid L1..L5 | 561 / 713 / 665 / 594 / 558 | 686 / 716 / 96 / 0 / 0 |
| Levels per side | 8.1 | 3.9 |
| Slope L1..L5 | −65 | −266 |
| OBI1 sd / ACF 100 ms | 0.649 / 0.47 | 0.635 / 0.51 |

## 3. Aggression and impact

F 56 274 in total (9.4/s), of which 3313 were unfilled. 20.7 % deplete the best level, 17.1 % hit more than one level.

| ΔM(h) [ticks] | 5 ms | 50 ms | 200 ms | 500 ms | 1 s | 5 s | 30 s |
|---|---:|---:|---:|---:|---:|---:|---:|
| all r3 (t) | 0.19 (15) | 0.31 (14) | 0.51 (14) | 0.73 (15) | **0.86** (15) | 0.82 (11) | **0.57** (4) |
| depleting r3 | 0.84 | 1.09 | 1.37 | 1.64 | 1.90 | 1.71 | 1.21 |
| all r2 | 0.16 | 0.26 | 0.43 | 0.55 | 0.56 | 0.58 | 0.57 |

In r3 the impact peaks at about 1 s and then **partly reverts** (−34 % by 30 s). In r2 it was permanent.
VPIN q50 is 0.19, and its correlation with the next |Δmid| is 0.03, so no use.

OFI: contemporaneous R² is 0.12 at 1 s and 0.20 at 5 s (r2: 0.06 / 0.09). The best one-window-ahead predictor is still the signed aggressive volume
(corr 0.145 at 200 ms and 1 s). Mid autocorrelation is ρ1 = +0.08 (100 ms) and **+0.11 (1 s)**, ρ2 = −0.09 at 5 s.
VR on a 100 ms base: 1.08 / 1.12 / 1.24 / 1.40 / 1.21 (q = 2/5/10/50/300). On a 1 s base: 1.15 / 1.16 / 1.11 / **0.82** / 1.02.
Persistence holds up to about 10 s, reversion around 50 s.

## 4. Lifetimes and 5 ms latency

| Metric | r3 | r2 |
|---|---:|---:|
| C/F (orders) | 6.59 | 6.11 |
| Cancels < 5 ms | 0.05 % | 0.04 % |
| Best-level episode q10/50/90 [ms] | 14.9 / 145 / 898 | 11.5 / 132 / 1220 |
| Best-level episodes < 5 ms | 3.6–3.9 % | 4.6–4.7 % |
| P(level cleared by a later trade ≤ 5 ms \| partial hit) | 0.41 % | 0.40 % |
| Partial prints cleared by the same aggressor | 22.8 % | 20.2 % |

## 5. PRICE JUMPS (main section)

### 5.1 Frequency, size, clustering

| Metric | r3 | r2 |
|---|---:|---:|
| 5 ms steps \|Δmid\| ≥ 3 / ≥ 5 / ≥ 10 | 264 / 80 / 44 | 285 / 89 / 49 |
| RV share of those steps | 81 / 79 / **77 %** | 79 / 76 / 73 % |
| Episodes (≥ 5 ticks / 50 ms, 1 s quiet) | 146 (2.43 / 100 s) | 144 (2.40 / 100 s) |
| Up-move share | 53 % | 45 % |
| Episodes per 600 s window | 4, 19, 10, 16, 14, 10, 29, 8, 7, 29 | 8, 2, 6, 18, 6, 5, 57, 12, 6, 24 |
| Inter-arrival q10/50/90 [s]; CV | 2.5 / 12.9 / 124; 1.58 | 1.7 / 6.8 / 157; 1.93 |
| P(next episode < 10 s) vs Poisson | 0.41 vs 0.22 | 0.62 vs 0.22 |
| Same direction as the previous episode | 40 % | 52 % |
| P(episode in the next 10 s \| last < 30 s ago / > 300 s ago) | 0.32 / 0.16 | 0.37 / 0.11 |

Jumps **cluster** (CV > 1, about 2× more often than Poisson within 10 s). In r3 they are spread more evenly in time than in r2, where 40 % fell into one window.
The direction of the next jump is not predictable from the previous one; r3 shows weak alternation (40 %).

### 5.2 Anatomy (how a jump forms)

| Metric | r3 | r2 |
|---|---:|---:|
| Move from pre-state, median / mean / q90 [ticks] at t0 | 5.5 / 8.5 / 11 | 5.5 / 7.5 / 10 |
| … at +1 s | 10.0 / 14.0 / 22 | 7.5 / 10.1 / 21 |
| … at +5 s | 11.3 / 14.7 / 36 | 8.0 / 9.6 / 29 |
| … at +60 s | 11.0 / 13.3 / 57 | 9.5 / 4.5 / 69 |
| Events in the 50 ms window (median) | 27 | 21 |
| Share of the move in the largest single event q50 / q90 | 0.50 / 0.91 | 0.52 / 0.91 |
| "Single-event" jumps (≥ 80 % in one event) | 18.5 % | 22 % |
| Build-up: first move → trigger, q50 / q90 [ms] | 22 / 46 | 27 / 46 |
| Build-up < 5 ms | 23 % | 11 % |
| Episodes with F in the jump direction | **90 %** | 79 % |
| Cancel-driven with no F | 10 % | 21 % |
| F volume in the window, q50 / q90 [lots] | 835 / 1694 | 376 / 1408 |
| Max F limit through the best, q50 / q90 [ticks] | 5 / 12 | 4 / 11 |
| Levels depleted in the window, q50 / q90 | 5 / 7 | 3 / 6 |

Mechanism in r3: **a series of large F orders with deep limits eats through ~5 levels over ~20–50 ms.** The book is deeper, so a jump needs more volume
(835 vs 376 lots), but the F flow is "stronger" (F max 50 114 vs 26 005; deep limits 25 % vs 16 %).
After the trigger the move continues: the median doubles from 5.5 to 10–11 ticks within 1–5 s and **does not revert** up to 300 s (median 12.75).

### 5.3 Precursors (causal, 5 ms grid, label = trigger in (t+5 ms, t+55 ms], base 0.12 %)

| Feature | AUC r3 | AUC r2 |
|---|---:|---:|
| −min(L1+L2) over sides (thin side) | **0.900** | **0.928** |
| \|Δmid\| last 200 ms | 0.803 | 0.868 |
| \|Δmid\| last 1 s | 0.794 | 0.767 |
| Gap L1 → L2 (max over sides) | 0.674 | 0.747 |
| Spread | 0.605 | 0.699 |
| −min(number of levels) | 0.686 | 0.356 |
| −time since last episode (label: episode in 10 s) | 0.688 | 0.727 |

**Thin-side guard** (r3; for r2 see `results/r2_jump_guard.json`):

| L1+L2 < X | Time share | Precision | Lift | Recall | Direction correct |
|---:|---:|---:|---:|---:|---:|
| 50 | 1.6 % | 1.16 % | 9.5 | 15 % | 63 % |
| 150 | 7.7 % | 0.86 % | 7.0 | 54 % | 69 % |
| 300 | 16.1 % | 0.62 % | 5.1 | 82 % | 72 % |
| 500 | 23.4 % | 0.48 % | 3.9 | 92 % | 72 % |

Precision is low in absolute terms (≤ 1.2 %), but this is a **one-sided** guard: we only withdraw the quote on the thin side. Its cost is fill volume lost on that side,
not a full trading pause.

**Escape** (share of the F volume hitting the retreating side in (t0−50 ms, t0+50 ms] that arrives *after* our cancel would land):

| Signal | r3 | r2 | Signal lead before trigger q50 |
|---|---:|---:|---:|
| Retreating side L1+L2 < 300 (in the 300 ms before t0) | **87 %** | 78 % | 270 ms |
| Retreating side L1+L2 < 150 | 61 % | 61 % | 111 ms |
| First 2-tick move in the jump direction | 12 % | 20 % | 8 ms |

Caveat: this is the volume reaching the *whole* level, not our order. At the back of the queue the loss is concentrated in the last lots of the sweep,
so the actual escape can be higher or lower. It needs a test in the official simulator.

### 5.4 Trading on the jump (1 lot, 5 ms on entry and exit, liquidation)

| h | Follow r3 (mean ± SE; halves) | Follow r2 | Fade r3 | Mid continuation after entry r3 |
|---|---|---:|---:|---:|
| 50 ms | −1.19 ± 0.21 | −2.99 | −4.75 | +1.78 |
| 200 ms | −0.11 ± 0.27 | −1.83 | −5.64 | +2.76 |
| **1 s** | **+1.14 ± 0.50 (1.17 / 1.11)** | −2.02 ± 0.96 | −6.66 | +3.90 |
| 5 s | +1.90 ± 1.10 (0.05 / 3.31) | −2.54 | −7.37 | +4.64 |
| 30 s | −0.46 ± 2.23 | −2.24 | −4.90 | +2.22 |

Continuation after the jump exists in **both** rounds (mid +2 to +4 ticks after entry). In r2 the cost of crossing the wide post-jump spread ate it;
in r3 it covers the cost on a 1–5 s horizon. With 146 episodes and t ≈ 2.3, this is **a candidate, not evidence**. Size is limited by the depth after the jump.
Inventory has to fit inside ±100.

### 5.5 Maker damage per jump

Median F volume hitting the retreating side per episode is 853 lots (q90 1710). The median 1 s move is 10 ticks, so a stale touch quote that gets filled
loses about 10 ticks/lot. Illustration: if 50 lots get filled in every episode, that is −500 per event × 146 episodes ≈ **−73 000** per 6000 s, just from being filled *in* a jump.
That is the order of magnitude of the `s1` losses on r2.

## 6. Maker and taker economics (5 ms grid)

**Maker markout at the touch (all market resting volume)**, vs mid:

| h | 0 | 50 ms | 500 ms | 1 s | 5 s | 30 s | 60 s | 300 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| r3 all | +0.55 | +0.18 | −0.67 | −0.91 | −0.86 | **−0.22** | **−0.03** | **+0.36** |
| r3 tail (clears the level) | −0.02 | −0.71 | −1.71 | −2.16 | −2.05 | −0.78 | −0.50 | +0.73 |
| r2 all | +0.53 | +0.24 | −0.38 | −0.40 | −0.45 | −0.46 | −0.49 | −0.98 |

**By depth** (r3, 1 s / 5 s / 30 s): touch −0.62 / −0.59 / −0.19; 1 tick −1.24 / −1.11 / −0.27; 2 ticks −3.3 / −3.6 / −0.11; 3–5 ticks −5.1 / −4.7 / −1.1.
Depth ≥ 6: 36 events, 5 s mean +1.0, but the volume-weighted average is −3.9. The r2 "deep stink order" hypothesis **does not carry over**.

**By aggressor size** (touch, 1 s): ≤ 20 lots +0.20, 21–60 +0.11, 61–150 −0.08, 151–500 −0.51, 501–1500 −1.17, > 1500 −2.10.
The queue-position effect still holds but is weaker than in r2.

**Regime gate** (trailing-vol quartile → next block): 10 s blocks −0.24 / −0.15 / −1.03 / −1.76 / −1.81 (corr −0.20); 60 s blocks −0.39 / −0.58 / −1.17 / −1.10 / −1.71 (corr −0.28).
More monotone than in r2, but the calm quartiles are still negative.

**Taker** (grid, entry at t + 5 ms, 1 s vs mid / liquidation): every F −0.05 / −0.69; F ≥ 500 **+0.65 / +0.01**; F ≥ 1500 +0.91 / +0.27 (n = 552).
Momentum Δmid over the last 200 ms, top/bottom 2 %: +1.78 / +1.22 vs mid at 1 s. These are the same events as in §5.4, not an independent confirmation.

## 7. H1–H5 for r3

| H | Verdict |
|---|---|
| H1 spread | S=1 81.6 %, S=2 14 %. FIFO contest; inside-spread about 18 % of the time. |
| H2 F information | Drift monotone to about 1 s (0.86, t = 15), then partial reversion (0.57 at 30 s). Information plus overshoot. |
| H3 5 ms | Not a bottleneck for cancels (0.4 %). For jumps: 23 % build up < 5 ms, while reacting to price saves only 12 %. **Only a book-depth signal gives enough lead (median 111–270 ms).** |
| H4 γ | σ² = 19.4 tick²/s; dominated by jumps (77 % of RV in 44 steps), so AS calibration does not apply. A risk cap should come from the jump size (median 10 ticks, q90 22 at 1 s). |
| H5 OBI | \|OBI1\| ≥ 0.8: P(direction \| move ≤ 50 ms) = 0.81 / 0.82, P(move) 22–23 %, E[Δmid] 0.13 tick. OBI is a weaker signal than absolute thinness (AUC 0.90). |

## 8. Decision matrix (protocol §9)

| Criterion | r3 | Verdict |
|---|---|---|
| F frequency | 9.4/s | Maker only with jump protection; a naive maker is negative |
| ρ1 | +0.08 (100 ms), +0.11 (1 s) | Persistence, not bounce |
| Spread 1 tick | 81.6 % | Queue priority; `modify_order` only shrinks |
| Adverse selection at 50 ms | ΔM 0.31, t 14; depleting 1.09 | Asymmetric guard needed; in r3 it should be a **thin-side guard** |
| \|t\| < 2 | no | — |

## 9. Testable hypotheses (official simulator, predeclared)

Baseline: the current team incumbent on `round3_public.csv`, plus 10 × 600 s windows with warmup preserved. One flag per trial.

1. **Thin-side guard:** do not keep a quote on a side with L1+L2 < X (X ∈ {150, 300, 500}); return when it is back above 1.5X.
   Rejection rule: PnL ≤ baseline in ≥ 6 of 10 windows, or fill volume drops by > 40 % with no PnL gain.
2. **Jump-follow taker:** IOC in the jump direction at the t0 trigger (≥ 5 ticks / 50 ms), 1 s holding horizon, size ≤ the post-jump opposite L1, inventory cap.
   Reject if either half of the tape is ≤ 0, or if r2 (known negative) is not reproduced as negative in the simulator.
3. **Never fade jumps:** inventory skew must not lean against a fresh jump in the first 5 s (fade = −5 to −7 ticks).
4. **Post-jump cooldown:** after an episode, widen or pause the maker for N seconds (P(next < 30 s) ≈ 0.32 vs 0.16 baseline).
5. (Low priority) a long horizon for unwinding maker inventory (reversion at 30–300 s) instead of aggressive flattening.

## 10. Limitations

- Markouts and escape describe the volume of tape participants, not our order. Queue position is approximated.
- Heavy tails: about 146 episodes; SEs for 5–30 s horizons are wide; results in §5.4 are borderline (t ≈ 2.3).
- r2 and r3 differ in book depth and flow strength, and the sign of jump-follow profitability flips between rounds. **Do not assume r3 = private r3.**
- The 5 ms grid (Modules II–VI) has single-grid resolution for horizons ≤ 5 ms. The jump section uses the event-level replay.

Script hashes (SHA-256): `jump_events.py` 0f38a48d…, `jump_anatomy.py` e4e6ee91…, `jump_guard.py` 268a42cb…;
grid scripts as listed in `research/round2/EDA_ROUND2.md`.
