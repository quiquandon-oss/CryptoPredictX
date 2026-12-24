# 3-month Bitcoin trend: frozen rules, version 1

Status: **waits for the ChatGPT review.** After a PASS this text and `research/trend_3m.py` are frozen. A change after the final test makes the test invalid.
Owner decision 98, 24 Dec 2026: design and the five weights approved, rules frozen, final test prepared. Nothing goes live from this file.

**This is an exploratory check. No result of it, good or bad, proves that the signal forecasts better than luck.**

**Question:** does the mix of five sources still point in the same direction after 2023 as in the old data?

## 1. The signal

| Source | Weight | When it rises strongly, Bitcoin | Data | Used after |
| --- | --- | --- | --- | --- |
| Dollar (against the euro) | 30% | falls | ECB reference rate EUR/USD | same day |
| US 2-year rate | 20% | falls | US Treasury par yield curve | same day |
| World tension | 20% | falls | Daily geopolitical risk index (Caldara and Iacoviello), 30-day mean | 8 days |
| USDT | 15% | rises | USDT market value, Coin Metrics community data | 1 day |
| Bitcoin's own trend | 15% | rises | Bitstamp BTC/USD, end of the UTC day | same day |

- Each source: its change over 30 days. Dollar, USDT and Bitcoin: change of the logarithm. US 2-year rate: plain difference. Tension: mean of the logarithm over 30 days, with at least 15 values.
- "Strong" = top or bottom 20% of its own values of the 365 days before, with at least 120 values.
- A strong rise pushes as in the table, a strong fall pushes the other way, everything else is 0. Score = sum of weight × push, from -1 to +1.
- **Score of +0.15 or more: "probably up". Score of -0.45 or less: "probably down". Everything else: "not clear".** The limits differ on purpose: in the old data a weak "down" was close to a coin toss.
- A missing day (weekend, holiday, late data) keeps the last value for 5 days at most. After that, a day without all five sources has no signal.
- "Same day" means after the end of that UTC day.

## 2. Old data (development), 1 Jan 2015 to 31 Dec 2023

| Signal | Days | Bitcoin higher after 90 days |
| --- | --- | --- |
| Probably up | 1,262 | 79% |
| Not clear | 1,486 | 55% |
| Probably down | 385 | 30% |

3,133 days in total: the last 90 days have no result inside the period, and the first 64 days of 2015 have too little USDT history.
Right in 77% of the days with a call; luck gives 59%. Better than luck in 2018 to 2023, **not** in 2015 to 2017.
**Days that are 90 days apart are the honest count.** There are 90 possible first days. They give 14 to 22 separate calls (middle: 18), and 56% to 100% of them are right (middle: 75%).
These numbers are too good: rules and weights were chosen on the same data, after 42 single tests (QUI-81, 24 Dec 2026).

| File | First day | Lines | SHA-256 |
| --- | --- | --- | --- |
| `btc.csv` | 2012-01-01 | 4383 | `ebafc93fc902826465a5ead00df477f8244c5348b983b6df21eac13d5184d077` |
| `eurusd.csv` | 2012-01-02 | 3071 | `c04d32fe0a8f4a13a3af1aed3683c76b62ba0dff86fdc6860b74936743491885` |
| `y2.csv` | 2012-01-03 | 3001 | `7d30cbcae93ddce286a286784e93c6aceb0011775c086258991fe8fbf1cd4331` |
| `gpr.csv` | 2011-01-01 | 4748 | `fb2d12cdd011374758ab4e392aca9ea5298a009e3cad586a6de3757954677e80` |
| `usdt.csv` | 2014-10-06 | 3374 | `a3b0ae45ebe59680fae40babe3e20e823b5b1e1cf8ebf76ae1bea12b5784ce6b` |

## 3. Final test, one time only

- Period: 1 Jan 2024 to 18 Dec 2026. Only days whose result (90 days later) is inside this period count.
- Same data sources, same script: `python research/trend_3m.py <folder> final --open-sealed`.
- The script writes `docs/trend-3m-final-result.json` with the result and the SHA-256 of the script and of each data file. It refuses to run when this file exists. The file is committed at once, pass or fail.
- A script cannot check the review or section 5. The lead does this before the run and writes it on QUI-81.

**The result "agrees with the old data" when all four are true:**

1. Right calls at least 5 points above luck. Luck = the share that the same number of "up" and "down" calls would get without any link.
2. Better than at least 80% of 2,000 date shifts of the signal (seed 20261224).
3. Separate cases: with only days that are 90 days apart, better than luck for at least 80% of the 90 possible first days.
4. Better than luck in more than half of the years with at least 20 calls.

Fewer than 60 days with a call: it does not agree.

**The number of separate cases limits every conclusion.** Results of 90 days overlap, so 1,000 days hold only about 11 separate cases, and fewer with a call.
The script prints the smallest, middle and largest number of separate calls, number of right calls and share of right calls over the 90 first days. These 90 small samples overlap with each other, so the script makes no chance of luck from them. This line is always shown next to the result.
On 240 old periods of the same length, the signal agreed in 60%, and in 4% with wrong dates. These periods overlap and the signal was chosen on them, so both numbers are rough.

## 4. What the app may show

The owner asks for a trend with a share of possibility, not for an exact proof (decision 96). So the final check does not decide alone.

- Before the final check: the app may show the trend with the marks "Test" and "not proven", the shares of the old data and the number of separate cases. This needs a review and a separate owner yes. It uses today's values of the five sources and scores nothing.
- After the final check: it agrees, the new result is shown next to the old one, with the same marks. It does not agree, the trend is removed from the app.
- No text says that the signal is better than luck or proven.

## 5. The Bitcoin proof (G5) uses the same period

G5 tests 24-hour forecasts on 1 Jan 2024 to 18 Dec 2026. This test prints only totals of 90-day directions, but it does open the prices of that period.
**Rule: the final test waits until the G5 text, candidates and settings are frozen.** Confirmed by the review of 24 Dec 2026.

## 6. Known limits

- 90-day results overlap: the final period has only about 11 separate cases.
- The tension index and the USDT data can be corrected later by their makers. The test uses today's version, not the version of each day.
- The terms of use of each source for a daily read in the app are not checked yet. This comes before any build.
