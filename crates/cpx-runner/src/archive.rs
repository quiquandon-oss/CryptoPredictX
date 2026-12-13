//! Daily forward archive of SoSoValue datasets (owner build requirement,
//! QUI-34 comment 3cc7dcf3: "archive Hyperliquid 15m and SoSoValue data
//! forward from the start").
//!
//! Quota (SoSoValue Free: 10,000 calls per month, 100 per minute):
//! - One run per UTC day, at or after `Config::archive_after_ms`.
//! - News: at most `MAX_PAGES` pages and 3 attempts per page. Four ETF
//!   series: one request each and 3 attempts per request. Worst case is
//!   72 calls/day (about 2,160/month); normal case is about 6/day.
//!   No 15-minute polling.
//! - A failed run is retried by the next ticks of the same day, at most 3
//!   attempts (claim rules). No 15-minute polling.
//!
//! A SoSoValue failure does not affect Hyperliquid ingestion or the
//! forecast ledger: it fails only its own run.

use crate::ingest::with_retry;
use crate::store::{Observation, Put, Store, StoreError, Writer};
use cpx_ingest::sosovalue::{self, Dataset};
use cpx_ingest::transport::Transport;
use cpx_ingest::IngestError;
use std::time::Duration;

/// Pages read per dataset and day, at most.
pub const MAX_PAGES: u32 = 20;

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
