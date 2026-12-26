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
