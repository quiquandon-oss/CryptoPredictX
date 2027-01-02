# Technical analysis page (owner decision 222, 26 December 2026)

The page **Analysis → Technical** describes the market now for BTC, ETH, LINK, HYPE and SOL, with bars of 1 hour, 4 hours and 1 day.
It never enters a forecast.

## Quick reading

The card on top of each coin (owner decision 232, 26 December 2026) says our fixed rules in words: long trend, short move, the three times, prices to watch, and one warning when there is a reason.
The page makes it from the bars of the coin. It uses the day bars for the title, on each picture. It describes, and never enters a forecast.
Each hour `models/quick_reading.js` runs the same code for five coins and puts the words into `summary.json` as `readings`. Muse reads them and sends simpler words through its door (`docs/muse-door.md`).

## The 8 signs

Each sign is up, down or neutral. "Up" needs 4 more signs up than down, "Down" 4 more down than up. All else is "Mixed".

| Sign | Up | Down |
|---|---|---|
| Price and long average | above the average of 200 bars | below |
| Middle and long average | average of 50 above average of 200 | below |
| Price and short average | above the average of 20 bars | below |
| Ichimoku cloud (9, 26, 52) | above the cloud | below |
| Trend strength (ADX 14) | 20 or more, and rises are stronger | 20 or more, and falls are stronger |
| RSI (14) | more than 55 | less than 45 |
| MACD (12, 26, 9) | above its own average | below |
| Volume (OBV) | above its average of 20 bars | below |

ATR, Bollinger range and the prices where the market turned before are for information. They do not count.

## The readings and four graphs of CryptoPulse V2

The owner asked for them on 26 December 2026. They are for information: they do not count in the 8 signs, and they never enter a forecast.
The rules are those of V2 (`technical/snapshot.js`), but the browser calculates them from the same Hyperliquid bars. No value comes from V2.

| Reading | Rule |
|---|---|
| Trend | EMA 12 against EMA 26, in ATR units: less than 0.1 is no trend, less than 0.5 weak, 1.5 or more strong. The price must be on the same side of EMA 26, or it is mixed |
| Speed | MACD histogram (12, 26, 9): above or below 0, stronger or weaker than one bar before. Less than 0.02 ATR is flat |
| Bollinger %B | place of the price in the range of 20 bars and 2 deviations: 0 is the bottom, 1 the top |
| Momentum | price against 10 bars before |
| Size of moves | deviation of 20 changes, ranked in the last 120 bars: under 33 low, 67 or more high. Equal values share the middle rank, and no move at all is low (V2 calls that high) |

Checked on 26 December 2026 with real prices of 5 coins, 3 times and 4 dates: all 180 words are the same as from V2's own code.

## The range of the graph

The graph with the four views has its own range: 1 day, 1 week, 1 month, 3 months, 1 year or all. It starts at 3 months. The readings and the 8 signs do not change with it.

| Range | One point |
|---|---|
| 1 day | 15 minutes |
| 1 week | 1 hour |
| 1 month | 4 hours |
| 3 months, 1 year, all | 1 day |

The lines count points, so they differ from one range to another. "All" starts with the first price that Hyperliquid has for the coin.

## Do they tell the direction? No.

`research/technical_signs.py`, Bitcoin days of 2018 to 2023 (Bitstamp). The signs and the limit were fixed before the first run.

| One week later | Cases | Price higher |
|---|---|---|
| All days | 1,974 | 52% |
| After "Up" | 660 | 55% |
| After "Mixed" | 749 | 49% |
| After "Down" | 565 | 53% |

The cases overlap, because each day looks 7 days ahead. So the real number of separate cases is much smaller, and a difference of 2 or 3 points is nothing.
The other coins and the bars of 1 and 4 hours were not tested this way. The page says that it does not predict.

## Chances for the next 7 days, and the rule we follow

The owner asked for these two cards on 26 December 2026 (decision 230). They show only for Bitcoin, on the picture of 1 day. They never enter a forecast.
`research/chart_chances.py` makes the numbers of `chart-chances.json` from Bitcoin days. The page has the same numbers, and a test compares them.

**Chance to touch a price, and the range.** They come only from the 879 days of 2018 to 2020 whose next 7 days end before 2021. For each day we measured how far
the price went up and down in the next 7 days, in usual daily moves (ATR 14). The page takes the distance from the price now to each level, divides it by the ATR now,
and shows the share of days that went this far.
The 1088 days of 2021 to 2023 only check these same numbers: the "8 cases in 10" range was right on 81% of them, and the shares of touched prices
differed by 6.2 points at most. The days overlap, because each one looks 7 days ahead.

**Up or down.** All signs of the graph together, learned only from earlier years, were on the right side for 50% of the days of 2020 to 2023, one week ahead.
Always "up" was right for 54%. So the page says about 50/50.

**The rule we follow.** Three things on a finished day: close above the average of 200 days, MACD above its own average, close above the highest price of the 20 days before.
After a case we wait 7 days before the next one. 43 cases: higher one week later in 67%, against 52% for all days.
**This is not proof.** We picked it as one of the best of 278 tests, and no rule stays good after the correction for so many tests.

## Data

Hyperliquid, public prices, read by the browser. Only finished bars count. A list with a hole, or older than 3 bars, gives no answer.
