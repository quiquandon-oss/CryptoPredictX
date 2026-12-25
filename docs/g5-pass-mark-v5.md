# G5 pass mark, version 5.3 (complete text)

Status: **version 5.3, to be frozen with `docs/g5-settings.json`.** Version 5.2 had its ChatGPT PASS on 25 Dec 2026 on `0bfdc11` and was frozen (owner decisions 154 and 158). Linear: QUI-81. This file replaces versions 1 to 5.2. After the freeze, a change makes the test invalid. **Version 5.3 is such a change. It counts only after a new PASS and a new yes of the owner:** see the next section.

**Question:** does one model give better 24 h UP / DOWN / NEUTRAL chances for Bitcoin than the strongest simple baseline?

**The code is part of the rules.** This text says what is done and why. For each exact calculation it names the function. If text and code disagree, the test does not start until both are repaired.

| File | What it holds |
| --- | --- |
| `models/g5_history.py` | prices, labels, baselines, M1, scores, luck test, pass rules |
| `models/g5_inputs.py` | raw sources (M3), TimesFM part (M2), live check |
| `research/g5_data.py` | downloads |
| `research/g5_horizons.py` | a look at 7 and 30 days, development years only (section 3a) |
| `research/g5_test.py` | the steps, the choice of the settings, the lock of the sealed period |
| `tests/test_g5_history.py`, `tests/test_g5_inputs.py` | tests with invented numbers |

**No score of the closed period exists.** The scores of the development years are in section 3a. All tests use invented numbers.

## Why version 5.3: one download address (25 Dec 2026)

- The owner allowed the final test (decision 169). The sealed set was downloaded once with version 5.2. Two of its seven files stop on 23 May 2026 and hold 874 of 1,083 days: `usdt_cap` and `btc_day`. The public copy of Coin Metrics on GitHub is no longer updated.
- The test was stopped there. **There is no TimesFM run, no forecast, no score and no result for the sealed period.** Only file names, row counts, first and last dates and checksums were read. The program would also have refused to go on: the control price needs 99% of the days.
- Change 1: both series now come from the data service of the same provider, `community-api.coinmetrics.io`, with the same names (`CapMrktCurUSD`, `PriceUSD`). For all days up to 31 Dec 2023, both places give the same text for each value: 3,374 of 3,374 and 4,383 of 4,383 days.
- Change 2: the download stops if a daily file ends more than 10 days before the end of the period.
- Not changed: models, inputs, sources, settings, periods, reference, score and pass mark. `development` gives the same numbers again.
- The first set is not used. The sealed period is downloaded once more, as one complete set.

## Changes from version 4

| Change | Reason |
| --- | --- |
| Coinbase prices are out. Bitstamp is the only price source | The Coinbase market data terms (7 Aug 2026) forbid use "to develop, train, fine-tune, teach, validate, benchmark" a model |
| S&P 500 is out | The Cboe terms allow one copy for personal use with Cboe products, and no other use without written consent |
| Net coins to exchanges is out | Coin Metrics restates old values when it finds new addresses, and says this brings look-ahead bias. The clean series (`FlowInExPitNtv`) is not in the free data |
| World tension is usable 9 days later, not 8 | The provider updates the file each Monday, or the next business day |
| M1, M2, M3 and the live check are built | The first review asked for exact definitions |

The pass mark, the periods, the luck test and the closed test period are the same.

## 1. Models and clean test periods

| Candidate | What it is | Test period |
| --- | --- | --- |
| **M1** | own regression on price and volatility | 1 Jan 2024 to 18 Dec 2026 |
| **M2** | half M1, half TimesFM 2.5 | 2 Oct 2025 to 18 Dec 2026 |
| **M3** | M1 with the five raw sources of section 2a | 1 Jan 2024 to 18 Dec 2026 |

Chronos-3 is not a candidate: its weights are from 30 Nov 2026, so no clean history is long enough. Owner decision 144 (25 Dec 2026): "yes, measure Chronos only on live forecasts". The app already does this: it stores each Chronos forecast before the outcome is known, scores it, and writes the live scores to `summary.json` (`models/challengers.py`, `crates/cpx-ledger/src/report.rs`). This stays as it is. These live scores are an observation: they have no pass mark here, they are not part of the Holm rule, and they allow no claim. A claim about Chronos needs a new test with its own rules.

**M1** (`History.features`, `History.calendar`, `Logistic`, `m1`). Twelve inputs at each origin:

1. ln(24-hour volatility / 30-day volatility)
2. ln(7-day volatility / 30-day volatility)
3. ln(k), the band factor of the live protocol
4. to 6. return of the last 1, 7 and 30 days / (30-day volatility × √(number of 15-minute bars))
7. the absolute value of input 4
8. share of the next 24 hours that is Saturday or Sunday (UTC)
9. the same share for the last 24 hours
10. to 12. the hour of the origin: 06, 12 or 18 UTC (1 or 0 each; 00 UTC has no input)

Inputs 8 to 12 are new in version 5.1 (owner decision 148, 25 Dec 2026). They are known before the origin. They were chosen once, before any score of them, and are the only idea that was tried.

Volatility = sample standard deviation of the 15-minute log returns. The 24-hour value needs all returns. The 7- and 30-day values need 99% of them.
Model: regression with three classes and an L2 penalty on the weights, not on the constant. Inputs are standardised with the mean and deviation of the training rows. It has no random part. Penalty: section 3. Then each chance p becomes 0.01 + 0.97 p, as live.

**M2** (`context`, `timesfm_chances`, `m2`). For each class: (chance of M1 + chance of TimesFM) / 2.

- **The half is fixed and never learned.** TimesFM may know the prices of the development years, so nothing is chosen from its results there.
- Input: the last 1,024 closes of 15 minutes without a gap, at least 256; otherwise no forecast. One origin per call, with the loader and settings of the live app (`models/worker/worker.py`).
- The nine quantiles of the 24-hour return become three chances with the live code (`class_probs`) and the band of the baselines.
- Model `google/timesfm-2.5-200m-pytorch`, revision `1d952420fba87f3c6dee4f240de0f1a0fbc790e3`. The program stops if the SHA-256 of `model.safetensors` is not `2f776efe6245e42b24bc4153ffdf61810140210e4bd3b01fb21f7aa779ab6ce8`.
- **Clean date.** The same file is in commit `d418f3e8a8fa79d655b391c158f0ee8d68fe68c9` of 1 Oct 2025, 22:16 UTC. A file cannot hold prices that did not exist when it was made. So the end date of its training data is not needed for a test that starts on 2 Oct 2025. What we must trust is the commit date shown by Hugging Face.

**M3** (`source_inputs`, `m3`). The same regression with 22 inputs: the twelve of M1 and the ten of section 2a. It has its own penalty.

## 2. Prices

- Bitstamp `btcusd`, 900-second bars, bar start in UTC, close price. A bar without a trade (volume 0) or without a row is missing. A gap is never filled.
- **Count for 2018 to 2023: 84 of 210,336 bars are missing = 0.04%.** The limit for 15-minute bars is 0.5%, so 15-minute bars are used.
- Control (`control`): the last close of each UTC day against the independent daily close of Coin Metrics (`btc`, `PriceUSD`). The test stops if less than 99% of the days can be compared, if more than 2% of the days differ by more than 2%, or if one day differs by more than 10%. The control never changes a price. Count for 2018 to 2023: 6 of 2,190 days differ by more than 2%, the largest by 3.1%.
- Labels, band and smoothing: live protocol `c4-slice-a-1`, `crates/cpx-ledger/src/baseline.rs`, blob `4fe2ae46915c19a7cab01e3106aa8a32e4c3e037`.
- Origins: 00, 06, 12 and 18 UTC. Horizon: 24 h. An origin counts only if the candidate and all baselines have a forecast, the outcome exists, and the outcome ends by 19 Dec 2026 00:00 UTC. Each candidate is compared with the reference on its own origins.

## 2a. Raw sources of M3

**Rule for the list:** daily history from before 1 Jan 2018, a file from the original provider, terms that allow this use, and no known look-ahead in the provider's method. The earlier results of a source play no role. The list is closed.

| Source | Provider and series | Measured as | Value of day D usable from (UTC) |
| --- | --- | --- | --- |
| Dollar | ECB, `EXR/D.USD.EUR.SP00.A`, US dollars for one euro | change of the logarithm | next day, 00:00 |
| US 2-year rate | US Treasury, daily par yield curve, `2 Yr`, percent | change | next day, 12:00 |
| US 10-year rate | US Treasury, daily par yield curve, `10 Yr`, percent | change | next day, 12:00 |
| World tension | Caldara and Iacoviello, daily index `GPRD` | mean of the logarithm | 9 days later, 00:00 |
| USDT | Coin Metrics community, `usdt`, `CapMrktCurUSD` = supply × price, US dollars | change of the logarithm | 2 days later, 00:00 |

Exact order of the calculation (`measured`, `against_past`, `source_inputs`), once with n = 5 and once with n = 30 calendar days:

1. Put the values on calendar days. Zero or less is no value where a logarithm is used.
2. For a change: a day without a value takes the last value, at most 5 days old. Then value(D) − value(D − n).
3. For a mean: the mean of the real values of the days D − n + 1 to D, with at least half of them present. No carried value enters a mean. There must be a value at most 5 days old.
4. Distance: (result of D − mean) / sample standard deviation. Mean and deviation use the results of the 365 days before D. **D is not included.** Only days with a real new value count, at least 120 of them. The distance is limited to −3 and +3.
5. At the origin: the result of the newest usable day D. If there is none, the input is 0 (neutral). The report shows how often this happens. Count for 2019 to 2023: never.

### Terms of use, read on 25 Dec 2026

Our use: private and not commercial. The public repository holds only scores, settings and file checksums, never the raw values.

| Provider | What the terms say | Result |
| --- | --- | --- |
| Bitstamp | [API page](https://www.bitstamp.net/api/): allows "the right to create ratios, calculations, new original works, statistics, and similar". A company that uses the data commercially needs an agreement | allowed. The general terms page showed no text to our reader |
| ECB | [Usage policy](https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/usage_policy.en.html): free reuse if the source is quoted and the statistics are not modified | allowed, name the source |
| US Treasury | No licence text on the pages we read. Our reading: work of the US government, without copyright in the US (17 U.S.C. § 105) | allowed, our reading |
| World tension | [Index page](https://www.matteoiacoviello.com/gpr.htm): Creative Commons BY | allowed, name the authors: Caldara and Iacoviello (2022), "Measuring Geopolitical Risk", American Economic Review 112(4) |
| Coin Metrics | Data service `community-api.coinmetrics.io/v4`, [documentation](https://kb.talostrading.com/coinmetrics/packages/coin-metrics-community-data): CC BY-NC 4.0 | allowed, name the source, not for commercial use |
| [Coinbase](https://www.coinbase.com/legal/market_data), [Cboe](https://www.cboe.com/terms) | see "Changes from version 4" | **not used** |

This is not legal advice. If the app becomes commercial, Bitstamp and Coin Metrics need a new check.

Not in M3 for other reasons: Fear & Greed (starts 1 Feb 2018), Deribit funding (1 May 2019), Bitcoin volatility index (24 Mar 2021), ETF flows (2024), news titles, Foufi, liquidations and options (weeks or months only), the stock fear index and oil (our old files are public copies).

## 3. Training and choices

- Development: 1 Jan 2018 to 31 Dec 2023. All choices are made here.
- Every fitted model is fitted on 1 January of each year, first in 2019, on all origins whose outcome ended before that date, at least 300. This goes on in the sealed years with the same settings (`walk_forward`).
- **B0** always NEUTRAL (0.98 / 0.01 / 0.01). **B1** class shares of the last 30 days. **B2** the class of the last 24 h (0.98 / 0.01 / 0.01). These three are as live.
- **B3** the chance of NEUTRAL comes from the same kind of regression with two classes, one input (input 1 of M1) and penalty 1; the rest is split 50/50. **B4** is B3 with the rest split by the UP share of the last 30 days. Both get the 0.01 smoothing.
- **Reference** = the baseline with the lowest mean log loss from 2019 to 2023. A tie goes to the lower number.
- **Penalty** of M1 and of M3: 1, 10, 100 or 1,000, the one with the lowest mean log loss from 2019 to 2023. A tie goes to the larger one.
- All these means use the same origins: those where every baseline and every setting has a forecast (`choose`).
- The step `development` does this once and writes `docs/g5-settings.json` with all tried values, the file checksums and the code checksums. It runs after the PASS on this text and code.

## 3a. What the development years showed (25 Dec 2026)

**Exception to the order of section 6.** Version 5 had its PASS before `development` ran. The new inputs of version 5.1 were scored on the development years before the review of version 5.1. The owner allowed this one try and the look at longer horizons (decision 148, 25 Dec 2026: "yes, improve model 1 once before the final test but also check if it is improving middle or long term"). The design was pushed in commit `6f462bf` before its first score.

**The numbers of this section are no proof.** They come from the years on which the choices were made. Only section 4, on the closed period, can give a pass. `development` runs again on the version that has the PASS, and only that run is frozen.

Gain against the best baseline, 2019 to 2023, 7,095 origins. The penalty was chosen on the same years, so the numbers are a little too good.

| 24 hours, reference B3 | Gain | Standard error | Direction only (against 50/50) |
| --- | --- | --- | --- |
| M1 of version 5, without calendar | −0.02% | 0.20 | −0.37% |
| **M1 of version 5.1** | **+0.96%** | 0.27 | −0.56% |
| M3 with the new M1 | +0.48% | 0.20 | −0.09% |

- The gain is about **the size of a move**: calmer weekends. No model shows an advantage for the direction.
- M2 has no score here, because TimesFM may know these years.

Look at longer horizons (`research/g5_horizons.py`; owner decision 148). This is an observation, not part of the test. No model is chosen from it.

| Horizon, reference | Separate outcomes | Model | Penalty | Gain | Standard error | Direction only (error) |
| --- | --- | --- | --- | --- | --- | --- |
| 7 days, B1 | about 200 | M1 without calendar | 1,000 | +0.34% | 0.95 | −0.85% (1.89) |
| | | M1 of version 5.1 | 1,000 | +0.33% | 0.95 | −0.86% (1.90) |
| | | M3 | 1,000 | −1.19% | 1.47 | −3.12% (2.20) |
| 30 days, B3 | about 46 | M1 without calendar | 1,000 | −2.10% | 3.00 | −7.25% (6.76) |
| | | M1 of version 5.1 | 1,000 | −2.10% | 3.00 | −7.27% (6.76) |
| | | M3 | 1,000 | −2.72% | 2.66 | −6.47% (5.96) |

No advantage is visible at 7 or 30 days, and M1 has almost the same gain with and without the calendar. With so few separate outcomes, only a large advantage could be seen.

## 4. Score and luck

- Gain at one origin = log loss of the reference − log loss of the candidate. **Positive = the candidate is better.**
- Paired bootstrap (`bootstrap`): blocks of 14 calendar days start at any 6-hour step and wrap from the end to the start of the period. Blocks are drawn until the length of the period is reached; the last one is cut. A missing origin adds nothing, and the mean divides by the origins present. 10,000 draws, seed 20261224.
- One-sided p-value = (1 + number of draws where drawn mean − real mean ≥ real mean) / 10,001.
- Holm over all three candidates. A candidate that cannot be scored counts as p = 1.

**Pass = all of these (`judge`):**

1. Holm-adjusted p ≤ 0.05.
2. Mean gain ≥ 1% of the mean log loss of the reference.
3. Mean log loss lower than each of B0 to B4.
4. Mean gain positive in at least two of three parts. M1 and M3: the years 2024, 2025 and 2026. M2: its 6-hour steps in three equal parts, in order of time.
5. Calibration ≤ 0.05 for each class (`calibration`). Sort the scored origins by the forecast; equal forecasts keep the order of time. Make five groups; if the number is not a multiple of five, the first groups get one more. In each group: |mean forecast − share of the class|. The value is the plain mean of the five. Fewer than 500 origins cannot pass.

**Direction (separate result):** on origins with UP or DOWN, chance of UP = p(UP) / (p(UP) + p(DOWN)), scored against ln 2, with the same bootstrap and Holm. Without this pass the app may state an advantage for the size of a move only.

## 5. Live confirmation (`live_check`)

- Only a candidate that passed section 4 goes live. A live result never saves a failed history test.
- 30 days = 120 scheduled origins. At least 108 must have a forecast made in time and an outcome.
- Mean live gain > 0.
- Agreement: live mean ≥ history mean − 1.96 × √(SE² + S²).
- SE = bootstrap standard error of the history mean (section 4).
- S = sample standard deviation (n − 1) of the mean gain in windows of 120 steps. The windows lie side by side from the start of the candidate's test period. A rest at the end is not used. A window needs 108 gains. Fewer than three windows: no confirmation.
- One look at day 30. If it fails, one extension to day 60 with the same rules (240 steps, 216 gains). Then the result is final.
- This is a **first check** only. It never supports the words "long term", "stable" or "lasting".

### 5a. Longer live reports (`long_check`; owner decision 150, 25 Dec 2026)

- Reports at day 90, 180 and 365, counted from the first live origin of the candidate. A failed first check stops them: `long_check` does the first check again on the same live gains (day 30, then day 60) and gives no report if both fail.
- The model, its settings, the reference and these rules stay as frozen. Nothing is tuned with live results. A changed model starts again at day 0, and its results are never added to the old ones.
- Each report shows: planned forecasts, forecasts with an outcome, missing ones with the reason, number of days, mean gain, its 95% range, and the calibration (information only).
- **Overlap:** four forecasts per day look at almost the same 24 hours. The number of days is the honest upper limit of separate cases, not the number of forecasts. The range comes from the bootstrap of section 4 with blocks of 14 days: mean ± 1.96 × standard error.

| Day | What we may say |
| --- | --- |
| 30 or 60 | first check passed or failed |
| 90 | report only, still provisional |
| 180 | "long-term advantage for 24-hour forecasts", only if the three conditions below are true |
| 365 | the same three conditions again. If they fail, the words are taken back |

Conditions: (1) at least 90% of the planned forecasts have an outcome; (2) the lower end of the 95% range is above zero; (3) agreement: live mean ≥ history mean − 1.96 × √(SE live² + SE history²).

- **What this can show:** on the development years the standard error of M1 was 0.27% for about 1,770 days. That gives about 0.85% for 180 days and 0.6% for 365 days. So a gain must be near 1.7% after 180 days, or near 1.2% after 365 days, to be visible. A true gain of 1% can stay unproven.
- This test has one horizon: 24 hours. No sentence about 7 or 30 days can come from it.

## 6. Freeze and order of the steps

1. PASS on this text and code, on one exact version. (Version 5.1: see the exception in section 3a.)
2. `development` on data up to 31 Dec 2023. The owner sees the result in simple words.
3. **Freeze:** one commit with this text, the code and `docs/g5-settings.json`. ChatGPT checks that commit.
4. The owner types a separate yes.
5. Download of the sealed period, TimesFM run, final test. One time only.

The program refuses step 5 if the settings are missing, if a frozen file is not committed or has changed, or if a development file has another checksum. It checks this before the first download of the sealed period. The sealed files come as one complete set and only once; a download that stops leaves no usable set. Before the TimesFM run and the final test, the checksums of the sealed set are checked again. The TimesFM run writes its quantiles together with a record: their checksum, the checksum of the weight file that was loaded, of the frozen settings and of the sealed set. The final test stops if one of them differs, or if an origin is missing. No finished file or result is ever replaced. If no model passes, the app says "no proven advantage", and a new attempt needs new data.

## Known limits

- TimesFM has a shorter test period (about 14 months), so it needs a larger gain to pass.
- 30 live days give only about 30 independent results. They can reject a bad model, but cannot prove a small gain alone.
- World tension and USDT can be corrected later by their provider. Our files hold the values of today, not the values of that day. A pass of M3 must therefore be confirmed live before any claim.
- The test uses spot prices of one exchange; the live forecasts use Hyperliquid perpetual prices.
- Before the terms were read, Coinbase and Cboe files up to 2023 were downloaded for counts and for the earlier trend study. They are not used here, and the copies of this work were deleted.
- The lock of the sealed period is in the program. It stops a mistake, not a person who changes the program.
