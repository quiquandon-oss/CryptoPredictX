# Market bottom signal (owner decisions 223 and 225, 26 December 2026)

The page **Analysis → Bottom** counts ten signs once a day, for the UTC day before. It never enters a forecast. The code is `models/bottom_card.py`.

| Group | Sign | On when |
|---|---|---|
| Price | Far below the top | 50% or more below the highest daily price |
| Price | Below its 4-year average | below the mean of 200 weeks |
| Price | Far below its 200-day average | more than 30% below |
| Price | Weekly RSI (14) | 35 or less |
| Owners and money | The average owner loses money (MVRV) | below 1 |
| Owners and money | USDT value against the Bitcoin price | more than 95% of its highest in 730 days |
| Miners | Value of new coins against its mean of one year | below 50% |
| Miners | Computing power: mean of 30 days against 60 days | lower |
| Mood and time | Fear and greed, mean of 30 days | 25 or less |
| Mood and time | Months since the highest price | 12 or more |

0 to 3 signs: no. 4 to 6: maybe. 7 to 10: strong.

## The test on old days

18 May 2014 to 25 December 2026: `python -m models.bottom_card test 2026-12-25`.

| Answer | Days | Higher 90 days later | Higher one year later | Worst year |
|---|---|---|---|---|
| No | 4,026 | 55% | 65% | −84% |
| Maybe | 450 | 67% | 92% | −35% |
| Strong | 129 | 58% | 100% | +13% |
| All days | 4,605 | 57% | 69% | −84% |

"Strong" is only four finished cases (January 2015, November 2018, March 2020, June 2022) and one that still runs (December 2026).
In two of the four, Bitcoin first fell about 30% more.

## Why this is not proof

- Four cases are too few. Days of the same case are not separate results.
- The limits are the usual published ones, or were fixed before the test. But the choice of the ten signs came after a look at 14 signs on these same years:
  "coins that leave the exchanges" and "panic volume" were weak, and "below the 2-year average" and "Pi cycle" repeat other signs. So the result is too good by an unknown amount.
- Bitcoin rose a lot since 2014. "Higher one year later" is 69% for any day.
- The provider can correct old values. The page then shows the corrected cases.
- Fear and greed starts in February 2018, and USDT later than the others. Before, these signs give no point.

## Data

Coin Metrics community data (CC BY-NC 4.0, not for a commercial app) and the Fear & Greed Index of alternative.me. No key, no cost.
If one source is missing, the last answer stays with its own day. After 3 days the page shows none.
