# Result of the G5 final test (25 Dec 2026)

**This is a test on history. It is not a live confirmation, and no model of this test runs in the app.** The live check of 30 days (section 5 of the rules) is still to do.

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
- M2, the half-and-half mix of M1 and TimesFM, did not pass. This does not measure what TimesFM adds to M1: M2 was scored on its own 1,748 forecasts, against B3.
- The app shows forecasts of Chronos and TimesFM. This test says nothing about them alone: Chronos was not tested, and TimesFM was tested only as half of M2. They stay without proof.
- It is a result on history. Section 5 of the rules asks for a live check of 30 days before the next claim. Nothing here says "long term", "stable" or "profit".

## What happened on the way

- The sealed set was first downloaded with version 5.2. Two files were too short, so the test stopped before any score. Version 5.3 repaired the address. The other five files had the same checksums in both downloads:

  | File | First download (5.2, not used) | Second download (5.3, used) | Same |
  | --- | --- | --- | --- |
  | `bitstamp.csv` | `49855ed000b269ddba0c37c0dd76f71a2941f4f65ba7fd61088d2eff3c566339` | `49855ed000b269ddba0c37c0dd76f71a2941f4f65ba7fd61088d2eff3c566339` | yes |
  | `btc_day.csv` | `448b8d2032bf4d2ef2ca98a68d6e7fc70d2e12541eb98d855b14e5d7f3e64c41` | `abd31c1b52ce0178d10840c07a671591ec81c58cfee6c7676218fb5d20d701d6` | no |
  | `eurusd.csv` | `e10a68e602f9bdfd504601c87a38999e6501508657fc50386428b4c8c8f09062` | `e10a68e602f9bdfd504601c87a38999e6501508657fc50386428b4c8c8f09062` | yes |
  | `gpr.csv` | `4b05821538471f629384e326a1b429aff4f5914827e62fc2e3d5ee4b6fea8e68` | `4b05821538471f629384e326a1b429aff4f5914827e62fc2e3d5ee4b6fea8e68` | yes |
  | `usdt_cap.csv` | `a03bb9eb465d7cf7dba68a0a3741f077bd0a01ce278fe4ba6f890628133b2787` | `ca88ec73b3bccbfa7558b8abac65754d40646359c31d6b37827629f9d6827897` | no |
  | `y10.csv` | `2013039d176957ab693baf95fdf52dd3dea35e586008d35aca23c8f586fbad0d` | `2013039d176957ab693baf95fdf52dd3dea35e586008d35aca23c8f586fbad0d` | yes |
  | `y2.csv` | `22ea18a5698c462ebd3d890b9718658007e1525636f293766658ee5846f1fba2` | `22ea18a5698c462ebd3d890b9718658007e1525636f293766658ee5846f1fba2` | yes |

  The first set is not in the repository. Its checksums were written down here after the test, from the kept files.
- Before the real run, the whole program ran once with invented prices. No model passed there, as expected.
- The TimesFM step used the locked packages. The final step used the installation that repeats the numbers of `development` exactly; the choice was made before the result.

## Checks after the test

These checks changed nothing. A second program, `research/g5_second_check.py`, has its own inputs, regression solver and score. It takes k, the labels and B3 from the first program. Its output:

```
forecasts 4277, gain +2.48%, loss M1 1.058662, loss B3 1.085619
same places as g5-final-gains.json: True, largest difference of one gain 2.7e-07
all 24 hours on a weekend    760  gain +8.0%  real NEUTRAL 49%  M1 45%  B3 32%
partly weekend               910  gain +1.8%  real NEUTRAL 30%  M1 34%  B3 32%
no weekend                  2607  gain +1.1%  real NEUTRAL 30%  M1 33%  B3 36%
```

Each single gain agrees with `docs/g5-final-gains.json`. The program was written after the result was known, so it can only find a calculation fault. It needs the price files, which are not in the repository; `research/g5_data.py` makes them, and their checksums are in `docs/g5-final-result.json`.

The weekend table in simple form:

| Forecasts of M1 | Number | Gain | Real NEUTRAL | M1 said | B3 said |
| --- | --- | --- | --- | --- | --- |
| all 24 hours on a weekend | 760 | +8.0% | 49% | 45% | 32% |
| partly weekend | 910 | +1.8% | 30% | 34% | 32% |
| no weekend | 2,607 | +1.1% | 30% | 33% | 36% |

So a large part of the advantage is that weekends are calmer. A part stays on the other days. This table was made after the test and is no separate proof.

Sources: Bitstamp; ECB; US Treasury; Caldara and Iacoviello (2022), "Measuring Geopolitical Risk"; Coin Metrics (CC BY-NC 4.0).
