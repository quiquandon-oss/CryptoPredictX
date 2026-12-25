# Wider test range after a US central bank decision (owner decisions 190 to 192, 25 Dec 2026)

**This is a test. It shows how far Bitcoin can move, never the direction. Nothing here is proven.**

## Why

The range of Chronos holds the real price in about 80% of normal hours, as it should. After a planned decision of the US central bank it was too narrow. `research/fed_range.py` on Bitstamp prices of 2018 to 2023:

| | 1 hour | 4 hours |
| --- | --- | --- |
| Inside the range, same hours one week before and after | 78% | 80% |
| Inside the range after a decision (47 decisions) | 60% | 63% |
| Factor with the best score on all 47 | **1.6** | **1.5** |
| Inside, with this factor (same data, so too good) | 72% | 74% |
| Fair check, 39 decisions of 2019 to 2023, factor from earlier years only: change of the loss | -1.7% | -0.9% |
| Inside the range in the fair check | 51% to 62% | 58% to 59% |

Limits:

- Few cases, and most of the gain comes from 2022 and 2023. In 2018 and 2019 the effect was not there.
- With the factor, the range was still too narrow in 2022 and 2023.
- 2024 to 2026 were not looked at.
- Chronos may have seen old Bitcoin prices when it was made. The live record is the real check.
- The same look at the monthly end of options gave no gain, so there is no wider range for it.

## What runs

- **Stored:** `models/fed_range.py`, each hour after the Chronos forecast, Bitcoin only. If a decision falls inside the next 1 or 4 hours (the start counts, the end does not), it stores the Chronos forecast again as `F1-fed-range`: the middle stays, each distance to the middle is multiplied by the factor. That is 1 record for 1 hour and 4 for 4 hours for each decision. Otherwise it does nothing.
- **Shown:** on the 1-hour and 4-hour graphs, a yellow line at the time of the decision and two yellow dotted lines from there to the stored 10% and 90% prices at the end. Between these two points the lines follow the square root of time; only the end was tested.
- **Not changed:** Chronos, TimesFM, the cone, the arrows, "on track" and the results.
- **Dates:** the seven planned decisions of 2027 and the one of 26 January 2028 from federalreserve.gov, at 14:00 New York time. The meeting of 26 and 27 October 2027 is about strategy and has no decision, so it is not in the list ([press release of 12 November 2026](https://www.federalreserve.gov/newsevents/pressreleases/monetary20261112a.htm)). After the last date the hourly run gives a warning until new dates are added.

## Later

After the eight decisions in the list, compare the share inside the range and the pinball loss of `F1-fed-range` and Chronos on the same forecasts. The factor does not change before that, except by an owner decision.
