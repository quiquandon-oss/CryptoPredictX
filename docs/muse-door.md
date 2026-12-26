# The private door of Muse

Owner decision 153, 25 Dec 2026. Program: `door/muse_door.js`. It is a small MCP server with six actions: two for the cards of `docs/muse-cards.md`, one to report a fast Bitcoin move, one for the results of past events, and two for the quick reading of the technical page.
The owner opened it on 25 Dec 2026 (decisions 159 to 162). A new version goes live only after a separate yes.

| Action | What it does |
| --- | --- |
| `read_cards` | gives the two lists and the last fast move that came through the door |
| `update_cards` | checks a new list and replaces the old one; names each entry that was left out |
| `send_move` | shows a fast Bitcoin move (3% or more in 1 hour) for 24 hours, with its probable reason (owner decision 166) |
| `send_results` | replaces the list of results: events of the last 7 days with the real and the expected number (owner decision 173) |
| `read_technical` | gives the words of our fixed rules for five coins, made each hour (owner decision 232) |
| `send_readings` | takes the same in Muse's simpler words, 40 to 320 characters for each coin |

## Safety

- **Login:** Cloudflare Access with managed OAuth, on the door's own address and with its own application for the owner only. The program checks the signed pass again. A pass for the door does not open the app.
- **Reach:** the program has one storage. Its only other connections read the public Bitcoin prices of Hyperliquid and the public file `summary.json` of this app, without a key. From this file it gives Muse only the words of the quick reading. It has no key and cannot read the app, the portfolio, GitHub or the forecasts.
- **Checks:** the same as `models/muse_cards.py`. A test sends the same cases to both programs and compares the answers.
- **Order:** each update gets a time in milliseconds that is later than the lists shown before it. So the last update counts, also for two updates in the same second.
- **Fast moves:** the rules of `models/move_alerts.py`. Both prices must fit the Hyperliquid prices of that time. Nobody approves these messages by hand, so a source counts only from an official site or a well-known newsroom; without a good one, the move is shown without a reason. Each message is saved once.
- **Results:** the real number needs an official page. The expected number needs an official or well-known source that was published before the event (`expected_utc`); without one it is left out. **The expected number and `expected_utc` are Muse's own statement.** Nobody opens the page to check them, so a wrong date can pass; the card says so and links to the page. The app compares the two numbers itself and takes the Bitcoin move from Hyperliquid. No forecast reads the results.
- **Quick reading:** a text is refused if it speaks about the future, gives advice, has a number that is not in our rules, has a link or a web address, or names another coin. The app shows it for 2 hours at most, and only while our own words are exactly those that Muse read. Without it, the app shows our own words. Known limit: a wrong sentence without such a sign can pass; the title above it always comes from our rules. At most one update in 10 minutes; only the last texts are kept, without a copy in the history.
- **All or nothing:** each update is one single save. If it fails, both cards stay as they were.
- **History:** a copy of each update, except the quick reading, is saved first as `v/<time>-<id>`. The program never deletes or changes one.
- **Limit:** 30 updates per day, without the quick readings. The free plan allows 1,000 saves per day.
- **Reserve:** GitHub issue 98 stays. For each card, the app shows the newer list; for a fast move, the newer alert.
- **Known limit:** a trick on a website can at worst put a wrong text on one of the cards. No forecast reads them.

## Opening, after a separate yes of the owner

1. Create the storage and the program `cpx-muse-door` with the address off and `DOOR_OPEN` = `no`.
2. Create the Access application for this address: policy for the owner only, managed OAuth on. Only then switch the address on.
3. Check without a login: no answer except the login. Check with a login: `read_cards` works, `update_cards` says that it is switched off.
4. Connect the storage to the app as `MUSE`, for production only, and deploy the app again.
5. The owner connects Muse. One update with `test: true`. Then `DOOR_OPEN` = `yes`.

## Closing

Set `DOOR_OPEN` to `no` (updates stop, reading works), or delete the Access policy or switch off the address (nothing opens).
To bring back an old list, copy it from its `v/` record.
