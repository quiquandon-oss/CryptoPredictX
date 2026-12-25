# G5 pass mark, version 4 (complete text)

Status: **draft, waits for the ChatGPT review.** After a PASS this text is frozen. A change after the first score makes the test invalid. Linear: QUI-81. This file replaces versions 1 to 3.

Changes from version 3: the owner decision about Chronos (section 1), the exact source list of M3 (section 2a), and one more known limit. The score, the pass mark, the periods and the bootstrap are the same.

**Question:** does one model give better 24 h UP / DOWN / NEUTRAL chances for Bitcoin than the strongest simple baseline?

## 1. Models and clean test periods

| Model part | Weights last changed | Clean test period |
| --- | --- | --- |
| Own models (price, volatility, raw sources) | trained by us, past data only | 1 Jan 2024 to 18 Dec 2026 |
| TimesFM 2.5 | 1 Oct 2025 | 2 Oct 2025 to 18 Dec 2026 |
| Chronos-3 tiny | 30 Nov 2026 | none that is long enough: live forecasts only, not a candidate |

**Owner decision 144, 25 Dec 2026** (typed): "yes, measure Chronos only on live forecasts". This changes the first plan (proposal 35), where the combined model also held Chronos. Chronos stays in the app and its live forecasts are scored as before. It can become part of a model later, in a new test with new data.

Evidence for the weights:

| | TimesFM 2.5 | Chronos-3 tiny |
| --- | --- | --- |
| Model | `google/timesfm-2.5-200m-pytorch` | `amazon/chronos-3-tiny` |
| Pinned revision | `1d952420fba87f3c6dee4f240de0f1a0fbc790e3` | `54f1ce6f9b179e4d276c025ba91ccb17c93df235` |
| Weight file | `model.safetensors` | `model.safetensors` |
| SHA-256 | `2f776efe6245e42b24bc4153ffdf61810140210e4bd3b01fb21f7aa779ab6ce8` | `cb2bcc4c3fdd82bf1a76c19f1265c2eea42eb0639f010239e5f35bd9417ed582` |
| First commit with this file | `d418f3e8a8fa79d655b391c158f0ee8d68fe68c9`, 1 Oct 2025 22:16 UTC | `df1c4976814abbeef7caf4dc9245192362fa9103`, 30 Nov 2026 14:00 UTC |

- The file hash was compared at every commit of both models (24 Dec 2026). It is the same from the first commit in the table to the pinned revision.
- `models/worker/worker.py` loads exactly these revisions. The M2 test must use this loader and must stop if the SHA-256 of the file differs. M2 is not built yet.
- The commit dates come from Hugging Face. They cannot be proven in another way.

Candidates (three, fixed):

- **M1:** price and volatility.
- **M2:** M1 with TimesFM. Scored only from 2 Oct 2025.
- **M3:** M1 with the seven raw sources of section 2a.

## 2. Data

- Coinbase Exchange spot `BTC-USD`, 900-second candles, bar start in UTC, close price. Second exchange: Bitstamp `btcusd`, step 900.
- **A bar is valid only if both exchanges have a traded bar for the same UTC interval and the closes agree within 2%.** In all other cases it is missing: no Coinbase bar, no Bitstamp bar, Bitstamp volume 0 (a filled-in bar) or a larger difference. A gap is never filled.
- Missing share = missing bars / all 15-minute steps of the development period only. Above 0.5%: hourly bars for the full test (24 h = 24 bars, volatility from the last 24 returns).
- **Count, 24 Dec 2026: 353 of 210,336 steps missing = 0.168%. Decision: 15-minute bars.** No price after 31 Dec 2023 was requested.
- File SHA-256: Coinbase `149e94a8d7d1a5cb836717e20c8130df0f344a721b78a4d9c295382a69199a2e`, Bitstamp `8b8f7d1711c43802e2b09fc7922d12df4fe2652b8236126053b2c19638b71fd3`.
- Labels, band and smoothing: protocol `c4-slice-a-1`, `crates/cpx-ledger/src/baseline.rs`, blob `4fe2ae46915c19a7cab01e3106aa8a32e4c3e037`.
- Origins: 00, 06, 12 and 18 UTC. Horizon: 24 h. An origin counts only if every model of the comparison has a forecast and the outcome exists.
- Limit: the live forecasts use Hyperliquid perpetual prices, the test uses spot. The report shows how often both give the same label on the days where both exist.

## 2a. Raw sources of M3

**Rule for the list:** daily history that starts before 1 Jan 2018 (the start of the development period), and a file from the original provider. The earlier results of a source play no role. The list is closed: no source is added or removed after the first score.

| Source | Provider and series | Development file | A value of day D is usable from (UTC) | SHA-256 |
| --- | --- | --- | --- | --- |
| Dollar | ECB, `EXR/D.USD.EUR.SP00.A` | `eurusd.csv` | next day, 00:00 | `c04d32fe0a8f4a13a3af1aed3683c76b62ba0dff86fdc6860b74936743491885` |
| US 2-year rate | US Treasury, daily par yield curve, 2 Yr | `y2.csv` | next day, 12:00 | `7d30cbcae93ddce286a286784e93c6aceb0011775c086258991fe8fbf1cd4331` |
| US 10-year rate | US Treasury, daily par yield curve, 10 Yr | `y10.csv` | next day, 12:00 | `dfcee191893b2a65d67f8dfc01468c2da96d688afae7f8ef2efe4222d516a8fe` |
| World tension | Caldara and Iacoviello, daily GPR index | `gpr.csv` | 8 days later, 00:00 | `fb2d12cdd011374758ab4e392aca9ea5298a009e3cad586a6de3757954677e80` |
| USDT | Coin Metrics community, `usdt`, `CapMrktCurUSD` | `usdt_eth.csv` | 2 days later, 00:00 | `a3b0ae45ebe59680fae40babe3e20e823b5b1e1cf8ebf76ae1bea12b5784ce6b` |
| Net coins to exchanges | Coin Metrics community, `btc`, exchange inflow minus outflow | `flowin.csv`<br>`flowout.csv` | 2 days later, 00:00 | `f699b153f0819afc009dd49636665f3cb44a143a3888170119abeb10bc6f8c38`<br>`0401f73aba1d0e4cba7e50ea94a2c5ecdf31646c999b1f39e23e252ee277b31a` |
| S&P 500 | Cboe, `SPX_History.csv`, close | `spx.csv` | next day, 12:00 | `6aeb9ca1b86fffe200c27684f639f71ee94f0ec4d42a54098af3a355f7eef7e4` |

- The development files end on or before 31 Dec 2023. Some provider files also held later rows: these were dropped in memory before saving and were not looked at. The later values are downloaded only after the freeze, from the same provider and series.
- One source gives two inputs: its change over 5 days and over 30 days. Dollar, USDT and S&P 500: change of the logarithm. Rates: plain difference. World tension: mean of the logarithm over 5 and 30 days. Net coins to exchanges: sum over 5 and 30 days.
- Each input is measured against its own values of the 365 days before (distance from the mean, in standard deviations, limited to -3 and +3), with at least 120 values.
- Only values that are usable at the forecast origin count. A missing day keeps the last value for 5 days at most. After that the input is 0 (neutral), and the report shows how often this happened.

Not in M3: Fear & Greed (starts 1 Feb 2018), Deribit funding (1 May 2019), Bitcoin volatility index (24 Mar 2021), ETF flows (2024), news titles, Foufi, liquidations and options (weeks or months only); the stock fear index and oil (our old files are public copies, not from the original provider).

## 3. Training

- Development: 1 Jan 2018 to 31 Dec 2023. All choices are made here, walk-forward.
- Own models are fitted on 1 January of each year, first on 1 Jan 2019, with outcomes that ended before that date. No setting changes after 2023.
- Baselines B0 (always NEUTRAL), B1 (class shares of the last 30 days) and B2 (same class as the last 24 h) as live.
- B3: the chance of NEUTRAL comes from a logistic regression on ln(24 h volatility / 30-day volatility); the rest is split 50/50. B4: B3, with the rest split by the UP share of the last 30 days.
- Reference = the baseline with the lowest mean log loss in development. It is fixed before the sealed period is opened. The scores of all baselines are reported. No baseline is added or replaced later.

## 4. Score and luck

- Gain at one origin = log loss of the reference − log loss of the candidate. **Positive = the candidate is better.**
- Paired bootstrap: the gains of the same origins are drawn together. Blocks of 14 calendar days start at any 6-hour step and wrap from the end to the start of the period. Blocks are drawn until the length of the period is reached; the last one is cut. A missing origin adds nothing, and the mean divides by the origins present. 10,000 draws, seed 20261224.
- One-sided p-value = (1 + number of draws where drawn mean − real mean ≥ real mean) / 10,001.
- Holm over all three candidates. A candidate that cannot be scored counts as p = 1.

**Pass = all of these:**

1. Holm-adjusted p ≤ 0.05.
2. Mean gain ≥ 1% of the mean log loss of the reference.
3. Mean log loss lower than each of B0 to B4.
4. Mean gain positive in at least two of three parts. M1 and M3: the years 2024, 2025 and 2026. M2: three equal parts of its period.
5. Calibration: for each class, five equal groups by forecast. The mean absolute difference between forecast and real frequency is ≤ 0.05.

**Direction (separate result):** on origins with UP or DOWN, chance of UP = p(UP) / (p(UP) + p(DOWN)), scored against ln 2, with the same bootstrap and Holm. Without this pass the app may state an advantage for the size of a move only.

## 5. Live confirmation

- Only a candidate that passed section 4 goes live. A live result never saves a failed history test.
- 30 days = 120 scheduled origins. At least 108 must have a forecast made in time.
- Mean live gain > 0.
- Agreement: live mean ≥ history mean − 1.96 × √(SE² + S²). SE = bootstrap standard error of the history mean. S = standard deviation of the mean gain in separate 30-day windows of the sealed period.
- One look at day 30. If it fails, one extension to day 60 with the same rules (216 of 240 origins, 60-day windows). Then the result is final.

## 6. Freeze

Before the sealed period is opened, one commit holds: this text, the scoring code with tests, the settings of all candidates, the raw source list of section 2a, the checksums of the price files, the missing count and the chosen reference. The sealed period is opened once. If no model passes, the app says "no proven advantage", and a new attempt needs new data.

## Known limits

- TimesFM has a shorter test period (about 14 months), so it needs a larger gain to pass.
- 30 live days give only about 30 independent results. They can reject a bad model, but cannot prove a small gain alone.
- World tension, USDT and exchange flows can be corrected later by their provider. Our files hold the values of today, not the values of that day. A pass of M3 must therefore be confirmed live (section 5) before any claim.
- The terms of each provider for this use must be checked before the freeze.
