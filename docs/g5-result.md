# Result of the G5 final test (25 Dec 2026)

The one-time test of `docs/g5-pass-mark-v5.md`, version 5.3 (owner decisions 169 and 175). Files written by the program: `docs/g5-final-result.json` and `docs/g5-final-gains.json`. No number was changed by hand.

**Question:** does one model give better 24 h UP / DOWN / NEUTRAL chances for Bitcoin than the strongest simple baseline (B3)?

| | M1: price, volatility, calendar | M2: half M1, half TimesFM | M3: M1 and five raw sources |
| --- | --- | --- | --- |
| Period | 1 Jan 2024 to 18 Dec 2026 | 2 Oct 2025 to 18 Dec 2026 | 1 Jan 2024 to 18 Dec 2026 |
| Forecasts | 4,277 | 1,748 | 4,277 |
| Gain against B3 (needs 1%) | **+2.48%** | +0.83% | +1.87% |
| Standard error | 0.35 | 0.57 | 0.26 |
| p after Holm (needs 0.05 or less) | 0.0003 | 0.07 | 0.0003 |
| Better than B0 to B4 | yes | yes | yes |
| Better in the three parts | 3 of 3 | 3 of 3 | 3 of 3 |
| Largest calibration error (0.05 or less) | 0.033 | 0.057 | 0.044 |
| **Result** | **pass** | **no pass** | **pass** |
| Direction only (UP against DOWN) | no pass, p = 0.42 | no pass, p = 0.97 | no pass, p = 0.49 |

## What we may say

- M1 and M3 passed the history test. The advantage is about **the size of the next move**: a calm day or a large move. **There is no advantage for the direction.**
- M3 is not better than M1. The five sources gave no extra help here.
- TimesFM did not make M1 better in this test.
- **The live app does not use M1 yet.** Chronos and TimesFM, the forecasts of the app, did not pass this test: TimesFM was tested only as half of M2, and Chronos not at all.
- It is a result on history. Section 5 of the rules asks for a live check of 30 days before the next claim. Nothing here says "long term", "stable" or "profit".

## What happened on the way

- The sealed set was first downloaded with version 5.2. Two files were too short, so the test stopped before any score. Version 5.3 repaired the address. The other five files had the same checksums in both downloads.
- Before the real run, the whole program ran once with invented prices. No model passed there, as expected.
- The TimesFM step used the locked packages. The final step used the installation that repeats the numbers of `development` exactly; the choice was made before the result.

## Checks after the test

These checks changed nothing. A second program with its own inputs, its own regression solver and its own score gives M1 the same gain: 2.48% on 4,277 forecasts. It uses the labels and B3 of the first program.

| Forecasts of M1 | Number | Gain | Real NEUTRAL | M1 said | B3 said |
| --- | --- | --- | --- | --- | --- |
| all 24 hours on a weekend | 760 | +8.0% | 49% | 45% | 32% |
| partly weekend | 910 | +1.8% | 30% | 34% | 32% |
| no weekend | 2,607 | +1.1% | 30% | 33% | 36% |

So a large part of the advantage is that weekends are calmer. A part stays on the other days. This table was made after the test and is no separate proof.

Sources: Bitstamp; ECB; US Treasury; Caldara and Iacoviello (2022), "Measuring Geopolitical Risk"; Coin Metrics (CC BY-NC 4.0).
