//! Runner against a real PostgreSQL with all migrations applied.
//!
//! Ignored by default. CI job `runner_db` runs it with `--ignored` on a
//! disposable database, connected as a role that is only a member of
//! `cpx_writer`:
//!   CPX_TEST_DATABASE_URL=postgresql://cpx_runner_ci@pg/cpx_runner?sslmode=disable
//! Plaintext to the `pg` service host needs `--features plaintext-test-db`.

use cpx_core::jobs::JobKind;
use cpx_core::{EpochMs, INTERVAL_15M_MS as I};
use cpx_ingest::sosovalue;
use cpx_ingest::transport::Transport;
use cpx_ingest::{IngestError, SourceCandle};
use cpx_runner::forecast::{Unavailable, NOT_INTEGRATED};
use cpx_runner::pg::PgStore;
use cpx_runner::store::{Claim, Observation, Put, RunStatus, Store, Writer};
use cpx_runner::tick::{tick, Config, MISSED_REASON};
use serde_json::{json, Value};
use std::cell::Cell;
use std::time::Duration;

const META: &[u8] = include_bytes!("../../cpx-ingest/tests/fixtures/hyperliquid_meta.json");
const SPOT: &[u8] = include_bytes!("../../cpx-ingest/tests/fixtures/hyperliquid_spot_meta.json");
const H: EpochMs = 3_600_000;
/// 2027-01-01 00:00 UTC. Far from the seed fixture times.
const T0: EpochMs = 1_798_761_600_000;

struct Fake {
    close: Cell<&'static str>,
}

impl Transport for Fake {
    fn post_json(&self, _u: &str, b: &Value) -> Result<Vec<u8>, IngestError> {
        match b["type"].as_str().unwrap() {
            "meta" => Ok(META.to_vec()),
            "spotMeta" => Ok(SPOT.to_vec()),
            _ => {
                let coin = b["req"]["coin"].as_str().unwrap();
                let s = b["req"]["startTime"].as_i64().unwrap();
                let e = b["req"]["endTime"].as_i64().unwrap();
                let v: Vec<Value> = (0..)
                    .map(|k| s + k * I)
                    .take_while(|t| *t <= e)
                    .map(|t| {
                        json!({"t": t, "T": t + I - 1, "s": coin, "i": "15m", "o": "60.1",
                               "h": "61.25", "l": "59.5", "c": self.close.get(), "v": "1234.5", "n": 7})
                    })
                    .collect();
                Ok(serde_json::to_vec(&v).unwrap())
            }
        }
    }
    fn get(&self, _u: &str) -> Result<Vec<u8>, IngestError> {
        unreachable!()
    }
    fn get_with_headers(&self, u: &str, h: &[(&str, &str)]) -> Result<Vec<u8>, IngestError> {
        assert_eq!(h, &[(sosovalue::API_KEY_HEADER, "pg-test-key")]);
        if u.ends_with("/macro/events") {
            return Ok(serde_json::to_vec(&json!({"code": 0, "data": [{
                "date": "2027-01-01",
                "events": ["CPI (YoY)", "S&P Global Services PMI"]
            }]}))
            .unwrap());
        }
        if u.contains("/macro/events/") && u.contains("/history?limit=100") {
            let rows = vec![json!({
                "date": "2026-12-12", "actual": "3.5%", "forecast": "3.8%", "previous": "4.2%"
            })];
            return Ok(serde_json::to_vec(&json!({"code": 0, "data": rows})).unwrap());
        }
        if u.contains("/macro/fomc-probabilities") {
            return Ok(serde_json::to_vec(&json!({"code": 0, "data": {
                "as_of": 1790000000000_i64, "rate_ranges": ["300-325"], "meetings": []
            }}))
            .unwrap());
        }
        if u.contains("/macro/rates/") {
            let rows = vec![json!({
                "date": "2026-12-12", "released_at": 1790000000000_i64,
                "actual": "3.65", "previous": "3.66"
            })];
            return Ok(serde_json::to_vec(&json!({"code": 0, "data": rows})).unwrap());
        }
        if u.ends_with("/macro/rates") {
            let rows = vec![json!({
                "code": "sofr", "unit": "percent", "latest_date": "2026-12-12", "latest_value": "3.65"
            })];
            return Ok(serde_json::to_vec(&json!({"code": 0, "data": rows})).unwrap());
        }
        if u.ends_with("/currencies") {
            let rows = vec![
                json!({"currency_id": "1", "symbol": "BTC", "name": "Bitcoin"}),
                json!({"currency_id": "2", "symbol": "LINK", "name": "Chainlink"}),
                json!({"currency_id": "3", "symbol": "ETH", "name": "Ethereum"}),
                json!({"currency_id": "4", "symbol": "SOL", "name": "Solana"}),
                json!({"currency_id": "5", "symbol": "HYPE", "name": "Hyperliquid"}),
            ];
            return Ok(serde_json::to_vec(&json!({"code": 0, "data": rows})).unwrap());
        }
        if u.contains("/supply?page=") {
            let rows = vec![json!({
                "date": "2026-12-12", "max_supply": "21000000",
                "total_supply": "19000000", "circulating_supply": 19000000
            })];
            return Ok(serde_json::to_vec(&json!({"code": 0, "data": {
                "list": rows, "page": 1, "page_size": 100, "total": 1
            }}))
            .unwrap());
        }
        if u.contains("/token-economics") {
            return Ok(serde_json::to_vec(&json!({"code": 0, "data": {
                "token_allocation": [{"holder": "Community Reserve", "percentage": 38}],
                "token_unlock": {"unlocked": "40500000", "total_locked": "1000000"},
                "unlock_timeline": []
            }}))
            .unwrap());
        }
        if u.contains("/etfs/summary-history") {
            let symbol = u
                .split("symbol=")
                .nth(1)
                .and_then(|v| v.split('&').next())
                .unwrap();
            let rows =
                vec![json!({"date": "2027-01-01", "total_net_inflow": 123.5, "symbol": symbol})];
            return Ok(serde_json::to_vec(&json!({"code": 0, "data": rows})).unwrap());
        }
        let list: Vec<Value> = if u.contains("page_num=1&") {
            vec![
                json!({"id": "n1", "title": "a"}),
                json!({"id": "n2", "title": "b"}),
            ]
        } else {
            vec![]
        };
        Ok(serde_json::to_vec(&json!({"data": {"list": list}})).unwrap())
    }
}

fn store() -> PgStore {
    let url = std::env::var("CPX_TEST_DATABASE_URL").expect("CPX_TEST_DATABASE_URL is required");
    PgStore::connect(&url).expect("connect")
}

fn count(st: &mut PgStore, sql: &str) -> i64 {
    st.client().query_one(sql, &[]).unwrap().get(0)
}

#[test]
#[ignore = "needs CPX_TEST_DATABASE_URL (CI job runner_db)"]
fn tick_end_to_end_as_writer() {
    let mut st = store();
    // The test role must not be a superuser or own the tables.
    let su: bool = st
        .client()
        .query_one(
            "select rolsuper from pg_roles where rolname = current_user",
            &[],
        )
        .unwrap()
        .get(0);
    assert!(!su, "run this test as a cpx_writer member, not a superuser");

    let fake = Fake {
        close: Cell::new("60.75"),
    };
    let cfg = Config {
        sosovalue_api_key: Some("pg-test-key".into()),
        ..Config::default()
    };

    // 1. On-time tick.
    let r = tick(
        &mut st,
        &fake,
        &mut Unavailable,
        &mut |_| {},
        T0 + 30_000,
        &cfg,
    )
    .unwrap();
    assert_eq!(r.ingest.status, Some(RunStatus::Succeeded));
    assert_eq!(r.forecast.claim, Some(Claim::Claimed));
    assert!(r.archive.is_none(), "00:00 UTC is before the archive time");
    assert_eq!(count(&mut st, "select count(*) from cpx.instruments"), 6);
    assert_eq!(
        count(&mut st, "select count(*) from cpx.instruments where source = 'hyperliquid_spot' and coin = '@107'"),
        1
    );
    let bars = count(
        &mut st,
        "select count(*) from cpx.market_candles where source like 'hyperliquid%'",
    );
    assert_eq!(
        bars,
        6 * 5000,
        "5,000 closed bars for each of 6 instruments"
    );
    assert_eq!(
        count(
            &mut st,
            &format!(
                "select count(*) from cpx.market_candles where open_time >= to_timestamp({})",
                T0 / 1000
            )
        ),
        0,
        "the forming bar is not stored"
    );
    // Decimal text is stored without float rounding.
    let exact: bool = st
        .client()
        .query_one(
            "select bool_and(close = 60.75 and high = 61.25 and volume = 1234.5)
               from cpx.market_candles where source like 'hyperliquid%'",
            &[],
        )
        .unwrap()
        .get(0);
    assert!(exact);
    assert_eq!(
        count(
            &mut st,
            &format!(
                "select count(*) from cpx.predictions where run_key = 'forecast_hourly:{T0}'
               and status = 'NO_PREDICTION' and reason = '{NOT_INTEGRATED}'
               and information_cutoff = to_timestamp({})",
                T0 / 1000
            )
        ),
        15
    );
    assert_eq!(
        count(&mut st, &format!(
            "select count(*) from cpx.job_runs where run_key in ('ingest_15m:{T0}', 'forecast_hourly:{T0}')
               and status = 'succeeded' and lease_until is not null")),
        2
    );

    // 2. A second tick in the same slots changes nothing.
    let r = tick(
        &mut st,
        &fake,
        &mut Unavailable,
        &mut |_| {},
        T0 + 90_000,
        &cfg,
    )
    .unwrap();
    assert_eq!(r.ingest.claim, Some(Claim::Done));
    assert_eq!(r.forecast.claim, None);
    assert_eq!(
        count(
            &mut st,
            "select count(*) from cpx.market_candles where source like 'hyperliquid%'"
        ),
        bars
    );
    assert_eq!(
        count(
            &mut st,
            "select count(*) from cpx.predictions where run_key like 'forecast_hourly:1798%'"
        ),
        15
    );

    // 3. A late tick 3 h 20 min later: three hourly slots are skipped, none is backdated,
    //    and a provider correction of the overlap bars becomes a revision.
    fake.close.set("60.80");
    let late = T0 + 3 * H + 20 * 60_000;
    let r = tick(&mut st, &fake, &mut Unavailable, &mut |_| {}, late, &cfg).unwrap();
    assert_eq!(r.skipped_recorded, 3);
    assert_eq!(r.forecast.claim, None);
    // 03:20 UTC: the daily SoSoValue archive runs once.
    let a = r.archive.expect("archive is due");
    assert_eq!(
        a.status,
        Some(RunStatus::Succeeded),
        "archive summary: {a:#?}"
    );
    assert_eq!(
        count(
            &mut st,
            "select count(*) from cpx.source_observations
                         where source = 'sosovalue' and dataset = 'news'
                           and request->>'attribution' = 'Credit SoSoValue'
                           and position('pg-test-key' in request::text) = 0
                           and length(payload_sha256) = 64"
        ),
        2
    );
    assert_eq!(
        count(
            &mut st,
            "select count(*) from cpx.source_observations
               where source = 'sosovalue' and dataset like 'etf_%'
                 and event_date = '2027-01-01'
                 and payload ? 'total_net_inflow'
                 and request->>'attribution' = 'Credit SoSoValue'
                 and position('pg-test-key' in request::text) = 0"
        ),
        4,
        "daily ETF archive covers BTC, ETH, SOL and LINK; HYPE is not in the provider enum"
    );
    assert_eq!(
        count(
            &mut st,
            "select count(*) from cpx.source_observations
               where source = 'sosovalue' and dataset like 'macro_event_%'
                 and event_date = '2026-12-12'
                 and request->>'attribution' = 'Credit SoSoValue'
                 and position('pg-test-key' in request::text) = 0"
        ),
        2,
        "macro release history is archived for event names returned by the calendar"
    );
    assert_eq!(
        count(
            &mut st,
            "select count(*) from cpx.source_observations
               where source = 'sosovalue' and dataset = 'currency_catalog'
                 and record_key like 'currency_id:%'"
        ),
        5
    );
    assert_eq!(
        count(
            &mut st,
            "select count(*) from cpx.source_observations
               where source = 'sosovalue' and dataset like 'supply_%'
                 and event_date = '2026-12-12' and payload ? 'circulating_supply'
                 and request->>'attribution' = 'Credit SoSoValue'
                 and position('pg-test-key' in request::text) = 0"
        ),
        5
    );
    assert_eq!(
        count(
            &mut st,
            "select count(*) from cpx.source_observations
               where source = 'sosovalue' and dataset like 'token_economics_%'
                 and record_key = 'current' and payload ? 'token_unlock'"
        ),
        5
    );
    assert_eq!(
        count(
            &mut st,
            &format!(
            "select count(*) from cpx.job_runs where job = 'forecast_hourly' and status = 'skipped'
               and error = '{MISSED_REASON}'")
        ),
        3
    );
    assert_eq!(
        count(
            &mut st,
            "select count(*) from cpx.predictions where run_key like 'forecast_hourly:1798%'"
        ),
        15
    );
    // The latest stored bar and the 2 bars before it are read again:
    // 3 revisions for each of 6 instruments, each with an event.
    assert_eq!(
        count(
            &mut st,
            "select count(*) from cpx.market_candles where revision = 1"
        ),
        18
    );
    assert_eq!(
        count(
            &mut st,
            "select count(*) from cpx.data_quality_events where kind = 'candle_revision'"
        ),
        18
    );

    // 4. put_candle directly: unchanged with trailing zeros.
    let id: i16 = st
        .client()
        .query_one("select asset_id from cpx.assets where symbol = 'BTC'", &[])
        .unwrap()
        .get(0);
    let c = SourceCandle::new(T0 - I, "60.10", "61.250", "59.5", "60.75", "1234.50", None).unwrap();
    assert_eq!(
        st.put_candle(id, "kraken", 900, &c, &Writer::Manual("test"))
            .unwrap(),
        Put::Inserted
    );
    assert_eq!(
        st.put_candle(id, "kraken", 900, &c, &Writer::Manual("test"))
            .unwrap(),
        Put::Unchanged
    );

    // 5. The writer cannot change history.
    let upd = st
        .client()
        .execute("update cpx.market_candles set close = 1", &[]);
    assert!(upd.is_err(), "writer must not update candles");

    // 6. Fencing: worker A is taken over by worker B; A can no longer write
    //    or finish; B writes and finishes.
    let mut a = store();
    let mut b = store();
    let slot = T0 + 100 * H;
    let key = format!("ingest_15m:{slot}");
    let ca = a.claim_run(&key, JobKind::Ingest15m, slot, 30).unwrap();
    assert_eq!(ca.claim, Claim::Claimed);
    let la = ca.lease.unwrap();
    assert_eq!(la.generation, 1);
    // A pauses longer than its lease.
    a.client()
        .execute(
            "update cpx.job_runs set lease_until = now() - interval '1 s' where run_key = $1",
            &[&key],
        )
        .unwrap();
    let cb = b.claim_run(&key, JobKind::Ingest15m, slot, 30).unwrap();
    assert_eq!(cb.claim, Claim::TakenOver);
    let lb = cb.lease.unwrap();
    assert_eq!(lb.generation, 2);
    // A resumes.
    let ca_bar = SourceCandle::new(slot - 10 * I, "1", "1", "1", "1", "1", None).unwrap();
    let e = a
        .put_candles(
            id,
            "kraken",
            900,
            std::slice::from_ref(&ca_bar),
            &Writer::Run(&la),
        )
        .unwrap_err();
    assert!(e.is_lease_lost(), "{e}");
    let e = a
        .quality_event(Some(id), "candle_gap", &json!({}), &Writer::Run(&la))
        .unwrap_err();
    assert!(e.is_lease_lost(), "{e}");
    let obs = Observation {
        source: "sosovalue",
        dataset: "news",
        record_key: "fence",
        event_date: None,
        published_at: None,
        request: &json!({}),
        payload: &json!({"x": 1}),
    };
    assert!(a
        .put_observation(&Writer::Run(&la), &obs)
        .unwrap_err()
        .is_lease_lost());
    assert!(a
        .finish_run(&la, RunStatus::Succeeded, None, None)
        .unwrap_err()
        .is_lease_lost());
    // B owns the run.
    let cb_bar = SourceCandle::new(slot - 9 * I, "1", "1", "1", "1", "1", None).unwrap();
    b.put_candles(
        id,
        "kraken",
        900,
        std::slice::from_ref(&cb_bar),
        &Writer::Run(&lb),
    )
    .unwrap();
    b.finish_run(&lb, RunStatus::Succeeded, None, None).unwrap();
    assert_eq!(
        count(
            &mut st,
            &format!(
                "select count(*) from cpx.market_candles where source = 'kraken'
               and open_time in (to_timestamp({}), to_timestamp({}))",
                ca_bar.open_time / 1000,
                cb_bar.open_time / 1000
            )
        ),
        1,
        "only B's bar is stored"
    );
    assert_eq!(
        count(
            &mut st,
            &format!(
                "select count(*) from cpx.job_runs where run_key = '{key}'
               and status = 'succeeded' and lease_gen = 2"
            )
        ),
        1
    );
    assert_eq!(
        count(
            &mut st,
            "select count(*) from cpx.source_observations where record_key = 'fence'"
        ),
        0
    );

    // 7. Two writers correct the same candle at the same time: the second
    //    waits for the first and stores the next revision (no key error).
    let t7 = slot - 20 * I;
    let base = SourceCandle::new(t7, "1", "1", "1", "1", "1", None).unwrap();
    st.put_candle(id, "kraken", 900, &base, &Writer::Manual("race"))
        .unwrap();
    let mut c1 = store();
    let mut tx = c1.client().transaction().unwrap();
    let r1: String = tx
        .query_one(
            "select cpx.put_candle($1, 'kraken', 900, to_timestamp($2::bigint), 1, 3, 1, 2, 1, 'race-1')",
            &[&id, &(t7 / 1000)],
        )
        .unwrap()
        .get(0);
    assert_eq!(r1, "revised");
    let h = std::thread::spawn(move || {
        let mut c2 = store();
        let r: String = c2
            .client()
            .query_one(
                "select cpx.put_candle($1, 'kraken', 900, to_timestamp($2::bigint), 1, 3, 1, 3, 1, 'race-2')",
                &[&id, &(t7 / 1000)],
            )
            .map(|r| r.get(0))
            .map_err(|e| e.to_string())
            .unwrap();
        r
    });
    std::thread::sleep(Duration::from_millis(500));
    assert!(
        !h.is_finished(),
        "the second writer must wait for the first"
    );
    tx.commit().unwrap();
    assert_eq!(h.join().unwrap(), "revised");
    assert_eq!(
        count(
            &mut st,
            &format!(
                "select count(*) from cpx.market_candles where source = 'kraken'
               and open_time = to_timestamp({}) and revision in (0, 1, 2)",
                t7 / 1000
            )
        ),
        3
    );
}
