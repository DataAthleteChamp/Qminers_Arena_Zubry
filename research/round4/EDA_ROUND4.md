# Round 4 public tape: microstructure EDA (`round4_public.csv`)

**Research only. No strategy changed, no simulator run, no upload.** Public tape ≠ private tape.
Same protocol as `research/round2/EDA_ROUND2.md` and `research/round3/EDA_ROUND3.md`. Round3 is the comparison column.

## Provenance

| Item | Value |
|---|---|
| Tape | `data/round0/round4_public.csv`, SHA-256 `61c0b6d149e5e50806f1b09ba17fa69ac3e5d8d2cf884d6f11ce17b833af8a56`, 2 398 520 rows, 0–6000 s |
| Reference | `data/round0/round3_public.csv` (SHA-256 `1021586b…`) |
| Code base | HEAD `1a37d3f`. Grid scripts are unchanged from `research/round2/eda/`, and jump scripts are unchanged from `research/round3/eda/`. One new script: `research/round4/eda/momentum_taker.py` (sha256 prefix `bc6e5dc3002c9473`) |
| Units | tick = 1; tape seconds; PnL and markouts in ticks per lot |
| Episode | Same as r3: \|mid(t0) − mid(t0 − 50 ms)\| ≥ 5 ticks, followed by 1 s quiet |
| Latency model | An order activates at the first 5 ms grid point ≥ t + 5 ms; the exit also pays 5 ms; valued at the opposite best (liquidation). The tape does not react to us. |

Commands (`$SP` = scratch dir for npz caches):

```
uv run python research/round2/eda/replay_book.py data/round0/round4_public.csv $SP/r4.npz
uv run python research/round2/eda/analyze.py data/round0/round4_public.csv $SP/r4.npz research/round4/eda/results/r4_analyze.json
uv run python research/round2/eda/extra.py $SP/r4.npz research/round4/eda/results/r4_extra.json
uv run python research/round2/eda/{empty_side_and_F_limits,maker_depth_size,vol_gate}.py $SP/r4.npz   # -> results/r4_*.txt
uv run python research/round3/eda/jump_events.py data/round0/round4_public.csv $SP/ev4.npz
uv run python research/round3/eda/jump_anatomy.py $SP/ev4.npz research/round4/eda/results/r4_jumps_J5.json
uv run python research/round3/eda/jump_guard.py $SP/ev4.npz research/round4/eda/results/r4_jump_guard.json
uv run python research/round4/eda/momentum_taker.py research/round4/eda/results/momentum_taker_r1r2r3r4.json r1=$SP/r1.npz r2=$SP/r2.npz r3=$SP/r3.npz r4=$SP/r4.npz
```

---

## 0. Executive summary

1. **Order flow and book geometry are the same as in r3.**
   - F: 9.7/s, median 63 lots, q99 1 577; C/F 6.4; median cancel lifetime 288 ms.
   - Book: 8.3 levels per side, L1–L5 depth ≈ 950 / 1 030 / 760 / 605 / 540, spread = 1 tick 81 % of the time.
   - A static snapshot of the book cannot tell r4 apart from r3.
2. **What changed is the price dynamics: r4 trends on a 1–10 s scale.**
   - Variance ratio on a 100 ms base: VR(10) = 1.65 and VR(50) = 2.78. In r3 these were 1.24 and 1.40.
   - The volatility signature rises from 16 tick²/s at 5 ms to **76 tick²/s at 10 s**, then falls back to 50 at 60 s. In r3 it stayed flat at ≈ 20.
   - σ² over 60 s is 50 tick²/s, 2.6× r3. ρ₁ of 1 s returns is +0.29 (r3: +0.11).
   - The tape drifts −445 ticks overall, but that is t = −0.8 against 60 s vol, so not a significant drift.
3. **Mechanism: aggressor sign is persistent, and so are book quotes.**
   - Autocorrelation of the signed F count per 1 s: 0.27 / 0.13 / 0.04 at lags 1 / 2 / 5 s (r3: 0.06 / 0.01 / 0; r2: ≈ 0).
   - Removing the same-second signed flow from 1 s returns leaves residuals that still autocorrelate at 0.18 (r3: 0.04).
   - So the passive side also re-quotes in the trend direction. That is consistent with a latent fair value that has momentum over a few seconds.
4. **Jumps are more frequent and continue much further.**
   - 241 episodes (4.0 per 100 s; r3: 146).
   - Anatomy is the same as r3: 92 % F sweeps, median 844 lots, 5 levels depleted, median build-up 24 ms.
   - The median move grows from 5.5 ticks at t0 to **14 at 1 s and 22 at 5 s**. In r3 it grew from 5.5 to 10 / 11.
5. **Following a jump is clearly profitable in r4.** 1 lot, latency on entry and exit, liquidation pricing:
   - **+4.72 ± 0.59 at 1 s** (halves +5.5 / +4.0; r3: +1.14 ± 0.50; r2: −2.0).
   - **+13.0 ± 1.8 at 5 s** (halves +14.7 / +11.5).
   - At 30 s it decays to +3 ± 4.
   - Fading the jump: −10 at 1 s and −18.5 at 5 s.
6. **A generic momentum taker (fixed thresholds, non-overlapping trades) works only on r4.**
   - Rule: if |mid − mid(t − 1 s)| ≥ 10, take 1 lot and hold 5 s.
   - r4: **+13.2 ± 1.6 ticks per trade, n = 264, positive in 10 of 10 600 s windows**.
   - Same rule elsewhere: r3 +1.8 ± 1.0, r2 −0.9 ± 1.5, r1 has no signals.
   - Lookbacks of 200 ms and 5 s, and thresholds of 2 / 5 / 10, all give positive r4 rows at H = 1 s and 5 s. H = 30 s is noise.
7. **Passive making at the touch is worst in r4 and does not recover.**
   - Touch markout: −1.01 at 1 s, −1.55 at 5 s. All-fills markout: −1.64 at 1 s, −2.80 at 5 s, −1.07 at 60 s, −1.44 at 300 s.
   - Unlike r3, there is no reversion at long horizons.
   - Deep fills (≥ 3 ticks from the best) lose −12 to −18 per lot at 5 s.
8. **The thin-side guard transfers.**
   - L1+L2 < 300 predicts a jump with AUC 0.89. It avoids **88 %** of the F volume that hits the retreating side, and is active 17 % of the time.
   - Reacting to price instead (first 2-tick move) avoids only 13 %.
   - The thin side gives the jump direction 78 % of the time.

---

## 1. Hygiene

| Metric | r4 | r3 |
|---|---:|---:|
| Rows / duration | 2 398 520 / 6000 s | 2 412 805 / 6000 s |
| Price range | 9146–10039 | 9732–10160 |
| Start → end mid | 9999.5 → 9555.0 (−444.5) | 10000 → 9872.5 (−127.5) |
| Δt q50 / q90 / q99 [ms] | 1.63 / 5.86 / 12.9 | 1.62 / 5.83 / 12.9 |
| Phase χ² (1 s / 100 ms, 19 dof) | **67.7 / 30.0** | 14.8 / 8.8 |
| One-sided book (time) | 0.059 % | 0.032 % |
| FFT top peaks of event rate | 0.05–0.17 Hz, 64–84× median | 0.08–0.15 Hz, 56–73× |

Timestamps are monotonic, order ids strictly increase, and there is no crossed book. 157 515 cancels refer to already-filled orders; these are no-ops, as in r2/r3.

The 1 s phase χ² is high, so event arrivals are not uniform within a second. I did not investigate this further. It may reflect burstier activity in trends, not a clock. A mid-price-based timing signal should not be built on it without a follow-up.

## 2. Book geometry

These values are identical to r3 within noise:

| | r4 | r3 |
|---|---:|---:|
| Mean depth L1..L5 (bid) | 948 / 1016 / 763 / 609 / 542 | 978 / 1036 / 755 / 605 / 533 |
| Cumulative L1/L2/L3/L5 | 1930 / 3989 / 5514 / 7808 | 1936 / 4029 / 5537 / 7812 |
| Spread 1 / 2 / 3 ticks | 81.0 / 14.5 / 3.2 % | 81.6 / 14.0 / 3.2 % |
| OBI1 ACF 10 ms / 100 ms / 1 s | 0.91 / 0.44 / 0.02 | 0.92 / 0.47 / 0.01 |

## 3. Aggression, impact, autocorrelation

| | r4 | r3 |
|---|---:|---:|
| F rate / buy share | 9.74/s / 49.7 % | 9.38/s / 49.8 % |
| Depleting best / multi-level | 22.8 % / 19.4 % | 20.7 % / 17.1 % |
| Impact all F, 5 ms / 1 s / 5 s / 30 s | 0.22 / **1.58 / 2.56** / 1.13 | 0.19 / 0.86 / 0.82 / 0.57 |
| Impact depleting F, 1 s / 5 s | 3.23 / **5.30** | 1.90 / 1.71 |
| Aggressor sign ACF, lag 1 / 5 / 20 events | 0.13 / 0.07 / 0.02 | 0.05 / 0.02 / 0.00 |
| ρ(1 s returns) lag 1 / 2 / 5 | 0.29 / 0.15 / 0.05 | 0.11 / 0.02 / −0.01 |
| corr(OFI 1 s, next-1 s dmid) | 0.21 | 0.08 |
| OFI R² contemporaneous, 1 s / 5 s | 0.17 / 0.41 | 0.12 / 0.20 |
| VPIN median / corr with next \|dmid\| | 0.24 / 0.08 | 0.19 / 0.03 |
| Kurtosis of 1 s returns / max 1 s move | 132 / 139.5 | 216 / 122.5 |

In r3, impact peaked at about 1 s and then decayed. In r4 it keeps growing to 5 s, so an F print carries information about the next several seconds.

Volatility signature (RV per s, tick²) by sampling interval:

| Interval | 5 ms | 100 ms | 1 s | 5 s | 10 s | 30 s | 60 s |
|---|---:|---:|---:|---:|---:|---:|---:|
| r4 | 16.1 | 24.1 | 38.1 | 67.3 | **76.1** | 67.7 | 49.9 |
| r3 | 14.1 | 16.4 | 20.1 | 22.9 | 21.3 | 20.0 | 19.1 |

The curve shows two regimes:
- Up to about 10 s, returns are positively autocorrelated (trend).
- From 10 to 60 s, part of the move reverts: RV falls by about a third.

This is why every momentum rule in §6 works at H = 1–5 s and fails at H = 30 s.

## 4. Lifetimes and 5 ms latency

Lifetimes are the same as in r3: median cancel lifetime 288 ms, only 0.05 % < 5 ms, and median best-level episode 124 ms.

A partially hit level is cleared by a later trade within 5 ms with probability 0.58 % (r3: 0.41 %). So 5 ms latency is not the binding constraint; what matters is information about direction.

## 5. Price jumps

### 5.1 Frequency, size, clustering

| | r4 | r3 | r2 |
|---|---:|---:|---:|
| Episodes (≥ 5 ticks / 50 ms) | **241** (4.0 / 100 s) | 146 (2.4) | 144 (2.4) |
| Per 600 s window | 8–40 | — | — |
| P(next episode within 10 s) vs Poisson | 0.62 vs 0.33 | 0.41 | 0.62 |
| Same direction as previous episode | 55 % | — | — |
| Median signed move at t0 / 1 s / 5 s / 60 s / 300 s | 5.5 / **14 / 22** / 14.5 / 14 | 5.5 / 10 / 11.3 / 11 | — / 7.5 / 8 / 9.5 |
| q90 move at 5 s | 63 | 35.5 | 29 |
| 5 ms steps ≥ 10 ticks: count / RV share | 46 / 73 % | 44 / 77 % | — |

Jumps cluster in time. If the last episode was < 30 s ago, P(episode in the next 10 s) = 0.42; if > 300 s ago, it is 0.18.

### 5.2 Anatomy

The anatomy matches r3:

| | r4 | r3 |
|---|---:|---:|
| Share with F in the jump direction | 92 % | 90 % |
| F volume in window, q50 / q90 | 844 / 1973 | 835 / — |
| Levels depleted, q50 / q90 | 5 / 7 | 5 / — |
| Build-up from first move to trigger, q50 / q90 | 24 / 46 ms | 22 / 46 ms |
| Build-up < 5 ms | 16.6 % | 23 % |
| ≥ 80 % of the move in one event | 16.6 % | 18.5 % |

On the 5 ms grid, 42 % of ≥ 3-tick steps have no aggressor volume in that step (r3: 42 %). These are cancel- or void-driven moves.

### 5.3 Precursors

Label: a trigger falls in (t + 5 ms, t + 55 ms]. Base rate 0.20 %.

AUCs:

| Precursor | r4 | r3 |
|---|---:|---:|
| −thin(L1+L2) | **0.887** | 0.900 |
| \|dmid\| over the last 200 ms | 0.847 | 0.803 |
| \|dmid\| over the last 1 s | 0.818 | 0.794 |
| Max gap between L1 and L2 | 0.678 | 0.674 |
| −min levels | 0.667 | 0.686 |
| Spread | 0.618 | 0.605 |

Thin-side guard table (r4):

| L1+L2 < X | Time on | Lift | Recall | Direction accuracy |
|---:|---:|---:|---:|---:|
| 150 | 7.8 % | 5.4 | 42 % | 73 % |
| 300 | 17.2 % | 4.6 | 79 % | 78 % |
| 500 | 24.9 % | 3.7 | 93 % | 76 % |

How much of the F volume that hits the retreating side could be avoided by pulling the quote on each signal (cancel lands after 5 ms):

| Signal | Avoided F volume | Lead before trigger, q10 / q50 / q90 |
|---|---:|---|
| Guard thin < 300 | **88 %** | 37 / 295 / 299 ms |
| Guard thin < 150 | 66 % | 0 / 157 / 298 ms |
| First 2-tick move | 13 % | 0 / 11 / 34 ms |

### 5.4 Trading on the jump

1 lot; entry at t0 + 5 ms; exit with 5 ms latency; valued at the opposite best.

Follow (mean ± SE, then the two tape halves):

| Horizon | r4 | r4 halves | r3 | r2 |
|---|---:|---:|---:|---:|
| 50 ms | −0.87 ± 0.39 | −0.37 / −1.33 | — | — |
| 200 ms | +0.68 ± 0.42 | +1.22 / +0.20 | −0.11 ± 0.27 | −1.83 ± 0.45 |
| **1 s** | **+4.72 ± 0.59** (win 69 %) | +5.50 / +4.00 | +1.14 ± 0.50 | −2.02 ± 0.96 |
| **5 s** | **+13.0 ± 1.8** (win 66 %) | +14.7 / +11.5 | +1.90 ± 1.10 | −2.54 ± 1.32 |
| 30 s | +3.3 ± 4.0 | +2.3 / +4.2 | −0.46 ± 2.2 | −2.24 ± 3.1 |

Fading at 1 s / 5 s:

| | 1 s | 5 s |
|---|---:|---:|
| r4 | −10.3 | −18.5 |
| r3 | −6.7 | −7.4 |
| r2 | −6.0 | −5.4 |

Entering in the first 50 ms is negative because of the spread plus noise. The edge comes from the next 1–5 s of continuation, not from being first.

### 5.5 Maker damage per jump

Median F volume hitting the retreating side is 915 lots per episode, and a stale touch quote loses a median 14 ticks per lot at 1 s.

At 50 lots per episode, that is 241 × 50 × 14 ≈ **−170 000** per tape. This is an upper-bound scale estimate: it assumes our lots are filled in every episode.

## 6. Momentum taker (new in r4; cross-round)

Script: `momentum_taker.py`.
- Decision every 50 ms, signal = mid(t) − mid(t − L), fixed absolute threshold X.
- 1 lot; entry at the opposite best after 5 ms; liquidation at the opposite best after H.
- One position at a time, so trades do not overlap.
- Columns: mean ± SE per trade, n, and the number of 600 s windows (out of 10) with a positive mean.

| L / X / H | r4 | r3 | r2 | r1 |
|---|---|---|---|---|
| 200 ms / 5 / 1 s | **+4.86 ± 0.36**, 459, 10/10 | +1.53 ± 0.34, 294, 8 | −1.28 ± 0.50, 313, 2 | no signals |
| 200 ms / 5 / 5 s | **+13.2 ± 1.8**, 237, 9 | +2.33 ± 1.17, 186, 10 | −1.15 ± 1.40, 151, 3 | no signals |
| 1 s / 5 / 1 s | +3.32 ± 0.21, 1337, 10 | +0.27 ± 0.22, 1042, 7 | −1.48 ± 0.33, 632, 0 | no signals |
| 1 s / 10 / 1 s | +5.46 ± 0.30, 621, 10 | +1.37 ± 0.34, 292, 7 | −1.36 ± 0.43, 228, 1 | no signals |
| **1 s / 10 / 5 s** | **+13.2 ± 1.6**, 264, 10 | +1.83 ± 0.95, 185, 7 | −0.86 ± 1.53, 125, 3 | no signals |
| 1 s / 10 / 30 s | −3.4 ± 6.6, 83, 5 | −1.3 ± 3.0 | −7.1 ± 5.2 | no signals |
| 5 s / 10 / 5 s | +3.98 ± 1.35, 386, 9 | −0.45 ± 0.86 | −0.34 ± 1.16 | no signals |
| 1 s / 2 / 1 s (low threshold) | +1.13 ± 0.13, 3005, 10 | −0.47 ± 0.11 | −1.15 ± 0.11 | −1.12 ± 0.02 |
| FADE 1 s / 10 / 5 s | −16.9 ± 1.7 | −5.1 ± 1.0 | −3.8 ± 1.5 | no signals |

Reading:
- The r4 result is not a single-parameter fluke. Every L ∈ {200 ms, 1 s, 5 s} × X ∈ {2, 5, 10} row with H ∈ {1 s, 5 s} is positive. The only exception is L = 5 s, X = 2, H = 1 s at −0.23. Almost all windows are positive.
- r3 has a weak version of the same effect at short lookback and high threshold. r2 and r1 do not have it.
- **This is a property of the r4 generator, not a universal rule.** If the private r4 tape shares its generator parameters with the public one, the edge should be there. That is an assumption to test, not a fact.
- At low thresholds on the calm tapes (r1/r2), losses of ≈ −1.1 per trade are simply the spread.

Caveats:
- 1 lot only; the tape does not react; grid pricing. A real order walks the book. After an up move we lift the ask, which is the thin side (the jump direction). Slippage for Q ≫ L1 is not modelled.
- Per-trade PnL is fat-tailed (q90 5 s move = 63 ticks). The SEs are plain SEs over trades, and trades are non-overlapping but clustered in time.
- Thresholds were chosen from a coarse grid that I saw on r4 itself. The cross-round columns are the out-of-sample check, and they say the effect is specific to the round.

## 7. Maker and taker economics (5 ms grid)

Maker markout per lot by distance from the pre-trade best (mid-based, apart from the last column):

| Depth | Volume share | Edge vs pre-mid | 1 s | 5 s | 30 s | Liquidation 5 s |
|---|---:|---:|---:|---:|---:|---:|
| 0 (touch) | 72.7 % | +0.26 | −1.01 | −1.55 | −0.73 | −2.18 |
| 1 | 20.4 % | +1.66 | −2.19 | −3.59 | −1.26 | −4.28 |
| 2 | 4.4 % | +2.63 | −6.04 | −11.6 | −1.66 | −12.4 |
| 3–5 | 2.4 % | +4.07 | −7.79 | −17.8 | −8.72 | −18.5 |

The deep fills belong to a few events: 699 aggressor events in 90 clusters of 30 s. The median event loses −13.5 per lot at 5 s, and only 29 % of events are positive. **Deep stink orders do not work in r4.**

All maker fills over the horizon:

| | 5 ms | 1 s | 5 s | 30 s | 60 s | 300 s |
|---|---:|---:|---:|---:|---:|---:|
| r4 | +0.42 | −1.64 | −2.81 | −1.06 | −1.07 | −1.44 |
| r3 | +0.45 | −0.91 | −0.86 | −0.22 | −0.03 | +0.36 |

At the touch, by aggressor size (1 s / 5 s):
- F 1–20 lots: −0.56 / −1.45.
- F > 1500 lots: −2.35 / −2.88.

In r4 even small aggressors are toxic at 5 s, because the trend continues regardless of who printed.

Own-side OBI before the fill: when our side is thin (OBI ≤ −0.8), the 5 s markout is −4.7. When our side is heavy (OBI ≥ 0.8), it is −2.1. Even the best bucket is negative.

Volatility gate: trailing-vol quartiles predict the next block's 5 s maker markout. On 10 s blocks the quartiles give −0.75 / −1.46 / −2.72 / −5.66 (corr −0.18), and on 60 s blocks −1.6 to −4.4. Every block-vol quartile is negative, so the gate reduces losses but does not make passive quoting positive.

Maker markout by 600 s window: 5 s markout ranges from −0.23 to −4.57 and is negative in all 10 windows.

Taker following any F print (5 ms latency):
- All F: −0.57 vs mid at 50 ms, +0.62 at 1 s, +1.59 at 5 s.
- Liquidation at 5 s: +0.94 for all F, +2.56 for depleting F, +3.87 for multi-level F.
- In r2 and r3 this rule was negative. In r4 it is positive at 5 s for the big and depleting prints.

## 8. H1–H5 for r4

- **H1 (spread):** The spread is 1 tick 81 % of the time. Capturing it is not enough: the touch maker loses 1.0 at 1 s.
- **H2 (F information):** Strongly confirmed. Impact grows to 5 s (2.6; depleting 5.3), and the sign of F persists (ACF 0.27 per 1 s).
- **H3 (5 ms latency):** Not binding. Precursors give 30–300 ms of lead time, and the momentum edge lives at 1–5 s.
- **H4 (gamma):** σ² = 50 tick²/s, so the inventory risk penalty is 2.6× r3. γ* from the protocol formula is 3·10⁻⁴ (r3: 8.6·10⁻⁴). The practical point is that inventory should be skewed *with* the trend, not just towards zero.
- **H5 (OBI 75 %):**
  - P(up | move, 50 ms) is 0.80 at OBI1 ≥ 0.8 and 0.19 at OBI1 ≤ −0.8, the same as r3.
  - corr(OBI1, dmid 50 ms) = 0.09.
  - The direction is correct but the move is tiny (E[dmid] ±0.16). The signal is useful for skewing, not as a taker.

## 9. Decision matrix (protocol §9)

| Finding | Implication for r4 |
|---|---|
| VR ≫ 1 up to 10 s; impact grows to 5 s; aggressor sign persists | Momentum taker or directional skew. Hold 1–5 s; do not hold for 30 s or more. |
| Fading jumps −10 / −18.5 | Never fade, and never mean-revert quotes against a move inside 10 s |
| Maker negative at every depth and in every window | Do not make symmetrically. If quoting, quote only on the trend side (e.g. after an up move keep the bid and pull the ask), and only behind the thin-side guard. |
| Thin-side guard, 88 % of hitting volume avoided | Mandatory for any resting quote; it transfers from r3 |
| 10–60 s partial reversion (RV 76 → 50) | Close out momentum positions within about 5–10 s; check whether a slow reversion overlay exists (not tested) |

## 10. Testable hypotheses (official simulator, predeclared)

Baseline: the current best submission for r4 (or `s1` if none). Data: `round4_public.csv`, plus the r3 tape as a control.

1. **Momentum taker M1.**
   - Rule: L = 1 s, X = 10, H = 5 s, size Q ∈ {1, 10, 50}, ±100 soft limit respected.
   - Accept if the simulator PnL on r4 is > 0 at Q = 10, both halves are > 0, and the PnL per lot at Q = 50 is at least 50 % of that at Q = 1, which shows depth-walk slippage is tolerable.
   - Reject otherwise.
   - Control: the same rule on the r3 tape should be ≈ 0, which confirms that it is a round-specific effect.
2. **Jump-follow J1** (subsumed by M1 if M1 passes): enter on the episode trigger, hold 5 s. Same acceptance rule.
3. **Trend-skewed maker K1.**
   - Quote only on the side that agrees with the sign of the 1 s mid change, with the thin-side guard < 300.
   - Accept if the maker PnL beats the symmetric maker by more than the paired SE on both halves.
4. **Guard G1** (carried over from r3): for any maker, add the thin-side guard. Accept if the paired delta is > 0 on r3 and r4.
5. **Do not ship any fade or mean-reversion logic below a 30 s horizon.** This is a negative result and needs no test.

## 11. Limitations

- These are tape replays, not the simulator. The tape does not react to us, the analysis uses 1 lot, there is no queue position, and fills come from grid pricing.
- Thresholds were picked on the same public r4 tape. Cross-round columns show the effect is round-specific, and the private tape may differ.
- Trades, jumps and trends cluster in time; SEs over trades understate uncertainty. Window counts (10/10) are the more robust evidence.
- The 1 s phase non-uniformity (χ² 67.7) is unexplained.
