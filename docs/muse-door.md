# The private door of Muse

Owner decision 153, 25 Dec 2026. Program: `door/muse_door.js`. It is a small MCP server with two actions, for the two cards of `docs/muse-cards.md`.
**It is not open.** The owner approves the opening separately.

| Action | What it does |
| --- | --- |
| `read_cards` | gives the two lists of the last updates through the door |
| `update_cards` | checks a new list and replaces the old one; names each entry that was left out |

## Safety

- **Login:** Cloudflare Access with managed OAuth, on the door's own address and with its own application for the owner only. The program checks the signed pass again. A pass for the door does not open the app.
- **Reach:** the program has one storage and no other connection. It has no key and cannot read the app, the portfolio, GitHub or the forecasts.
- **Checks:** the same as `models/muse_cards.py`. A test sends the same cases to both programs and compares the answers.
- **Order:** each update gets a time in milliseconds that is later than the lists shown before it. So the last update counts, also for two updates in the same second.
- **All or nothing:** each update is one single save. If it fails, both cards stay as they were.
- **History:** a copy of each update is saved first as `v/<time>-<id>`. The program never deletes or changes one.
- **Limit:** 30 updates per day. The free plan allows 1,000 saves per day.
- **Reserve:** GitHub issue 98 stays. For each card, the app shows the newer list.
- **Known limit:** a trick on a website can at worst put a wrong text on one of the two cards. No forecast reads them.

## Opening, after a separate yes of the owner

1. Create the storage and the program `cpx-muse-door` with the address off and `DOOR_OPEN` = `no`.
2. Create the Access application for this address: policy for the owner only, managed OAuth on. Only then switch the address on.
3. Check without a login: no answer except the login. Check with a login: `read_cards` works, `update_cards` says that it is switched off.
4. Connect the storage to the app as `MUSE`, for production only, and deploy the app again.
5. The owner connects Muse. One update with `test: true`. Then `DOOR_OPEN` = `yes`.

## Closing

Set `DOOR_OPEN` to `no` (updates stop, reading works), or delete the Access policy or switch off the address (nothing opens).
To bring back an old list, copy it from its `v/` record.
