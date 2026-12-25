# Model 1 live: the rules (owner decisions 176 and 178, 25 Dec 2026)

Model 1 (M1) passed the history test (`docs/g5-pass-mark-v5.md`, section 4). Section 5 of the same document has the rules of the live check. This page says how they are carried out. It was written before the first live forecast.

## What runs

- **Stored:** at 00, 06, 12 and 18 UTC, one Bitcoin forecast for 24 hours of M1 (`M1-move-size`) and one of its reference B3 (`B3-volatility`), in the same ledger file as the other forecasts. Made at most 45 minutes after the hour, or not at all. A missed forecast is never added later.
- **Shown:** on the 24-hour graph, two pink dashed lines "Model 1 range (test)": the 10% and the 90% price of M1. No line for the middle, because M1 shows no advantage for the direction. No line on the 1-hour and 4-hour graphs, because M1 was tested for 24 hours only.
- **Other coins:** Ethereum, Chainlink and Hyperliquid show the same two lines and the orange line, with the settings learned from Bitcoin. **They are not tested there**, and the app says so under the graph. They are drawn only, not stored, and they do not count for the live check.
- The recipe is that of the test. `models/model_one.py` repeats the formulas; `models/model_one.json` has the settings of each year.

## The yearly fit

- The recipe fits M1 and B3 on 1 January of each year with all earlier outcomes. `research/fit_model_one.py <data> <year> --write` does this by hand. A year that is written is never changed.
- Until the settings of a new year are in place, the older ones go on. The name of the settings (`model_version`) is in each stored forecast.

## The 30 days

- **They start with the first stored forecast that has the settings of 2027** (`m1-g5v5.3-2027`). A start in December 2026 would change the settings in the middle of the check, and a changed model starts again at day 0.
- Forecasts before that date are shown and stored. They do not count.
- Gain of one forecast = log loss of B3 − log loss of M1, on the same outcome. The outcome is the one in the ledger. The grid has one place every 6 hours; a place without a forecast in time or without an outcome is empty.
- `live_check` in `models/g5_inputs.py` gets these gains and the history gains of M1 (`docs/g5-final-gains.json`). One look at day 30, one extension to day 60, then the reports of section 5a.
- Until the check has passed, the app keeps the word "test".

## Known differences to the history test

- Prices of the test and of the yearly fit: Bitstamp, in dollars. Live prices: Hyperliquid perpetual. All inputs are ratios; the live check shows if this matters.
- k and the band come from the live B1 forecast. On 363 live forecasts they were equal to those of the test program.
