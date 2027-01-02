# Buy plan and alerts (owner request, 31 Dec 2026)

## The rule

A fixed amount each week (default $15, a setting). Never more, never skipped. Only the moment changes:

1. The price reached 5% under Monday's starting price (the last daily close before Monday, UTC): buy.
2. Two of the three AIs call today's Bitcoin news strongly bad and the price is down 3% or more from 24 hours before: buy.
3. Sunday from 18:00 UTC: buy. With "No deadline" (a choice in the Buy plan tab) this step is left out.
4. A very important event (importance 3) within 24 hours, or a price up 3% or more from 24 hours before: wait.
5. Else wait.

The dip rule was tested on weekly prices since 2021: the best version got 0.1% more coins than buying on Monday, which can be luck.
**The deadline moved from Friday to Sunday (owner request, 31 Dec 2026).** Price rule only, Coinbase daily prices, 312 weeks from 4 Jan 2021,
limit order 5% under Monday's price, against buying on Friday when not filled:

- Buy on Sunday (the close) when not filled: 0.08% less Bitcoin. No real difference.
- No deadline, the unused money added to the next buy: 1.4% less.
- Moving the limit each day (5% under the last close, or only up, or only down): 0.06% to 0.2% less than the fixed Monday line. So the app does not move it during the week.

The app buys at 18:00 UTC, the test used the close at 24:00 UTC.

## My limit order

The owner types the limit and the amount of the order that is open on Revolut X. The app cannot see or change it.
A coin can have up to 5 orders (owner request, 1 Jan 2027). The highest one follows the dip line and the weekly routine;
the lower ones only wait, and show when their price is reached or close. Each has its own alerts.
The alert program must be deployed again to watch the second and later orders.
It reads the day of entry of each order once and keeps its low; with many new orders this takes a few runs (15 reads per run).
It shows one step: keep, move up, move down, cancel and buy now, or check Revolut X, with how often a fall that deep happened in a week.
"Reached" uses the lows of the 5-minute candles since the order was typed in (the last 24 hours) and the daily lows after that day,
so a short fall between two checks counts. A day later, the rest of the day of entry is read on its own (5-minute candles,
after 16 days 1-hour candles). The candle that holds the entry time counts, so a fall up to 5 minutes before (after 16 days: up to
an hour before) can show as reached. An earlier fall is not seen.
**The next 48 and 24 hours (owner request, 2 Jan 2027).** Each open order shows the chance that the Hyperliquid price falls to it within 48 hours (a price touch, not a
fill on Revolut X: that venue has its own price, spread and order book, which are not modelled),
and the tab shows a likely low and high of the next 24 hours. Method: how low and high the next days went after each past day,
measured in the usual daily move of that time (weight 0.94 per day back), then sized to the move of today. A plain 30-day average
was tried first: it scored worse on all four coins and kept the crash of 3 December 2026 at full weight. No direction, no news, not the forecast model.
Test (`node research/order_chance.mjs`, Hyperliquid, about 980 days of 2021 to 2023, later days are sealed), falls of 1%, 2%, 5%, 10%:
BTC said 79, 58, 23, 7% and got 76, 56, 22, 5%. ETH, LINK and SOL were within 2 points. The 24-hour low and high each held 90 to 92% of days.
HYPE has no days before 2024, so it is not tested. Deeper falls than 10% are not tested.
Every open Bitcoin order is watched, also after the weekly buy is marked as done (before, it was not). A "close" message says the 48-hour chance.
The alert program must be deployed again for both.

**Other coins (owner request, 31 Dec 2026).** ETH, LINK, HYPE and SOL can have a limit order too. No weekly amount and no forced buy.
Each dip line is the depth that a week reached about as often as Bitcoin's 5% (46% of weeks): ETH 6%, LINK 8.5%, HYPE 9%, SOL 9% under
Monday's price. Hyperliquid daily prices, 316 weeks since late 2020 (HYPE: 107). A limit at that line, the unused money added to the next
buy, against buying every Monday: ETH 0.8% less, LINK 0.3% more, HYPE 1.5% less, SOL 3.2% less. So the line is not a way to earn more.
Alerts: the limit was reached, the price is within 2% of it (Bitcoin too), and on Monday when the line moved.

The limit price and the time it was typed in (never the amount) are saved in the alert store, so the weekly message can say "keep" or "move from A to B".

**The news rule is not tested.** For 26 weeks the alert program records the first "buy" price of each week (a dip buy at the dip line).
It compares the routine with the news rule and without it; the rest is the same, so only the news makes a difference.
Keep the news rule only if it got more coins. The record stops after 26 weeks.
The 24-hour change is measured in a new way since 31 Dec 2026, so the trial starts again (store key `trial2`).
Weeks recorded before stay under `trial` and are not counted. The two "wait" reasons (event, jump) explain the advice: they do not change which day you buy.

The code is `site/rules.js`, used by the app (`site/plan.js`) and the alert program (`alerts/worker.js`).
It buys nothing and changes no forecast.

## Set up the alerts (owner approval needed: new program, new timer, new store)

The tab works without them; only the phone messages and the news trial need them.
The free plan allows 5 schedules for the whole account, so the program uses its own timer (a Durable Object alarm).

1. Create a KV store named `cpx-alerts`; its id is in `alerts/wrangler.toml`.
2. Deploy the Worker: `npx wrangler deploy` in `alerts/`.
3. In the production settings of the Pages project, bind the store as `ALERTS` and the Durable Object class `Timer` of `cpx-alerts` as `TIMER`. Deploy the app again.
4. Open the Buy plan tab: this starts the timer. A few seconds later the program makes its own signing key (nobody types or sees it).
5. On the phone: open the app, gear, **Alerts**, **Allow alerts on this phone**.

What the store holds: the push address and settings of at most 3 phones (with the limit price of each open order, up to 5 per coin, and when it was typed in, if any), the signing key and the trial prices. What was already sent is in the timer's own storage.
No portfolio, amount or name. Anyone with access to the Cloudflare account can read it.

To stop: **Stop alerts on this phone** in the app. To stop the program, remove the `TIMER` binding and delete the Worker.

## Limits

- A message is saved as taken before it is sent: at most once, as far as the program can tell.
- After a clear refusal (a 4xx answer) it is sent again every 5 minutes, for up to 24 hours (a big move: 2 hours).
- When nobody can know if it arrived (no answer, a time-out, a 5xx, or the program stops), it is **not** sent again. That alert can be lost.
- This cannot promise exactly one delivery: the push service can still deliver twice. Each alert has a tag, so a repeat takes the place of the one on screen.
- Messages come within about 5 minutes. A level or the 50-day average counts on the daily close (00:00 UTC).
- Prices are Hyperliquid prices in dollars. Revolut X shows its own price, so a limit order can differ a little.
- The money leak check compares each buy with the average price of its 4 hours. It is an estimate.
