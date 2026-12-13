//! Daily forward archive of SoSoValue datasets (owner build requirement,
//! QUI-34 comment 3cc7dcf3: "archive Hyperliquid 15m and SoSoValue data
//! forward from the start").
//!
//! Quota (SoSoValue Free: 10,000 calls per month, 100 per minute):
//! - One run per UTC day, at or after `Config::archive_after_ms`.
//! - News: at most `MAX_PAGES` pages. Four ETF series, macro rates, FOMC
//!   probabilities and four rate histories are daily requests. The macro
//!   calendar is fetched once, then up to 20 relevant event histories.
//!   With five listed assets, 20 event names and two supply pages per asset,
//!   normal usage is at most 48 calls per run.
//! - A failed run is retried by the next ticks of the same day, at most 3
//!   runs (claim rules). Each run repeats all datasets. Without a limit, the
//!   worst case is 3 runs x 201 calls = 603 calls/day (about 18,700/month),
//!   above the quota. Thus each run is limited to `MAX_CALLS_PER_RUN` (100)
//!   calls, retries included: at most 300 calls/day and 9,300 per 31-day
//!   month. No 15-minute polling.
//!
//! A SoSoValue failure does not affect Hyperliquid ingestion or the
//! forecast ledger: it fails only its own run.

use crate::ingest::with_retry;
use crate::store::{Observation, Put, Store, StoreError, Writer};
use cpx_ingest::sosovalue::{self, Dataset};
use cpx_ingest::transport::Transport;
use cpx_ingest::IngestError;
use serde_json::json;
use std::collections::HashSet;
use std::time::Duration;

/// Pages read per dataset and day, at most.
pub const MAX_PAGES: u32 = 20;

/// SoSoValue calls allowed in one archive run, retries included. A day has at
/// most 3 runs (claim rules): at most 300 calls/day, 9,300 per 31-day month,
/// below the Free quota of 10,000. 100 calls per run also keeps one run at or
/// below the limit of 100 calls per minute.
pub const MAX_CALLS_PER_RUN: u32 = 100;
// Compile-time check of the quota bound: 3 runs a day, 31 days, 100 per minute.
const _: () = assert!(3 * MAX_CALLS_PER_RUN * 31 <= 10_000);
const _: () = assert!(MAX_CALLS_PER_RUN <= 100);

/// A transport that refuses calls after `limit` calls. A refused call does not
/// reach the network. The error is `Mapping`, which is not retried.
pub struct CallBudget<'a, T: Transport> {
    inner: &'a T,
    limit: u32,
    used: std::cell::Cell<u32>,
}

impl<'a, T: Transport> CallBudget<'a, T> {
    pub fn new(inner: &'a T, limit: u32) -> Self {
        CallBudget {
            inner,
            limit,
            used: std::cell::Cell::new(0),
        }
    }

    /// Calls that reached the inner transport.
    pub fn used(&self) -> u32 {
        self.used.get()
    }

    pub fn exhausted(&self) -> bool {
        self.used.get() >= self.limit
    }

    fn take(&self) -> Result<(), IngestError> {
        if self.exhausted() {
            return Err(IngestError::Mapping(format!(
                "sosovalue: call limit of {} per run is used",
                self.limit
            )));
        }
        self.used.set(self.used.get() + 1);
        Ok(())
    }
}

impl<T: Transport> Transport for CallBudget<'_, T> {
    fn post_json(&self, url: &str, body: &serde_json::Value) -> Result<Vec<u8>, IngestError> {
        self.take()?;
        self.inner.post_json(url, body)
    }
    fn get(&self, url: &str) -> Result<Vec<u8>, IngestError> {
        self.take()?;
        self.inner.get(url)
    }
    fn get_with_headers(
        &self,
        url: &str,
        headers: &[(&str, &str)],
    ) -> Result<Vec<u8>, IngestError> {
        self.take()?;
        self.inner.get_with_headers(url, headers)
    }
}

#[derive(Debug, Default, Clone, PartialEq, Eq)]
pub struct DatasetReport {
    pub pages: u32,
    pub inserted: usize,
    pub unchanged: usize,
    pub revised: usize,
}

#[derive(Debug)]
pub enum ArchiveError {
    Source(String, IngestError),
    Store(StoreError),
}

impl std::fmt::Display for ArchiveError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            ArchiveError::Source(d, e) => write!(f, "sosovalue {d}: {e}"),
            ArchiveError::Store(e) => write!(f, "{e}"),
        }
    }
}

impl From<StoreError> for ArchiveError {
    fn from(e: StoreError) -> Self {
        ArchiveError::Store(e)
    }
}

/// Archive one dataset: read pages from the newest until a page is empty,
/// a page has no new item, or `MAX_PAGES` is reached.
pub fn archive_dataset<S: Store, T: Transport>(
    store: &mut S,
    transport: &T,
    sleep: &mut dyn FnMut(Duration),
    api_key: &str,
    d: &Dataset,
    w: &Writer,
) -> Result<DatasetReport, ArchiveError> {
    let mut rep = DatasetReport::default();
    for page in 1..=MAX_PAGES {
        let items = with_retry(sleep, || sosovalue::fetch_page(transport, api_key, d, page))
            .map_err(|e| ArchiveError::Source(d.name.into(), e))?;
        rep.pages = page;
        if items.is_empty() {
            break;
        }
        let request = sosovalue::request_description(d, page);
        let mut new_items = 0;
        for it in &items {
            let o = Observation {
                source: sosovalue::SOURCE,
                dataset: d.name,
                record_key: &it.record_key,
                event_date: it.event_date.as_deref(),
                published_at: None,
                request: &request,
                payload: &it.payload,
            };
            match store.put_observation(w, &o)? {
                Put::Inserted => {
                    rep.inserted += 1;
                    new_items += 1;
                }
                Put::Unchanged => rep.unchanged += 1,
                Put::Revised => {
                    rep.revised += 1;
                    new_items += 1;
                }
            }
        }
        if d.page_parameter.is_none() || new_items == 0 {
            break;
        }
    }
    Ok(rep)
}

/// At most two 100-row pages per asset are archived per daily run. This seeds
/// recent history while keeping the Free monthly request budget bounded.
pub const MAX_SUPPLY_PAGES: u32 = 2;
pub const SUPPLY_PAGE_SIZE: u32 = 100;

fn put_observation<S: Store>(
    store: &mut S,
    writer: &Writer,
    dataset: &str,
    item: &sosovalue::Item,
    request: &serde_json::Value,
) -> Result<Put, StoreError> {
    let observation = Observation {
        source: sosovalue::SOURCE,
        dataset,
        record_key: &item.record_key,
        event_date: item.event_date.as_deref(),
        published_at: None,
        request,
        payload: &item.payload,
    };
    store.put_observation(writer, &observation)
}

/// Archive the listed currency IDs, recent supply history and token economics
/// for the governed five-asset universe. IDs are discovered from /currencies;
/// no provider IDs are hard-coded.
pub fn archive_currency_supply<S: Store, T: Transport>(
    store: &mut S,
    transport: &T,
    sleep: &mut dyn FnMut(Duration),
    api_key: &str,
    writer: &Writer,
) -> Result<DatasetReport, ArchiveError> {
    let mut report = DatasetReport {
        pages: 1,
        ..Default::default()
    };
    let catalog_path = "/openapi/v1/currencies";
    let catalog_url = format!("{}{}", sosovalue::BASE_URL, catalog_path);
    let catalog_body = with_retry(sleep, || {
        transport.get_with_headers(&catalog_url, &[(sosovalue::API_KEY_HEADER, api_key)])
    })
    .map_err(|e| ArchiveError::Source("currency_catalog".into(), e))?;
    let currencies =
        sosovalue::parse_dynamic_array(&catalog_body, "currency_catalog", "currency_id", None)
            .map_err(|e| ArchiveError::Source("currency_catalog".into(), e))?;

    let catalog_request = json!({
        "method": "GET",
        "base_url": sosovalue::BASE_URL,
        "path": catalog_path,
        "query": {},
        "attribution": sosovalue::ATTRIBUTION,
        "verified_from": "SoSoValue API Docs: GET /currencies",
    });
    let assets = ["BTC", "LINK", "ETH", "SOL", "HYPE"];
    // symbol -> currency IDs whose name also matches CURRENCY_NAMES.
    let mut candidates = std::collections::HashMap::<String, Vec<String>>::new();
    for item in &currencies {
        let symbol = item
            .payload
            .get("symbol")
            .and_then(serde_json::Value::as_str)
            .map(str::to_ascii_uppercase);
        let Some(symbol) = symbol.filter(|s| assets.contains(&s.as_str())) else {
            continue;
        };
        let Some(currency_id) = item.payload.get("currency_id").and_then(|value| {
            value
                .as_str()
                .map(str::to_string)
                .or_else(|| value.as_i64().map(|id| id.to_string()))
                .or_else(|| value.as_u64().map(|id| id.to_string()))
        }) else {
            continue;
        };
        let name_matches = item
            .payload
            .get("name")
            .and_then(serde_json::Value::as_str)
            .is_some_and(|name| currency_name_matches(&symbol, name));
        if name_matches {
            let ids = candidates.entry(symbol).or_default();
            if !ids.contains(&currency_id) {
                ids.push(currency_id);
            }
        }
        match put_observation(store, writer, "currency_catalog", item, &catalog_request)? {
            Put::Inserted => report.inserted += 1,
            Put::Unchanged => report.unchanged += 1,
            Put::Revised => report.revised += 1,
        }
    }

    for symbol in assets {
        let currency_id = match candidates.get(symbol).map(Vec::as_slice) {
            Some([id]) => id,
            Some(ids) if ids.len() > 1 => {
                // Do not guess between tokens: archive nothing for this asset.
                store.quality_event(
                    None,
                    "sosovalue_currency_ambiguous",
                    &json!({"source": sosovalue::SOURCE, "asset": symbol,
                            "currency_ids": ids, "run_key": writer.run_key()}),
                    writer,
                )?;
                continue;
            }
            _ => {
                store.quality_event(
                    None,
                    "sosovalue_currency_missing",
                    &json!({"source": sosovalue::SOURCE, "asset": symbol, "run_key": writer.run_key()}),
                    writer,
                )?;
                continue;
            }
        };

        // Historical supply is paginated: page/page_size, data.list[].
        let supply_dataset = format!("supply_{}", symbol.to_ascii_lowercase());
        for page in 1..=MAX_SUPPLY_PAGES {
            let path = format!("/openapi/v1/currencies/{currency_id}/supply");
            let url = format!(
                "{}{}?page={page}&page_size={SUPPLY_PAGE_SIZE}",
                sosovalue::BASE_URL,
                path
            );
            let body = match with_retry(sleep, || {
                transport.get_with_headers(&url, &[(sosovalue::API_KEY_HEADER, api_key)])
            }) {
                Ok(body) => body,
                Err(IngestError::Http { status: 404 }) => {
                    store.quality_event(
                        None,
                        "sosovalue_supply_missing",
                        &json!({
                            "source": sosovalue::SOURCE,
                            "asset": symbol,
                            "currency_id": currency_id,
                            "page": page
                        }),
                        writer,
                    )?;
                    break;
                }
                Err(e) => return Err(ArchiveError::Source(supply_dataset.clone(), e)),
            };
            let items = sosovalue::parse_dynamic_list(&body, &supply_dataset, "date", Some("date"))
                .map_err(|e| ArchiveError::Source(supply_dataset.clone(), e))?;
            report.pages += 1;
            let request = json!({
                "method": "GET",
                "base_url": sosovalue::BASE_URL,
                "path": path,
                "query": {"page": page, "page_size": SUPPLY_PAGE_SIZE},
                "currency_id": currency_id,
                "symbol": symbol,
                "attribution": sosovalue::ATTRIBUTION,
                "verified_from": "SoSoValue API Docs: GET /currencies/{currency_id}/supply",
            });
            let row_count = items.len();
            let mut new_items = 0;
            for item in &items {
                match put_observation(store, writer, &supply_dataset, item, &request)? {
                    Put::Inserted => {
                        report.inserted += 1;
                        new_items += 1;
                    }
                    Put::Unchanged => report.unchanged += 1,
                    Put::Revised => {
                        report.revised += 1;
                        new_items += 1;
                    }
                }
            }
            if row_count < SUPPLY_PAGE_SIZE as usize || new_items == 0 {
                break;
            }
        }

        // Token economics is a current object snapshot; stable key "current"
        // makes changed allocations/unlocks append a new observation revision.
        let token_dataset = format!("token_economics_{}", symbol.to_ascii_lowercase());
        let token_path = format!("/openapi/v1/currencies/{currency_id}/token-economics");
        let token_url = format!("{}{}", sosovalue::BASE_URL, token_path);
        let token_body = match with_retry(sleep, || {
            transport.get_with_headers(&token_url, &[(sosovalue::API_KEY_HEADER, api_key)])
        }) {
            Ok(body) => body,
            Err(IngestError::Http { status: 404 }) => {
                store.quality_event(
                    None,
                    "sosovalue_token_economics_missing",
                    &json!({"source": sosovalue::SOURCE, "asset": symbol, "currency_id": currency_id}),
                    writer,
                )?;
                continue;
            }
            Err(e) => return Err(ArchiveError::Source(token_dataset, e)),
        };
        let items = sosovalue::parse_dynamic_object(&token_body, &token_dataset, "current")
            .map_err(|e| ArchiveError::Source(token_dataset.clone(), e))?;
        report.pages += 1;
        let request = json!({
            "method": "GET",
            "base_url": sosovalue::BASE_URL,
            "path": token_path,
            "query": {},
            "currency_id": currency_id,
            "symbol": symbol,
            "attribution": sosovalue::ATTRIBUTION,
            "verified_from": "SoSoValue API Docs: GET /currencies/{currency_id}/token-economics",
        });
        for item in &items {
            match put_observation(store, writer, &token_dataset, item, &request)? {
                Put::Inserted => report.inserted += 1,
                Put::Unchanged => report.unchanged += 1,
                Put::Revised => report.revised += 1,
            }
        }
    }
    Ok(report)
}

/// Name word that a catalog row must contain (case-insensitive) to map to a
/// governed asset. A symbol alone is not unique: other tokens use the same
/// ticker (for example "HYPE").
const CURRENCY_NAMES: [(&str, &str); 5] = [
    ("BTC", "bitcoin"),
    ("LINK", "chainlink"),
    ("ETH", "ethereum"),
    ("SOL", "solana"),
    ("HYPE", "hyperliquid"),
];

fn currency_name_matches(symbol: &str, name: &str) -> bool {
    let name = name.to_ascii_lowercase();
    CURRENCY_NAMES
        .iter()
        .any(|(s, word)| *s == symbol && name.contains(word))
}

/// Maximum distinct macro event histories fetched from the daily calendar.
pub const MAX_MACRO_EVENT_HISTORIES: usize = 20;

fn relevant_macro_event(name: &str) -> bool {
    let n = name.to_ascii_lowercase();
    [
        "cpi",
        "pce",
        "ppi",
        "payroll",
        "unemployment",
        "pmi",
        "gdp",
        "retail sales",
        "jobless",
        "fomc",
        "interest rate",
        "federal funds",
        "ism",
        "existing home sales",
        "consumer confidence",
        "consumer sentiment",
        "housing starts",
        "durable goods",
        "industrial production",
        "trade balance",
        "personal income",
        "fed",
    ]
    .iter()
    .any(|token| n.contains(token))
}

fn macro_event_dataset_name(name: &str) -> String {
    let mut slug = String::new();
    for ch in name.chars() {
        if ch.is_ascii_alphanumeric() {
            slug.push(ch.to_ascii_lowercase());
        } else if !slug.ends_with('_') {
            slug.push('_');
        }
    }
    let slug = slug.trim_matches('_');
    format!("macro_event_{}", &slug[..slug.len().min(48)])
}

/// Archive the daily macro calendar and release histories for relevant events.
/// Event names come from the provider calendar itself, not from guessed labels.
pub fn archive_macro_event_histories<S: Store, T: Transport>(
    store: &mut S,
    transport: &T,
    sleep: &mut dyn FnMut(Duration),
    api_key: &str,
    w: &Writer,
) -> Result<DatasetReport, ArchiveError> {
    let calendar = &sosovalue::MACRO_EVENTS;
    let calendar_url = sosovalue::page_url(calendar, 1);
    let calendar_body = with_retry(sleep, || {
        transport.get_with_headers(&calendar_url, &[(sosovalue::API_KEY_HEADER, api_key)])
    })
    .map_err(|e| ArchiveError::Source(calendar.name.into(), e))?;
    let calendar_items = sosovalue::parse_response(&calendar_body, calendar)
        .map_err(|e| ArchiveError::Source(calendar.name.into(), e))?;

    let calendar_request = sosovalue::request_description(calendar, 1);
    let mut report = DatasetReport {
        pages: 1,
        ..Default::default()
    };
    let mut event_names = Vec::new();
    let mut seen_event_names = HashSet::new();
    for item in &calendar_items {
        if let Some(events) = item
            .payload
            .get("events")
            .and_then(serde_json::Value::as_array)
        {
            for event in events.iter().filter_map(serde_json::Value::as_str) {
                if relevant_macro_event(event) && seen_event_names.insert(event.to_string()) {
                    event_names.push(event.to_string());
                }
            }
        }
        let observation = Observation {
            source: sosovalue::SOURCE,
            dataset: calendar.name,
            record_key: &item.record_key,
            event_date: item.event_date.as_deref(),
            published_at: None,
            request: &calendar_request,
            payload: &item.payload,
        };
        match store.put_observation(w, &observation)? {
            Put::Inserted => report.inserted += 1,
            Put::Unchanged => report.unchanged += 1,
            Put::Revised => report.revised += 1,
        }
    }

    let mut used_datasets = HashSet::new();
    for event in event_names.into_iter().take(MAX_MACRO_EVENT_HISTORIES) {
        let dataset_name = macro_event_dataset_name(&event);
        if !used_datasets.insert(dataset_name.clone()) {
            // Two calendar names give the same dataset name. Do not mix two
            // series under one record key.
            store.quality_event(
                None,
                "sosovalue_macro_event_name_collision",
                &json!({"source": sosovalue::SOURCE, "event_name": event, "dataset": dataset_name}),
                w,
            )?;
            continue;
        }
        let path = format!(
            "/openapi/v1/macro/events/{}/history",
            sosovalue::encode_path_segment(&event)
        );
        let url = format!("{BASE_URL}{path}?limit=100", BASE_URL = sosovalue::BASE_URL);
        let body = match with_retry(sleep, || {
            transport.get_with_headers(&url, &[(sosovalue::API_KEY_HEADER, api_key)])
        }) {
            Ok(body) => body,
            Err(IngestError::Http { status: 404 }) => {
                // A calendar name can have no history. This must not fail
                // the run: a failed run repeats every dataset (quota).
                store.quality_event(
                    None,
                    "sosovalue_macro_event_history_missing",
                    &json!({"source": sosovalue::SOURCE, "event_name": event, "dataset": dataset_name}),
                    w,
                )?;
                continue;
            }
            Err(e) => return Err(ArchiveError::Source(dataset_name.clone(), e)),
        };
        let items = sosovalue::parse_dynamic_array(&body, &dataset_name, "date", Some("date"))
            .map_err(|e| ArchiveError::Source(dataset_name.clone(), e))?;
        report.pages += 1;
        let request = json!({
            "method": "GET",
            "base_url": sosovalue::BASE_URL,
            "path": path,
            "query": {"limit": 100},
            "event_name": event,
            "attribution": sosovalue::ATTRIBUTION,
            "verified_from": "SoSoValue API Docs: GET /macro/events/{event}/history",
        });
        for item in &items {
            let observation = Observation {
                source: sosovalue::SOURCE,
                dataset: &dataset_name,
                record_key: &item.record_key,
                event_date: item.event_date.as_deref(),
                published_at: None,
                request: &request,
                payload: &item.payload,
            };
            match store.put_observation(w, &observation)? {
                Put::Inserted => report.inserted += 1,
                Put::Unchanged => report.unchanged += 1,
                Put::Revised => report.revised += 1,
            }
        }
    }
    Ok(report)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::store::mem::MemStore;
    use crate::store::Lease;
    use cpx_ingest::sosovalue::NEWS;
    use serde_json::{json, Value};
    use std::cell::RefCell;

    /// Serves `per_page` items per page, ids counting down from `newest`.
    pub struct FakeSoso {
        pub newest: i64,
        pub per_page: i64,
        pub calls: RefCell<u32>,
        pub fail: bool,
    }

    impl Transport for FakeSoso {
        fn post_json(&self, _u: &str, _b: &Value) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get(&self, _u: &str) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get_with_headers(&self, u: &str, h: &[(&str, &str)]) -> Result<Vec<u8>, IngestError> {
            *self.calls.borrow_mut() += 1;
            assert_eq!(h, &[(sosovalue::API_KEY_HEADER, "k1")]);
            if self.fail {
                return Err(IngestError::Http { status: 503 });
            }
            let page: i64 = u
                .split("page_num=")
                .nth(1)
                .and_then(|x| x.split('&').next())
                .unwrap()
                .parse()
                .unwrap();
            let start = self.newest - (page - 1) * self.per_page;
            let list: Vec<Value> = (0..self.per_page)
                .map(|k| start - k)
                .filter(|id| *id > 0)
                .map(|id| json!({"id": id.to_string(), "title": format!("t{id}")}))
                .collect();
            Ok(serde_json::to_vec(&json!({"data": {"list": list}})).unwrap())
        }
    }

    fn fake(newest: i64) -> FakeSoso {
        FakeSoso {
            newest,
            per_page: 15,
            calls: RefCell::new(0),
            fail: false,
        }
    }

    #[test]
    fn first_run_reads_until_empty_then_next_run_stops_at_known_items() {
        let mut st = MemStore::default();
        let w = Writer::Manual("t");
        let t = fake(40);
        let r = archive_dataset(&mut st, &t, &mut |_| {}, "k1", &NEWS, &w).unwrap();
        assert_eq!(
            (r.inserted, r.pages),
            (40, 4),
            "3 full pages, then an empty one"
        );
        let t = fake(45);
        let r = archive_dataset(&mut st, &t, &mut |_| {}, "k1", &NEWS, &w).unwrap();
        assert_eq!((r.inserted, r.unchanged), (5, 25));
        assert_eq!(r.pages, 2, "page 2 has no new item, paging stops");
        assert_eq!(st.observations.len(), 45);
    }

    #[test]
    fn page_count_is_capped() {
        let mut st = MemStore::default();
        let t = fake(10_000);
        let r =
            archive_dataset(&mut st, &t, &mut |_| {}, "k1", &NEWS, &Writer::Manual("t")).unwrap();
        assert_eq!(r.pages, MAX_PAGES);
        assert_eq!(*t.calls.borrow(), MAX_PAGES);
    }

    #[test]
    fn source_failure_is_retried_then_reported() {
        let mut st = MemStore::default();
        let mut t = fake(5);
        t.fail = true;
        let e = archive_dataset(&mut st, &t, &mut |_| {}, "k1", &NEWS, &Writer::Manual("t"))
            .unwrap_err();
        assert!(matches!(e, ArchiveError::Source(..)));
        assert_eq!(*t.calls.borrow(), 3);
        assert!(st.observations.is_empty());
    }

    struct FakeEtf {
        calls: RefCell<Vec<String>>,
    }

    impl Transport for FakeEtf {
        fn post_json(&self, _u: &str, _b: &Value) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get(&self, _u: &str) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get_with_headers(&self, u: &str, h: &[(&str, &str)]) -> Result<Vec<u8>, IngestError> {
            assert_eq!(h, &[(sosovalue::API_KEY_HEADER, "k1")]);
            self.calls.borrow_mut().push(u.to_string());
            Ok(serde_json::to_vec(&json!({"code": 0, "data": [
                {"date": "2026-12-12", "total_net_inflow": 123.5},
                {"date": "2026-12-11", "total_net_inflow": -10.0}
            ]}))
            .unwrap())
        }
    }

    #[test]
    fn etf_archive_is_one_daily_request_and_preserves_daily_rows() {
        let mut st = MemStore::default();
        let t = FakeEtf {
            calls: RefCell::new(vec![]),
        };
        let r = archive_dataset(
            &mut st,
            &t,
            &mut |_| {},
            "k1",
            &sosovalue::ETF_BTC,
            &Writer::Manual("t"),
        )
        .unwrap();
        assert_eq!((r.pages, r.inserted), (1, 2));
        assert_eq!(t.calls.borrow().len(), 1);
        assert!(t.calls.borrow()[0].contains("symbol=BTC"));
        assert!(!t.calls.borrow()[0].contains("page_num"));
        assert_eq!(st.observations.len(), 2);
    }

    struct FakeMacro {
        calls: RefCell<Vec<String>>,
    }

    impl Transport for FakeMacro {
        fn post_json(&self, _u: &str, _b: &Value) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get(&self, _u: &str) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get_with_headers(&self, u: &str, h: &[(&str, &str)]) -> Result<Vec<u8>, IngestError> {
            assert_eq!(h, &[(sosovalue::API_KEY_HEADER, "k1")]);
            self.calls.borrow_mut().push(u.to_string());
            if u.ends_with("/macro/events") {
                return Ok(serde_json::to_vec(&json!({"code": 0, "data": [{
                    "date": "2026-12-13",
                    "events": ["CPI (YoY)", "S&P Global Services PMI", "Movie Premiere"]
                }]}))
                .unwrap());
            }
            if u.contains("CPI%20%28YoY%29") {
                return Ok(serde_json::to_vec(&json!({"code": 0, "data": [
                    {"date": "2026-12-12", "actual": "3.5%", "forecast": "3.8%", "previous": "4.2%"}
                ]}))
                .unwrap());
            }
            if u.contains("S%26P%20Global%20Services%20PMI") {
                return Ok(serde_json::to_vec(&json!({"code": 0, "data": [
                    {"date": "2026-12-11", "actual": "53.6", "forecast": "54.0", "previous": "53.1"}
                ]}))
                .unwrap());
            }
            Err(IngestError::Http { status: 404 })
        }
    }

    #[test]
    fn macro_archive_uses_calendar_names_and_encoded_event_paths() {
        let mut st = MemStore::default();
        let t = FakeMacro {
            calls: RefCell::new(vec![]),
        };
        let report = archive_macro_event_histories(
            &mut st,
            &t,
            &mut |_| {},
            "k1",
            &Writer::Manual("macro-test"),
        )
        .unwrap();
        assert_eq!(report.pages, 3);
        assert_eq!(report.inserted, 3);
        assert_eq!(t.calls.borrow().len(), 3);
        assert!(t
            .calls
            .borrow()
            .iter()
            .any(|u| u.contains("CPI%20%28YoY%29")));
        assert!(t
            .calls
            .borrow()
            .iter()
            .any(|u| u.contains("S%26P%20Global%20Services%20PMI")));
        assert!(!t.calls.borrow().iter().any(|u| u.contains("Movie")));
        assert!(st
            .observations
            .keys()
            .any(|(_, d, _)| d == "macro_event_cpi_yoy"));
        assert!(st
            .observations
            .keys()
            .any(|(_, d, _)| d == "macro_event_s_p_global_services_pmi"));
    }

    struct FakeCurrency {
        calls: RefCell<Vec<String>>,
    }

    impl Transport for FakeCurrency {
        fn post_json(&self, _u: &str, _b: &Value) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get(&self, _u: &str) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get_with_headers(&self, u: &str, h: &[(&str, &str)]) -> Result<Vec<u8>, IngestError> {
            assert_eq!(h, &[(sosovalue::API_KEY_HEADER, "k1")]);
            self.calls.borrow_mut().push(u.to_string());
            if u.ends_with("/currencies") {
                return Ok(serde_json::to_vec(&json!({"code": 0, "data": [
                    {"currency_id": "11", "symbol": "BTC", "name": "Bitcoin"},
                    {"currency_id": "12", "symbol": "LINK", "name": "Chainlink"},
                    {"currency_id": "13", "symbol": "ETH", "name": "Ethereum"},
                    {"currency_id": "14", "symbol": "SOL", "name": "Solana"},
                    {"currency_id": "15", "symbol": "HYPE", "name": "Hyperliquid"}
                ]}))
                .unwrap());
            }
            if u.contains("/supply?page=1&page_size=100") {
                return Ok(serde_json::to_vec(&json!({"code": 0, "data": {
                    "list": [{"date": "2026-12-12", "max_supply": "1000",
                              "total_supply": "900", "circulating_supply": 800}],
                    "page": 1, "page_size": 100, "total": 1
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
            Err(IngestError::Http { status: 404 })
        }
    }

    #[test]
    fn currency_catalog_drives_supply_and_token_economics_requests() {
        let mut st = MemStore::default();
        let t = FakeCurrency {
            calls: RefCell::new(vec![]),
        };
        let report = archive_currency_supply(
            &mut st,
            &t,
            &mut |_| {},
            "k1",
            &Writer::Manual("currency-test"),
        )
        .unwrap();
        assert_eq!(report.pages, 11);
        assert_eq!(report.inserted, 15);
        assert_eq!(t.calls.borrow().len(), 11);
        assert!(t
            .calls
            .borrow()
            .iter()
            .any(|u| u.contains("/currencies/11/supply")));
        assert!(t
            .calls
            .borrow()
            .iter()
            .any(|u| u.contains("/currencies/15/token-economics")));
        assert_eq!(st.observations.len(), 15);
    }

    #[test]
    fn call_budget_stops_calls_at_the_limit() {
        let t = FakeEtf {
            calls: RefCell::new(vec![]),
        };
        let budget = CallBudget::new(&t, 2);
        let mut st = MemStore::default();
        for d in [&sosovalue::ETF_BTC, &sosovalue::ETF_ETH] {
            archive_dataset(&mut st, &budget, &mut |_| {}, "k1", d, &Writer::Manual("t")).unwrap();
        }
        assert!(budget.exhausted());
        let err = archive_dataset(
            &mut st,
            &budget,
            &mut |_| {},
            "k1",
            &sosovalue::ETF_SOL,
            &Writer::Manual("t"),
        )
        .unwrap_err();
        assert!(err.to_string().contains("call limit"));
        assert_eq!(t.calls.borrow().len(), 2, "the refused call is not sent");
        assert_eq!(budget.used(), 2);
    }

    struct FakeMacroGaps;

    impl Transport for FakeMacroGaps {
        fn post_json(&self, _u: &str, _b: &Value) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get(&self, _u: &str) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get_with_headers(&self, u: &str, _h: &[(&str, &str)]) -> Result<Vec<u8>, IngestError> {
            if u.ends_with("/macro/events") {
                return Ok(serde_json::to_vec(&json!({"code": 0, "data": [{
                    "date": "2026-12-13",
                    "events": ["PPI (MoM)", "CPI (YoY)", "CPI YoY"]
                }]}))
                .unwrap());
            }
            if u.contains("CPI%20%28YoY%29") {
                return Ok(serde_json::to_vec(&json!({"code": 0, "data": [
                    {"date": "2026-12-12", "actual": "3.5%", "forecast": "3.8%", "previous": "4.2%"}
                ]}))
                .unwrap());
            }
            Err(IngestError::Http { status: 404 })
        }
    }

    #[test]
    fn missing_event_history_and_name_collision_do_not_fail_the_run() {
        let mut st = MemStore::default();
        let report = archive_macro_event_histories(
            &mut st,
            &FakeMacroGaps,
            &mut |_| {},
            "k1",
            &Writer::Manual("macro-gaps"),
        )
        .unwrap();
        // calendar + PPI (404) + CPI (YoY); "CPI YoY" has the same dataset name.
        assert_eq!(report.inserted, 2);
        let kinds: Vec<&str> = st.quality.iter().map(|q| q.1.as_str()).collect();
        assert!(kinds.contains(&"sosovalue_macro_event_history_missing"));
        assert!(kinds.contains(&"sosovalue_macro_event_name_collision"));
    }

    struct FakeCatalog(Value, RefCell<Vec<String>>);

    impl Transport for FakeCatalog {
        fn post_json(&self, _u: &str, _b: &Value) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get(&self, _u: &str) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get_with_headers(&self, u: &str, h: &[(&str, &str)]) -> Result<Vec<u8>, IngestError> {
            self.1.borrow_mut().push(u.to_string());
            if u.ends_with("/currencies") {
                return Ok(serde_json::to_vec(&json!({"code": 0, "data": self.0})).unwrap());
            }
            FakeCurrency {
                calls: RefCell::new(vec![]),
            }
            .get_with_headers(u, h)
        }
    }

    #[test]
    fn currency_symbol_needs_a_matching_name_and_one_candidate() {
        // HYPE: another token with the same ticker is ignored by name.
        // SOL: two rows named Solana -> ambiguous, nothing is fetched.
        let catalog = json!([
            {"currency_id": "11", "symbol": "BTC", "name": "Bitcoin"},
            {"currency_id": "99", "symbol": "HYPE", "name": "HypeCoin"},
            {"currency_id": "15", "symbol": "HYPE", "name": "Hyperliquid"},
            {"currency_id": "14", "symbol": "SOL", "name": "Solana"},
            {"currency_id": "16", "symbol": "SOL", "name": "Solana (Wormhole)"}
        ]);
        let mut st = MemStore::default();
        let t = FakeCatalog(catalog, RefCell::new(vec![]));
        archive_currency_supply(
            &mut st,
            &t,
            &mut |_| {},
            "k1",
            &Writer::Manual("currency-names"),
        )
        .unwrap();
        let datasets: HashSet<String> = st.observations.keys().map(|k| k.1.clone()).collect();
        assert!(datasets.contains("supply_hype") && datasets.contains("supply_btc"));
        assert!(!datasets.contains("supply_sol"));
        let calls = t.1.borrow();
        assert!(calls.iter().any(|u| u.contains("/currencies/15/supply")));
        assert!(!calls.iter().any(
            |u| ["/currencies/99/", "/currencies/14/", "/currencies/16/"]
                .iter()
                .any(|id| u.contains(id))
        ));
        let kinds: Vec<&str> = st.quality.iter().map(|q| q.1.as_str()).collect();
        assert!(kinds.contains(&"sosovalue_currency_ambiguous"));
        // LINK and ETH are not in this catalog.
        assert_eq!(
            kinds
                .iter()
                .filter(|k| **k == "sosovalue_currency_missing")
                .count(),
            2
        );
    }

    #[test]
    fn a_taken_over_run_cannot_archive() {
        let mut st = MemStore::default();
        let lease = st
            .claim_run(
                "archive_sosovalue_daily:0",
                cpx_core::jobs::JobKind::ArchiveSosovalueDaily,
                0,
                600,
            )
            .unwrap()
            .lease
            .unwrap();
        st.take_over("archive_sosovalue_daily:0");
        let e = archive_dataset(
            &mut st,
            &fake(5),
            &mut |_| {},
            "k1",
            &NEWS,
            &Writer::Run(&lease),
        )
        .unwrap_err();
        assert!(matches!(e, ArchiveError::Store(ref s) if s.is_lease_lost()));
        assert!(st.observations.is_empty());
        let _: &Lease = &lease;
    }
}
