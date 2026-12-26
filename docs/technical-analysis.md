# Technical analysis page (owner decision 222, 26 December 2026)

The page **Analysis → Technical** describes the market now for BTC, ETH, LINK, HYPE and SOL, with bars of 1 hour, 4 hours and 1 day.
It never enters a forecast.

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

## Data

Hyperliquid, public prices, read by the browser. Only finished bars count. A list with a hole, or older than 3 bars, gives no answer.
