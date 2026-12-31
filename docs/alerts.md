# Buy plan and alerts (owner request, 31 Dec 2026)

## The rule

A fixed amount each week (default $15, a setting). Never more, never skipped. Only the moment changes:

1. The price reached 5% under Monday's starting price (the last daily close before Monday, UTC): buy.
2. Two of the three AIs call today's Bitcoin news strongly bad and the price is down 3% or more from 24 hours before: buy.
3. Friday or later: buy.
4. A very important event (importance 3) within 24 hours, or a price up 3% or more from 24 hours before: wait.
5. Else wait.

The dip rule was tested on weekly prices since 2021: the best version got 0.1% more coins than buying on Monday, which can be luck.
**The news rule is not tested.** For 26 weeks the alert program records the first "buy" price of each week (a dip buy at the dip line).
It compares the routine with the news rule and without it; the rest is the same, so only the news makes a difference.
Keep the news rule only if it got more coins.
The 24-hour change is measured in a new way since 31 Dec 2026, so the trial starts again (store key `trial2`).
Weeks recorded before stay under `trial` and are not counted. The two "wait" reasons (event, jump) explain the advice: they do not change which day you buy.

The code is `site/rules.js`, used by the app (`site/plan.js`) and the alert program (`alerts/worker.js`).
It buys nothing and changes no forecast.

## Set up the alerts (owner approval needed: new program, new schedule, new store)

Nothing below runs by itself. The tab works without it; only the phone messages and the news trial need it.

1. In Cloudflare (free plan), create a KV store named `cpx-alerts`.
2. Put its id in `alerts/wrangler.toml` and deploy the Worker: `npx wrangler deploy` in `alerts/`.
3. In the settings of the Pages project, bind the same store as `ALERTS`, then deploy the app again.
4. Wait 5 minutes (the program makes its own signing key and keeps it in the store; nobody types or sees it).
5. On the phone: open the app, gear, **Alerts**, **Allow alerts on this phone**.

What the store holds: the push address and settings of at most 3 phones, the signing key, what was already sent, and the trial prices.
No portfolio, amount or name. Anyone with access to the Cloudflare account can read it.

To stop: **Stop alerts on this phone** in the app, or delete the Worker.

## Limits

- A message that fails is sent again every 5 minutes, for up to 24 hours (a big move: 2 hours).
- Messages come within about 5 minutes. A level or the 50-day average counts on the daily close (00:00 UTC).
- Prices are Hyperliquid prices in dollars. Revolut X shows its own price, so a limit order can differ a little.
- The money leak check compares each buy with the average price of its 4 hours. It is an estimate.
