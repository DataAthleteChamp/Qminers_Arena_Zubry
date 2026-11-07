# Historia usprawnień strategii — Round 2 (Zubry)

Dokument zbiera całą drogę od `s1.py` do obecnego `strategies/r2_gfl.py`: co zrobiliśmy, co
zadziałało, co nie i dlaczego. Wszystkie liczby pochodzą z oficjalnego symulatora
(`uv run --locked`), zapisane przez `tools.run_experiment` w `research/experiments/<id>/`.
Wyniki publiczne to **nie** wyniki prywatne ani walidacyjne; jednoramienne `pnl_se` to nie
błąd różnicy sparowanej.

## 0. Najważniejsze fakty o zawodach

- Limit bez kary: **±100** (`penalty_free_inventory`); twardy limit potencjalny 1000; kara
  **10 000 / s** powyżej 100. Opóźnienie 5 ms; opłaty 0; głębokość publiczna 20 ticków.
- Taśmy lokalne: `round2_public.csv` (6 000 s, 2,19 mln zdarzeń, cena 10 000 → 9 690),
  `round1.csv` (12 000 s), `sample_v2.csv` (5 750 s), `sample.csv` (3 600 s).
- Walidacja serwerowa (12 000 s, cena końcowa 10 482): trend Kozioła **28 827**, neutralny
  **15 917**, ridge+cap ryzyka **−229 513**, konserwatywny ResearchMaker **−10 781**.
  Użytkownik zgłosił dla naszej strategii **ok. +37 800** (wersji nie zweryfikowałem;
  brak pliku wyników w repo).
- Publiczna stopa zysku **nie** przenosi się na walidację: trend 91 025 (6 000 s) → 28 827
  (12 000 s). Lokalnie nasza strategia zarabia ok. 0,17–0,21 ticka/lot, strategie Kozioła na
  walidacji 0,02–0,06.

## 1. Punkt wyjścia: przegląd `s1.py`

Strategia użytkownika: maker z ridge'em dopasowanym na `round1`
(`center = mid + 2·prediction − SKEW·q`), kwotowanie na touchu, `QUOTE_SIZE=200`, `CAP=100`.

Ustalenia z przeglądu kodu i symulatora:

- Wyjątek `"Untracked fill"` **nie** wystąpi przez wyścig zdarzeń: powiadomienia są synchroniczne,
  a cancel zlecenia już wypełnionego daje `REJECTED` bez fillu (obsłużone ścieżką `info is None`).
- Każda zmiana ceny blokowała kwotowanie do potwierdzenia anulowania (ok. 5 ms ×2).
- `QI_GATE=2.0` wyłączał bramkę (qi ∈ [−1,1]); `TOPUP_REMAINDER`, `HYSTERESIS`, `MIN_REST_US`
  były martwe.
- Wyniki: `round1` 477 516 (inwentarz przyklejony do ±100, wynik głównie kierunkowy);
  `round2_public` −43 149 … −146 985 (rośnie strata z rozmiarem).

## 2. `s1_replace.py` — wymiana zlecenia bez czekania na ack

Flaga `REPLACE_ON_MOVE`: wysyłamy cancel i od razu nowe zlecenie.

- **Błąd v1:** zlecenia anulowane przestały rezerwować pojemność. Stare zlecenie mogło się
  wypełnić w 5 ms i nowe też → inwentarz > 100. `breach_penalty = 246 770` (`r1-s1-replace`).
- **v2:** anulowane zlecenia nadal rezerwują pojemność; potrzebny mniejszy rozmiar.

| QUOTE_SIZE | round1 kontrola → replace | round2_public kontrola → replace |
|---|---|---|
| 25 | 178 576 → 188 589 (+5,6%) | −43 149 → −44 942 |
| 50 | 301 791 → 315 095 (+4,4%) | −63 758 → −71 789 |
| 200 | 477 516 (kontrola) | −146 985 → −145 609 |

Wniosek: małe, niespójne między taśmami; zysk na `round1` nie powtórzył się na `round2`.

## 3. EDA `round2_public` — dlaczego jest „bardziej złożony”

Mikrostruktura ta sama co `round1` (mediana wolumenu 15, 51% insert / 49% cancel, ~33
transakcji/s), ale **proces ceny** inny:

| | round1 | round2_public |
|---|---|---|
| zakres mida | 9 991–10 094 | 9 456–10 008 |
| σ zmiany mida w 1 s | 0,93 | 3,91 |
| spread = 1 tick | 93% | 84% |
| spread ≥ 3 | 0,1% | 4,5% |

- Załamanie ok. 3 600–4 500 s (−217 ticków w jednym oknie 5 min); zmienność skupiona w epizodach.
- Skoki ≥3 ticki (240 zdarzeń): 55% to wstawienie zlecenia `G` (nowa cena po luce), 30% sweep,
  15% anulowania; 56% skoków 5 ms bez żadnej agresji (`EDA_ROUND2.md`).
- **Kiedy** skok: `v30` (RMS zmian mida co 1 s z 30 s) AUC **0,906**; w spokojnym reżimie
  (`v30<3`) model zmienność+spread+głębokość AUC **0,934** (AP 0,38 vs baza 0,02), uczony na
  1. połowie, testowany na 2.; luki, anulowania, wyczerpywanie kolejki nic nie dodają.
- **W którą stronę:** praktycznie nieprzewidywalne (AUC cech kierunkowych 0,45–0,56, niestabilne
  między połowami; 46–47% skoków w górę).
- AUC 0,906 z logistyki blueprintu = AUC samego `v30` — pozostałe cechy nic nie dodają.

## 4. Blueprint (`r2_blueprint.py`)

Implementacja dokumentu „Round 2 Unified Strategy Blueprint” (klasyfikator skoków,
cap zależny od zmienności, throttle trend+flow, kwotowanie wewnątrz spreadu, bramka kolejki).

| wariant | round2_public |
|---|---|
| pełny blueprint | **−193 950** |
| bez wejścia do środka spreadu (`IMPROVE`) | −21 193 |
| bez `IMPROVE` i bez bramki kolejki (`GATE`) | **+21 490** |
| goły maker (bez warstw ryzyka) | −127 278 |

Wnioski: wejście do środka spreadu i bramka kolejki szkodzą (fille przy skokach); warstwy
ryzyka (jump/vol cap/trend throttle) dają ok. +149k względem gołego makera. round1: 176 929.

## 5. Nakładki z literatury (`r2_gfl.py`)

Z dokumentu Guéant–Fodra–Xu wzięliśmy tylko to, co się obroniło:

- **Kara kwadratowa za pozycję** `2·ETA·q` (Fodra–Labadie): `ETA=0.05`. Obniża ryzyko (pozycja
  q95 100 → ~52, `pnl_se` −40–50%) bez istotnej zmiany PnL (round2 21 490 → 17 003,
  round1 176 929 → 183 093).
- **Błąd specyfikacji:** `floor/ceil` przesuwa kwotę o cały tick przy dowolnie małym tilcie
  (4 844 fille zamiast 17 085, −38k). Naprawione: zaokrąglanie do najbliższego ticka
  (`ROUND_NEAREST=1`).
- **MLOFI** (`KAPPA`): nic nie dał (κ z dokumentu zakłada głębokość ~20 lotów; tu ~1000) — za flagą, wyłączony.
- **Histereza wieku zlecenia** (`MIN_AGE_US`): gorzej (16 451 vs 21 490).
- Formuły Guéanta (σ², A, k) nie zaimplementowane: zakładają dyfuzję, `round2` to skoki.

## 6. Tryb obronny — największy pojedynczy skok

Gdy epizod skoków jest aktywny: cap pozycji = 0 (kwotujemy tylko stronę redukującą), rozmiar 20.
Wyzwalacze: `v30 ≥ 3,0` oraz skok ≥3 ticki w jednej aktualizacji + 3 s chłodzenia.

| wariant | round2_public | pnl_se |
|---|---|---|
| bez obrony | 17 003 | 5 723 |
| tylko spread ≥2 / głębokość <400 | 10 789 / 16 415 | |
| tylko czasomierz po skoku | 30 230 | 5 076 |
| tylko `v30 ≥ 3` | 52 456 | 4 345 |
| **`v30 ≥ 3` + czasomierz** | **54 315** | **3 965** |

Rozbicie PnL (gorące sekundy = `v30 ≥ 3`, 24,6% czasu): w gorących sekundach −38 941 → −1 846;
w spokojnych bez zmian (+55 944 vs +56 161); max obsunięcie 18 894 → 1 376. Najgorszy krok 1 s
niemal bez zmian (−1 416 → −1 281): **pierwszego uderzenia nie unikniemy** (opóźnienie 5 ms).
Plateau progu `v30` 2,0–4,0 daje 51–56k; `DEF_CAP=0` jest najlepszy (10 → 38k, 25 → 17k).
round1: bez zmian (183 093) — obrona nie włącza się w spokojnym rynku.

## 7. Strategia Kozioła (`r2_koziol_+28k.py`) — porównanie

- Trend-target ±100 (EMA 3/30/120 s), siatka 3 poziomów, maszyna stanów, ridge 11 cech.
- round2_public **91 025**, round1 **149 143**, walidacja 28 827.
- W gorących sekundach +46 742 z **trzymanej pozycji** (markout fillów ≈ 0), nie z kwotowania.
- Sygnał trendu: 1. połowa taśmy ujemny (−0,10 / −3,75 / −10,1 przy 5/30/120 s), 2. połowa
  silnie dodatni (+1,6 / +8,8 / +44,6; t ≈ 3): zysk pochodzi z **jednego epizodu** (załamanie i odbicie).
- Spread capture ~ taki sam jak u nas (177k); różnica w składniku kierunkowym.

## 8. Harness odporności (`research/robust/robust_eval.py`)

Ocena na wielu taśmach i blokach 3000 s z ciągłym inwentarzem (jak raport walidacji):
`round2_public`, `round1`, `sample_v2`, `sample` + taśmy lustrzane (`make_mirror.py`:
cena → 20000−cena, strony A↔B; w `data/derived/`, niecommitowane). Lustro: `r2_gfl` identyczny
(symetryczny), trend Kozioła 91 025 → 89 365, neutralny 57 317 → 50 180.

| kandydat (`USE_JUMP=0`) | r2_pub | round1 | sample_v2 | suma 4 taśm |
|---|---|---|---|---|
| Koziol trend | 91 025 | 149 143 | 107 115 | 347 591 |
| Koziol neutralny | 57 317 | 174 514 | 122 713 | 361 097 |
| `r2_gfl` rozmiar 60 | 59 787 | 194 385 | 131 337 | 385 387 |
| `r2_gfl` rozmiar 90 | **78 588** | 240 143 | 162 662 | 481 469 |
| `r2_gfl` rozmiar 120 | 79 121 | 272 959 | 184 045 | 536 201 |

Decyzje:
- **`USE_JUMP=0`** (logistyka dopasowana do taśmy publicznej szkodzi na każdej taśmie).
- **`BASE_SIZE=90`**: ok. +25% na każdej taśmie przy tym samym obsunięciu; 120 nic nie dodaje
  na `round2_public` (+533), a pozycja stoi na limicie (q95 99–100, obsunięcie +60%).
- Odrzucone: **cel pozycji z trendu EMA** (r2 +, ale round1 gorzej przy 60 lotach — niestabilne),
  **siatka 3 poziomów** (−20…−29k na r2, głębokie poziomy obrywają przy skokach),
  **zmiana ETA** (0,03/0,08 bez poprawy), **CHOP jako wyzwalacz obrony** (−1,5…−3,3k),
  **TTM Squeeze** (stan „squeeze ON” prawie nie występuje: mid skacze o pełne ticki).
- CHOP wysoki = migotanie mida → P(skok w 1 s) 7,6–8,3% (≥40) vs baza 2,4%; AUC rośnie
  0,787 → 0,870 (v30+S+CHOP), ale predykcja nie przekłada się na PnL jako wyzwalacz.

## 9. Analiza fillów (gdzie jest edge)

Fille z `round2_public` (wersja rozmiar 60, spokojny reżim, markout 1 s w tickach/lot):
średnio **+0,147** (0,2 s: +0,27; 5 s: +0,15) — połowa przewagi znika w pierwszej sekundzie.

| stan w chwili fillu | udział lotów | markout 1 s | 5 s |
|---|---|---|---|
| głębokość własnej strony ≤121 lotów | 19% | +0,02 | 0,00 |
| 414–1577 lotów | 40% | **+0,23–0,25** | +0,12…+0,28 |
| cena przeciw nam >0,5 ticka w ostatniej 1 s | 20% | +0,01 | −0,23 |
| cena przeciw nam ≥2 ticki w 5 s | 21% | +0,04 | −0,37 |
| spread ≥3 | 0,7% | −2,06 | −1,82 |

Uptime kwotowań (spokojny reżim): ask 85%, bid 77%; 97% przerw <50 ms (mediana 6 ms) — to
latencja wymiany; dłuższe przerwy to nasze własne capy (vol cap, throttle trendu). Dlatego
`REPLACE_ON_MOVE` daje tu niewiele.

## 10. Stan obecny `strategies/r2_gfl.py`

Domyślne ustawienia (SHA256 `eab7084a3edf6046d221d5dc165349e8dc8464edb82e2f54b227fe91c84b7f3f`):
`HARD_CAP=100`, `BASE_SIZE=90`, `USE_JUMP=0`, `USE_VOL_CAP=1`, `USE_TREND=1` (throttle cap 25),
`USE_IMPROVE=0`, `USE_GATE=0`, `ETA=0.05`, `ROUND_NEAREST=1`, `KAPPA=0`, `MIN_AGE_US=0`,
obrona: `DEF_V30=3.0`, `DEF_JUMP_TICKS=3`, `DEF_COOL_US=3_000_000`, `DEF_CAP=0`, `DEF_SIZE=20`,
`DEF_SPREAD=0`, `DEF_DEPTH=0`, `DEF_CHOP=0`, `TREND_TARGET=0`, `GRID_LEVELS=1`.
Wyniki lokalne: r2_public **78 588**, round1 240 143, sample_v2 162 662; wszystkie bloki 3000 s
dodatnie; kara 0. Przechodzi lokalny preflight; walidacja serwerowa wymagana.

## 11. Czego się nauczyliśmy

1. Publiczny PnL nie przewiduje walidacji; lokalne taśmy służą do rankingu kandydatów,
   nie do prognozy wielkości wyniku.
2. Najwięcej dała **ochrona przed epizodami zmienności** (+37k), nie przewidywanie.
   Kierunku skoków nie umiemy przewidzieć.
3. Wyniki selekcjonowaliśmy na tych samych taśmach (kilkadziesiąt przebiegów) — realny wynik
   poza próbą może być gorszy; dlatego ranking na 4 taśmach i lustrach.
4. Cechy dobrze rankujące ryzyko (spread, głębokość, CHOP) nie zawsze działają jako wyzwalacz:
   uruchamiają się w drugim etapie skoku i wycinają dobre fille.
5. Strategia bardzo mocno zależy od rozmiaru; jeśli walidacyjny zysk/lot jest cienki, większy
   rozmiar skaluje też stratę.

## 12. Otwarte kierunki (niezweryfikowane)

- Filtr kwotowania po głębokości **własnej** strony (<~400 lotów, ok. 38% lotów, markout
  ≈ 0,02–0,07) — odwrotność starej bramki, tani test (flaga).
- Mocniejszy throttle momentum przeciw nam (cap 0 zamiast 25, krótszy próg).
- Miękki, ograniczony cel pozycji tylko w gorącym reżimie.
- Wynik walidacji (`result.json`: fille, wolumen, kwantyle pozycji) → zysk/lot na walidacji
  rozstrzyga, czy problemem jest wolumen, czy selekcja negatywna.

## 13. Gdzie są artefakty

- Strategie: `strategies/r2_gfl.py`, `r2_blueprint.py`, `s1_replace.py`; kandydaci i warianty
  w `research/robust/cands/`, `research/sweep_{s1,r2,gfl,def}/`.
- Harness i notatki: `research/robust/robust_eval.py`, `make_mirror.py`, `NOTES.md`,
  `summary_*.csv`.
- Eksperymenty: `research/experiments/` (`r1-s1*`, `r2-s1*`, `r1bp-*`, `r2bp-*`, `r1gfl-*`,
  `r2gfl-*`, `r1def-*`, `r2def-*`, `*-koziol-ref`, `rob-*`).
- Commity: `3c88d99`, `3cf3ace` (gałąź `r1/pandrzej/research`, nic nie wypchnięte).
