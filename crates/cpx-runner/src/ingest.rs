//! Ingestion of closed 15-minute candles for one slot (archive forward).

use crate::store::{Put, Store, StoreError, Writer};
use cpx_core::{EpochMs, INTERVAL_15M_MS as I};
use cpx_ingest::hyperliquid::{self, Instrument, MAX_CANDLES_PER_CALL};
use cpx_ingest::transport::Transport;
use cpx_ingest::{source, IngestError, SourceCandle};
use serde_json::json;
use std::time::Duration;

pub const INTERVAL_S: i32 = 900;

/// Bars read again before the latest stored bar, to see late corrections.
pub const OVERLAP_BARS: i64 = 2;

/// First run for an instrument: read the most history that one
/// `candleSnapshot` call gives (5,000 bars, about 52 days).
pub const INITIAL_BACKFILL_BARS: i64 = MAX_CANDLES_PER_CALL;

pub const MAX_ATTEMPTS: u32 = 3;

/// Retry a transient error at most `MAX_ATTEMPTS` times in total.
pub fn with_retry<T>(
    sleep: &mut dyn FnMut(Duration),
    mut f: impl FnMut() -> Result<T, IngestError>,
) -> Result<T, IngestError> {
    let mut attempt = 1;
    loop {
        match f() {
            Err(e) if e.is_transient() && attempt < MAX_ATTEMPTS => {
                sleep(Duration::from_secs(2u64.pow(attempt)));
                attempt += 1;
            }
            other => return other,
        }
    }
}

/// Start of the read window for one instrument.
pub fn read_from(latest_open: Option<EpochMs>, slot: EpochMs) -> EpochMs {
    match latest_open {
        Some(t) => t - OVERLAP_BARS * I,
        None => slot - INITIAL_BACKFILL_BARS * I,
    }
}

#[derive(Debug, Default, Clone, PartialEq, Eq)]
pub struct InstrumentReport {
    pub fetched: usize,
    pub inserted: usize,
    pub unchanged: usize,
    pub revised: usize,
    pub rejected: usize,
    pub gaps: usize,
    pub not_closed: usize,
    /// End of the newest stored bar (open_time + interval).
    pub watermark: Option<EpochMs>,
}

#[derive(Debug)]
pub enum InstrumentError {
    Source(IngestError),
    Store(StoreError),
}

impl std::fmt::Display for InstrumentError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            InstrumentError::Source(e) => write!(f, "{e}"),
            InstrumentError::Store(e) => write!(f, "{e}"),
        }
    }
}

impl From<StoreError> for InstrumentError {
    fn from(e: StoreError) -> Self {
        InstrumentError::Store(e)
    }
}

/// Fetch, validate and store the closed bars of one instrument up to `slot`.
/// The bar that starts at `slot` is still forming and is not stored.
#[allow(clippy::too_many_arguments)]
pub fn ingest_instrument<S: Store, T: Transport>(
    store: &mut S,
    transport: &T,
    sleep: &mut dyn FnMut(Duration),
    asset_id: i16,
    inst: &Instrument,
    slot: EpochMs,
    now: EpochMs,
    w: &Writer,
) -> Result<InstrumentReport, InstrumentError> {
    let run_key = w.run_key();
    let src = inst.source();
    let latest = store.latest_open_time(asset_id, src, INTERVAL_S)?;
    let from = read_from(latest, slot);
    let bars: Vec<SourceCandle> = with_retry(sleep, || {
        hyperliquid::fetch_candles_15m(transport, &inst.coin, from, slot + I)
    })
    .map_err(InstrumentError::Source)?;
    let mut rep = InstrumentReport {
        fetched: bars.len(),
        ..Default::default()
    };
    let b = source::validate(bars, I, now);
    rep.not_closed = b.not_closed;
    for issue in &b.issues {
        rep.rejected += 1;
        store.quality_event(
            Some(asset_id),
            "candle_rejected",
            &json!({"source": src, "coin": inst.coin, "issue": issue, "run_key": run_key}),
            w,
        )?;
    }
    // A gap after the latest stored bar is also a gap.
    let mut gaps: Vec<(EpochMs, i64)> = b.gaps.iter().map(|g| (g.from, g.missing)).collect();
    if let (Some(l), Some(first)) = (latest, b.accepted.first()) {
        if first.open_time > l + I {
            gaps.push((l + I, (first.open_time - l - I) / I));
        }
    }
    for (from, missing) in gaps {
        rep.gaps += 1;
        store.quality_event(
            Some(asset_id),
            "candle_gap",
            &json!({"source": src, "coin": inst.coin, "from": from, "missing": missing, "run_key": run_key}),
            w,
        )?;
    }
    for p in store.put_candles(asset_id, src, INTERVAL_S, &b.accepted, w)? {
        match p {
            Put::Inserted => rep.inserted += 1,
            Put::Unchanged => rep.unchanged += 1,
            Put::Revised => rep.revised += 1,
        }
    }
    rep.watermark = b
        .accepted
        .last()
        .map(|c| c.open_time + I)
        .max(latest.map(|l| l + I));
    Ok(rep)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::store::mem::MemStore;
    use cpx_ingest::hyperliquid::Market;
    use serde_json::Value;
    use std::cell::RefCell;

    /// Serves `bars` closes for `[start, end]`, one bar per interval, except
    /// the open times in `missing`. Fails the first `fail` calls with 503.
    pub struct FakeHl {
        pub missing: Vec<EpochMs>,
        pub close: String,
        pub fail: RefCell<u32>,
        pub calls: RefCell<u32>,
    }

    impl FakeHl {
        pub fn new() -> Self {
            Self {
                missing: vec![],
                close: "100.5".into(),
                fail: RefCell::new(0),
                calls: RefCell::new(0),
            }
        }
    }

    impl Transport for FakeHl {
        fn post_json(&self, _u: &str, body: &Value) -> Result<Vec<u8>, IngestError> {
            *self.calls.borrow_mut() += 1;
            if *self.fail.borrow() > 0 {
                *self.fail.borrow_mut() -= 1;
                return Err(IngestError::Http { status: 503 });
            }
            let s = body["req"]["startTime"].as_i64().unwrap();
            let e = body["req"]["endTime"].as_i64().unwrap();
            let mut out = vec![];
            let mut t = s;
            while t <= e {
                if !self.missing.contains(&t) {
                    out.push(
                        json!({"t": t, "T": t + I - 1, "s": body["req"]["coin"], "i": "15m",
                        "o": "100", "h": "101", "l": "99", "c": self.close, "v": "3", "n": 1}),
                    );
                }
                t += I;
            }
            Ok(serde_json::to_vec(&out).unwrap())
        }
        fn get(&self, _u: &str) -> Result<Vec<u8>, IngestError> {
            Err(IngestError::Http { status: 404 })
        }
    }

    fn perp(coin: &str) -> Instrument {
        Instrument {
            asset: coin.into(),
            market: Market::Perp,
            coin: coin.into(),
            base: None,
            quote: None,
            base_token_id: None,
        }
    }

    const SLOT: EpochMs = 100_000 * I;

    #[test]
    fn first_run_backfills_and_drops_forming_bar() {
        let mut st = MemStore::default();
        let t = FakeHl::new();
        let now = SLOT + 5_000;
        let r = ingest_instrument(
            &mut st,
            &t,
            &mut |_| {},
            1,
            &perp("BTC"),
            SLOT,
            now,
            &Writer::Manual("k"),
        )
        .unwrap();
        assert_eq!(r.inserted as i64, INITIAL_BACKFILL_BARS);
        assert_eq!(r.not_closed, 1);
        assert_eq!(r.watermark, Some(SLOT));
        assert_eq!(
            st.latest_open_time(1, "hyperliquid_perp", INTERVAL_S)
                .unwrap(),
            Some(SLOT - I)
        );
    }

    #[test]
    fn next_slot_overlaps_and_records_revision() {
        let mut st = MemStore::default();
        let mut t = FakeHl::new();
        ingest_instrument(
            &mut st,
            &t,
            &mut |_| {},
            1,
            &perp("BTC"),
            SLOT,
            SLOT + 1,
            &Writer::Manual("k1"),
        )
        .unwrap();
        t.close = "100.6".into();
        let r = ingest_instrument(
            &mut st,
            &t,
            &mut |_| {},
            1,
            &perp("BTC"),
            SLOT + I,
            SLOT + I + 1,
            &Writer::Manual("k2"),
        )
        .unwrap();
        // Read from latest - 2 bars: the latest bar and the 2 before it are
        // revised, and 1 new bar is inserted.
        assert_eq!((r.inserted, r.revised, r.unchanged), (1, 3, 0));
        assert_eq!(
            st.quality
                .iter()
                .filter(|q| q.1 == "candle_revision")
                .count(),
            3
        );
    }

    #[test]
    fn gaps_are_recorded_not_filled() {
        let mut st = MemStore::default();
        let mut t = FakeHl::new();
        ingest_instrument(
            &mut st,
            &t,
            &mut |_| {},
            1,
            &perp("BTC"),
            SLOT,
            SLOT + 1,
            &Writer::Manual("k1"),
        )
        .unwrap();
        // Outage: the provider has no bars for SLOT and SLOT + I.
        t.missing = vec![SLOT, SLOT + I];
        let r = ingest_instrument(
            &mut st,
            &t,
            &mut |_| {},
            1,
            &perp("BTC"),
            SLOT + 3 * I,
            SLOT + 3 * I + 1,
            &Writer::Manual("k2"),
        )
        .unwrap();
        assert_eq!(r.gaps, 1);
        let g = st.quality.iter().find(|q| q.1 == "candle_gap").unwrap();
        assert_eq!(g.2["from"], SLOT);
        assert_eq!(g.2["missing"], 2);
        assert!(st.candles.keys().all(|k| k.3 != SLOT && k.3 != SLOT + I));
    }

    #[test]
    fn transient_errors_retry_three_times_at_most() {
        let mut st = MemStore::default();
        let t = FakeHl::new();
        *t.fail.borrow_mut() = 2;
        let mut sleeps = vec![];
        let r = ingest_instrument(
            &mut st,
            &t,
            &mut |d| sleeps.push(d),
            1,
            &perp("BTC"),
            SLOT,
            SLOT + 1,
            &Writer::Manual("k"),
        );
        assert!(r.is_ok());
        assert_eq!(sleeps.len(), 2);
        let t = FakeHl::new();
        *t.fail.borrow_mut() = 3;
        let r = ingest_instrument(
            &mut st,
            &t,
            &mut |_| {},
            1,
            &perp("ETH"),
            SLOT,
            SLOT + 1,
            &Writer::Manual("k"),
        );
        assert!(matches!(
            r,
            Err(InstrumentError::Source(IngestError::Http { status: 503 }))
        ));
        assert_eq!(*t.calls.borrow(), 3);
    }

    #[test]
    fn non_transient_errors_do_not_retry() {
        let mut n = 0;
        let r: Result<(), _> = with_retry(&mut |_| {}, || {
            n += 1;
            Err(IngestError::Parse("x".into()))
        });
        assert!(r.is_err());
        assert_eq!(n, 1);
    }
}
