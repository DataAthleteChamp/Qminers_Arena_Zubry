# Round 2 public tape: microstructure EDA (`round2_public.csv`)

**Research only. No strategy changed, no simulator run, no upload.** Public tape ≠ private tape.

## Provenance

| Item | Value |
|---|---|
| Tape | `data/round0/round2_public.csv`, SHA-256 `88ff641e962540c66fa1cc4a3547585d31838d0929340150690cabb4f3cfb9f4`, 2 193 064 rows, 0–6000 s |
| Reference tape | `data/round1.csv`, SHA-256 `362e8208be1eeec32ad190d097774e26448f0d5149575a8e1b1efd1db1735940`, 12 000 s |
| Code base | HEAD `1493cf3`; scripts in `research/round2/eda/` (hashes below) |
| Method | `replay_book.py` re-implements the official matching for market-only flow (price-time FIFO, fill at resting price, F remainder dies, cancel of a filled order is a no-op). Causal, single pass. 5 ms grid = book state after all events with time ≤ grid point. |
| Units | prices in tape units, tick = 1 (gcd of all inserted prices); time in tape seconds; markouts in ticks per lot |
| SE | batch means (100 contiguous batches) — robust to short-range dependence but **understated under the heavy tails found below** |

Commands (from repo root, `$SP` = scratch dir for the npz cache):

```
uv run python research/round2/eda/replay_book.py data/round0/round2_public.csv $SP/r2.npz
uv run python research/round2/eda/analyze.py data/round0/round2_public.csv $SP/r2.npz research/round2/eda/results/r2_analyze.json
uv run python research/round2/eda/extra.py $SP/r2.npz research/round2/eda/results/r2_extra.json
uv run python research/round2/eda/empty_side_and_F_limits.py $SP/r2.npz
uv run python research/round2/eda/maker_depth_size.py $SP/r2.npz
uv run python research/round2/eda/vol_gate.py $SP/r2.npz
```
(same for round1). Raw outputs: `research/round2/eda/results/`.

---

## 0. Executive summary

1. **Same order-flow generator, different price process.** Volume distributions, F rate, quote lifetimes and the C/F ratio are
   practically identical to round1 (G volume top shares 0.106/0.062/0.051…, F median 61, F q99 1543, cancel-lifetime median 288 vs 303 ms).
   But the mid variance is **20× higher**: σ² = 18.0 vs 0.90 tick²/s (60 s sampling); σ(1 s) = 3.8 vs 0.92 ticks.
2. **The variance is jumps, not diffusion.** 1 s return kurtosis is **235** (r1: 3.6). Max 1 s move: 111 ticks. 5 ms steps with |Δmid| ≥ 3 ticks
   (285 of them, 0.05/s) carry **79 %** of total realized variance; |Δmid| ≥ 10 ticks (49 steps) carry **73 %**. Round1 had zero steps ≥ 3.
3. **Passive making at the touch loses on this tape.** Aggregate maker markout (all market resting volume) vs mid: +0.53 at 0 ms → −0.40 at 1 s → −0.45 at 5 s
   (liquidation basis −1.07). Round1: +0.07 at 1–5 s. This explains the `s1` losses (−43k to −147k).
4. **Queue position is the main lever.** At the touch, prints from small aggressors (≤150 lots) have a **positive** 1 s markout (+0.11 to +0.42), and big ones
   (≥500 lots) a strongly negative one (−0.74 to −1.38). With mean L1 ≈ 1100 lots, a back-of-queue joiner gets filled almost exclusively by the toxic big ones.
5. **Taker / momentum does not pay after 5 ms latency + spread** (follow-F: −0.31 vs mid at 1 s; −0.95 liquidation). Only large F (≥500) is ≈ 0 vs mid (+0.12 ± 0.10 at 1 s) and still negative on liquidation.
6. **Regime gate is causal and works directionally.** Trailing 10–60 s realized vol in its top quartile is followed by a maker markout of −1.2 to −1.6 ticks/lot.
   Calm quartiles give ≈ −0.3 to +0.1. Round1 shows no such relation.
7. **The drift (−310 ticks) is not tradable signal**: t = −0.94 vs the 60 s vol. The losses come from the jump windows (3600–4200 s: −363 ticks, σ(1 s) = 6.2).

---

## 1. Module I — hygiene and the price space

| Metric | r2 | r1 |
|---|---:|---:|
| Tick (gcd of prices) | 1 | 1 |
| Price range | 9444–10017 | 9988–10098 |
| Δt between events q50 / q90 / q99 / q99.9 [ms] | 1.79 / 6.36 / 14.0 / 23.8 | 1.80 / 6.33 / 13.7 / 22.3 |
| Δt = 0 | 0 % | 0 % |
| Time monotone; insert OrderId strictly increasing | yes; yes | yes; yes |
| One-sided / empty book (wall-clock) | 0.068 % | 0.013 % |
| Crossed book | 0 | 0 |
| Crossing (marketable) G inserts | 0 | 0 |

**Generator artifacts.** None of the periodic kind. Phase χ² (20 bins) for the 1 s and 100 ms periods: 21.4 and 12.2 at 19 dof, i.e. uniform.
The FFT peaks of the 1 ms counts sit at 0.05–0.17 Hz (activity clustering, not a clock). Spread is not constant.
The synthetic signature is the **identical flow parameterisation across rounds**, and the fact that aggression only comes from F (no marketable G).
G volume has a geometric-like body (1 lot = 10.6 %) and an extreme tail (max 72 482). The F volume body is flat (≈1.25 % for each of 5–15 lots); mean 162, median 61.

**New in r2: F limit prices reach deep.** Ticks through the opposite best: 0 → 38.7 %, 1 → 41.5 %, 2 → 7.9 %, ≥3 → ~8.5 % with a tail to 30+
(r1: 0/1 → 97 %, ≥2 → 1.2 %). An empty opposite side happens 3.6 times per 100 s (r1: 0.96). The median duration is 10 ms, but the mid change across it is up to 53 ticks (q99 47; r1 max 2.5).

## 2. Module II — spread and book geometry (time-weighted, 5 ms grid)

| Metric | r2 | r1 |
|---|---:|---:|
| Mean spread [ticks] | 1.230 | 1.071 |
| P(S=1) / P(S=2) / P(S≥3) | 83.9 % / 11.6 % / 4.5 % | 93.0 % / 6.9 % / 0.1 % |
| Mean depth bid L1..L5 | 1112 / 1085 / 302 / 95 / 36 | 1326 / 1244 / 259 / 45 / 6 |
| Median depth bid L1..L5 | 686 / 716 / 96 / 0 / 0 | 901 / 850 / 67 / 0 / 0 |
| CumVol L1, L2, L3, L5 (both sides) | 2244, 4407, 5001, 5275 | 2632, 5107, 5619, 5724 |
| Slope (L1..L5, per level) | −266 | −340 |
| OBI1 mean / sd / skew | −0.009 / 0.635 / 0.02 | 0.002 / 0.634 / −0.00 |
| OBI1 ACF 10 ms / 100 ms / 1 s | 0.93 / 0.51 / 0.00 | 0.95 / 0.62 / 0.01 |
| OBI3 ACF 10 ms / 100 ms / 1 s | 0.96 / 0.70 / 0.04 | 0.98 / 0.80 / 0.10 |

The book is a **two-level wall**: about 1100 lots at each of L1 and L2, then almost nothing (median L4 = 0). The slope is negative.
Consequence: a sweep that eats L1+L2 (4.7 % of F are larger than the opposite L1+L2) falls into a void, and the side gets refilled at a new price.

## 3. Module III — aggression, toxicity, impact

- F: 53 423 in total (8.9/s); 2087 unfilled; mean interval between filling aggressions 117 ms (q10/50/90 = 12/78/273 ms).
- Traded / opposite L1: mean 2.15, median 0.12. 17.8 % deplete the best level; 14.0 % hit more than one level. Buy share 49.7 %.

**Post-trade drift ΔM(h) = D·(M(t+h) − M(t⁻)) [ticks], t from batch-means SE:**

| h | 5 ms | 20 ms | 50 ms | 100 ms | 200 ms | 500 ms | 1 s | 5 s | 30 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| all r2 | 0.16 (12) | 0.21 (12) | 0.26 (11) | 0.32 (11) | 0.43 (11) | 0.55 (12) | 0.56 (13) | 0.58 (10) | 0.57 (5.5) |
| depleting r2 | 0.81 | 0.91 | 0.99 | 1.08 | 1.21 | 1.30 | 1.27 | 1.24 | 0.97 |
| non-depleting r2 | 0.02 | 0.06 | 0.10 | 0.16 | 0.26 | 0.39 | 0.41 | 0.43 | 0.48 |
| all r1 | 0.08 | 0.09 | 0.11 | 0.12 | 0.15 | 0.24 | 0.28 | 0.28 | 0.27 |

The drift rises monotonically up to about 500 ms and then **does not revert** (permanent impact). By the protocol's criterion, F carries information.
In r2 it is about 2× more informative than in r1, even for small, non-depleting prints.

**VPIN** (bucket = total/600 = 11 665 lots, window 20): q10/50/90 = 0.14 / 0.17 / 0.22 (r1 0.10 / 0.13 / 0.16).
Correlation with the |Δmid| of the next bucket: −0.03. **VPIN has no predictive value here.**

## 4. Module IV — OFI, cancels, lifetimes, 5 ms latency

**OFI (Cont–Kukanov–Stoikov, L1)** — contemporaneous regression ΔM = β·OFI on non-overlapping windows:

| Window | β [ticks/lot] r2 | R² r2 | R² r1 | corr(OFI_t, ΔM_t+1) r2 | corr(signed agg. volume_t, ΔM_t+1) r2 / r1 |
|---|---:|---:|---:|---:|---:|
| 50 ms | 4.5e−5 | 0.004 | 0.007 | 0.034 | 0.074 / 0.085 |
| 200 ms | 1.0e−4 | 0.020 | 0.034 | 0.066 | 0.142 / 0.183 |
| 1 s | 2.2e−4 | 0.065 | **0.266** | 0.020 | 0.051 / 0.168 |
| 5 s | 3.1e−4 | 0.093 | **0.441** | 0.026 | −0.002 / 0.021 |

In r1 the book flow explains the price (R² 0.44 at 5 s). In r2 it explains only 9 %, so the price moves mostly **without** a matching L1 flow (jumps/relocations).
The best predictor of the next 200 ms is the signed aggressive volume of the last 200 ms (corr 0.14). Its magnitude does not cover costs (§6).

**Cancels / lifetimes:**

| Metric | r2 | r1 |
|---|---:|---:|
| Cancel-to-Fill (orders) | 6.11 | 6.55 |
| Cancelled order lifetime q10/50/90 [ms] | 70 / 288 / 906 | 72 / 303 / 927 |
| % cancelled < 5 ms | 0.04 % | 0.05 % |
| Fully filled order lifetime q10/50/90 [ms] | 48 / 290 / 811 | 79 / 376 / 906 |
| Inserts at/inside the touch | 53 % | 57 % |
| Best-level episode q10/50/90 [ms] | 11.5 / 132 / 1220 | 21 / 459 / 1986 |
| % best-level episodes < 5 ms | 4.7 % | 3.0 % |
| How an episode ends: improved / trade / cancel | 51 / 31 / 17 % | 51 / 36 / 13 % |

**H3 (latency).** Tape participants are slow relative to 5 ms. When a print hits a level and the level survives,
the probability that the level is cleared by a *later* trade within 5 ms is 0.4 % (within 100 ms 6.9 %, within 1 s 34 %).
Meanwhile, 20 % of partial prints are cleared by **the same** aggressor in the same event, which no cancel can prevent.
Only 2.4–2.6 % of aggressions arrive < 5 ms after the previous one in the same direction.
**5 ms is not a bottleneck for reacting to prints; it is for single-event sweeps and relocations.**

## 5. Module V — time series and regimes

| Metric | r2 | r1 |
|---|---:|---:|
| ρ1, ρ2, ρ5 (100 ms) | **+0.142**, +0.033, +0.009 | 0.002, −0.003, 0.006 |
| ρ1, ρ2, ρ5 (1 s) | +0.033, −0.068, +0.038 | 0.007, −0.003, 0.005 |
| ρ1 (5 s) | +0.005 | −0.009 |
| VR(q), base 100 ms, q = 2/5/10/50/300 | 1.17 / 1.31 / 1.33 / 1.40 / 1.57 | 1.00 / 1.00 / 1.02 / 1.00 / 0.96 |
| VR(q), base 1 s, q = 2/5/10/50/300 | 1.02 / 0.95 / 1.01 / 1.13 / 1.63 | 1.00 / 1.01 / 0.99 / 0.97 / 0.71 |
| ACF of log RV(1 s), lag 1 / 10 / 60 | 0.12 / 0.07 / 0.01 | 0.01 / 0.00 / −0.01 |

**Volatility signature** RV/s [tick²/s] for Δτ = 5 ms … 60 s. r2: 10.9 → 11.4 (100 ms) → 14.4 (1 s) → 14.6 (5 s) → 17.9 (60 s), rising.
r1 is flat at about 0.72–0.90. The rising signature is the opposite of bid-ask bounce: sub-second persistence (gradual relocation after shocks) plus clustered vol.
There is **no** mean-reversion regime to support spread harvesting.

600 s windows (r2):

| t0 [s] | 0 | 600 | 1200 | 1800 | 2400 | 3000 | 3600 | 4200 | 4800 | 5400 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ΔMid | −98 | −27 | +38 | −13 | +24 | +22 | **−363** | −103 | +203 | +7 |
| σ(1 s) | 2.4 | 1.3 | 3.0 | 3.7 | 3.4 | 3.0 | **6.2** | 2.8 | 5.2 | 4.4 |
| Maker mo5s | −0.39 | +0.01 | −0.25 | −0.54 | −0.26 | −0.13 | **−1.54** | −0.41 | +0.56 | −1.27 |

**Jumps.** In the 5 ms step with |Δ| ≥ 3: 44 % had aggressive volume in the jump's direction, 56 % had no aggression at all.
Those 56 % are book relocations through inserts/cancels; some are probably the second phase after a sweep (not verified).
Post-jump continuation (|Δ| ≥ 3): +0.6 at 50 ms, +1.0 at 200 ms, −0.4 at 5 s. SE about 0.6–1.2, so no significant reversion or continuation.

## 6. Maker and taker economics (key for the decision)

**Maker markout by distance from the best** [ticks/lot; edge = vs pre-trade mid]:

| Depth | Volume share | Edge | 1 s | 5 s | 30 s | Liquidation 5 s |
|---|---:|---:|---:|---:|---:|---:|
| 0 (touch) r2 | 81 % | +0.42 | −0.33 | −0.47 | −0.48 | −1.08 |
| 1 r2 | 17 % | +1.60 | −0.53 | −0.16 | −0.24 | −0.84 |
| 2 r2 | 1.5 % | +2.68 | −2.16 | −1.84 | −1.19 | −2.69 |
| 3–5 r2 | 0.6 % | +4.0 | −2.6 | −2.6 | −4.2 | −3.5 |
| ≥6 r2 | 0.05 % | +7.4 | +1.3 | **+8.6** | +20 | +7.8 |
| 0 r1 | 86 % | +0.69 | +0.03 | +0.02 | +0.05 | −0.51 |
| 1 r1 | 14 % | +1.12 | +0.33 | +0.32 | +0.36 | −0.21 |

Depth ≥6 rests on only **28 aggressor events / 22 clusters (61 % positive)**. That is a hypothesis, not evidence.

**Touch markout by aggressor size (r2 / r1, 1 s):**

| F [lots] | 1–20 | 21–60 | 61–150 | 151–500 | 501–1500 | >1500 |
|---|---:|---:|---:|---:|---:|---:|
| Touch volume share r2 | 1.7 % | 7.3 % | 15.6 % | 29.2 % | 20.9 % | 6.4 % |
| mo1s r2 | +0.42 | +0.25 | +0.11 | −0.22 | −0.74 | −1.38 |
| mo1s r1 | +0.43 | +0.36 | +0.27 | +0.12 | −0.19 | −0.63 |

**By own-side OBI1 before the fill (r2, mo500ms):** −0.26 at own OBI ≤ −0.8 (thin own queue), rising to −0.81 at ≥ 0.8 (thick own queue).
This is the queue-position effect again: with a thick own queue, only a big, informed F gets through.

**Taker after a signal with 5 ms latency** (entry at the opposite best at t+5 ms, value vs mid / liquidation):

| Signal | n | 200 ms | 1 s | 5 s | Liq. 1 s |
|---|---:|---:|---:|---:|---:|
| Follow every F | 51 336 | −0.44 | −0.31 | −0.29 | −0.95 |
| F depleting the best | 9 144 | −0.78 | −0.72 | −0.75 | −1.48 |
| F ≥ 500 lots | 3 478 | −0.14 | +0.12 ± 0.10 | +0.08 ± 0.23 | −0.53 |
| Agg. volume of last 200 ms, top/bottom 2 % | ~2 400 | +0.01 / +0.05 | +0.29 / +0.35 | +0.86 / +0.76 | — |

The last row is contaminated by heavy tails (a few crashes) and at 5 s by the global drift. **Do not treat it as alpha without a test in the official simulator over several windows.**

**Causal regime gate** (trailing-vol quartile → maker markout over the next block, r2):

| Block | Q1 | Q2 | Q3 | Q3–q90 | >q90 | corr |
|---|---:|---:|---:|---:|---:|---:|
| 10 s | −0.30 | −0.10 | +0.11 | −1.16 | −1.60 | −0.13 |
| 30 s | −0.37 | −0.29 | +0.05 | −1.21 | −0.89 | −0.19 |
| 60 s | −0.09 | +0.08 | −0.66 | −1.39 | −0.50 | −0.23 |

r1: all buckets are +0.03 to +0.11, corr ≈ 0. Not monotone, so the gate removes the worst tail but does not by itself produce a positive edge.

## 7. Hypotheses H1–H5 (gemini spec)

| H | Verdict |
|---|---|
| **H1** spread | S=1 84 %, S=2 12 %, S≥3 4.5 %. Mostly a FIFO contest. Inside-spread is possible about 16 % of the time and gives **front-of-queue** position, which is the only place with positive small-F markouts. |
| **H2** F information | **Permanent drift**, t ≈ 10–13 (batch SE), monotone up to 500 ms, no reversion up to 30 s. Not noise. |
| **H3** 5 ms | Cancels < 5 ms: 0.04 %; best-level episodes < 5 ms: 4.7 %; P(clear by a later trade ≤ 5 ms after a partial hit) = 0.4 %. Latency does not block reactive cancels; it does block avoiding a single-event sweep (20 % of partial prints). |
| **H4** γ | σ² = 18 tick²/s (60 s). **Avellaneda–Stoikov calibration is misleading** (kurtosis 235, variance = jumps). The spec's formula γ* = Δ/(Q σ² τ) gives a skew of Δ/Q per lot regardless of σ: 1 tick at Q = 60 means 0.0167 tick/lot. The 99.7 % inventory quantile cannot be computed from the tape alone; it depends on our own fill rate, so it needs a simulator sweep. Jump risk: 60 lots × a 50-tick jump = −3000 per event. |
| **H5** OBI | P(direction against the bid maker \| move within 50 ms) > 75 % for \|OBI1\| ≥ 0.8 (0.785 up / 0.819 down), but P(move ≤ 50 ms) is only 20 % and E[Δmid] about 0.1 tick. As a fill filter, own-side OBI works **the other way round** from a naive guard (§6). In r2 OBI is a much weaker predictor than in r1 (corr 0.08 vs 0.23). |

## 8. Decision matrix (protocol §9), filled in

| Criterion | r2 value | Matrix says | Verdict after EDA |
|---|---|---|---|
| F frequency | 8.9/s | Passive maker | **Only conditionally**: aggregate maker markout is negative; edge exists only at the front of the queue and in calm regimes |
| ρ1 | +0.14 (100 ms), ≈0 at 1 s | not < −0.15 → no spread harvesting | Confirmed: no bounce; VR > 1 |
| Spread 1 tick | 84 % (> 80 %) | Queue priority; use `modify_order` to reduce | Applies. `modify_order` only shrinks size and does not lose priority (simulator `_activate_modify`); cancel + re-send loses the queue. |
| Spread ≥ 2 | 16 % (< 70 %) | — | Use opportunistically: improve by 1 tick → front of a new level |
| Adverse selection at 50 ms | t = 11, ΔM = 0.26 (< 0.5); depleting ΔM = 0.99 | Guard requires ΔM > 0.5 | Apply the guard to **queue length / regime**, not to OBI direction |
| \|t\| < 2 | no | — | Pure inventory skew is not enough |

## 9. Testable hypotheses (official simulator, predeclared)

Baseline: `strategies/r0_v2_maker.py` (r1 winner) on `round2_public.csv`, full tape plus a split into the 10 windows of 600 s with warmup preserved.
One mechanism per trial, each behind a flag:

1. **Q-ahead gate:** quote at the touch only when the volume ahead of our order is ≤ X lots (X ∈ {100, 300, 600}), otherwise stand off one tick.
   Rejection rule: PnL ≤ baseline in ≥ 6 of 10 windows.
2. **Join new levels only** (inside-spread improvement when S ≥ 2), with no rejoining of an existing thick queue.
3. **Trailing-vol gate:** withdraw quotes when RV of the last 30 s exceeds the causal q75 (an expanding estimate, no future normalisation).
4. **Deep stink quotes** at 6–10 ticks with a small size. Weak evidence (28 events). Run it last, and only alongside the cap/penalty checks.
5. Taker on agg. volume of the last 200 ms (top 2 %). Expected to be rejected; cheap to test as a comparison point.

## 10. Limitations

- Markouts describe the volume of **existing** tape makers, not our order. Queue position is approximated by aggressor size and own-side OBI.
- 5 ms grid: horizons ≤ 5 ms have one-grid resolution.
- Heavy tails: batch-means SEs are optimistic, and conclusions about the tails (depth ≥ 6, momentum top 2 %) rest on dozens of events.
- One public tape; the private one may differ in its vol regime. The identical flow parameterisation r1 = r2 suggests that the flow is constant across rounds and the **price process** is what changes.

Script hashes (SHA-256): `replay_book.py` e4d49bd3…, `analyze.py` 53335f03…, `extra.py` 2855f177…,
`empty_side_and_F_limits.py` 85d8e039…, `maker_depth_size.py` 86b54351…, `vol_gate.py` df4ff13f….
