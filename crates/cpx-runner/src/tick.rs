//! One scheduler tick: ingest the current 15-minute slot, record missed
//! hourly slots, write the hourly ledger rows if the slot is on time, and
//! run the daily SoSoValue archive once per UTC day.
//!
//! Each step is its own run with its own claim and lease. A failure in one
//! step does not stop the others. A worker whose lease was taken over stops
//! writing for that run, does not finish it, and reports `run_lease_lost`.

use crate::archive::{
    archive_currency_supply, archive_dataset, archive_macro_event_histories, ArchiveError,
    CallBudget, DatasetReport, MAX_CALLS_PER_RUN,
};
use crate::forecast::{checked, horizon_str, Forecaster, Prediction, HORIZONS};
use crate::ingest::{ingest_instrument, with_retry, InstrumentReport, INTERVAL_S};
use crate::plan::{plan_tick, TickPlan, DEFAULT_FORECAST_GRACE_MS};
use crate::store::{Claim, Lease, PredictionRow, RunStatus, Store, StoreError, Writer};
use cpx_core::jobs::{idempotency_key, slot_start, JobKind};
use cpx_core::{EpochMs, INTERVAL_15M_MS as I};
use cpx_ingest::hyperliquid::{self, Market, SOURCE_PERP};
use cpx_ingest::sosovalue;
use cpx_ingest::transport::Transport;
use cpx_ingest::universe::{ASSETS, ASSET_NAMES};
use serde_json::json;
use std::time::Duration;

pub const MISSED_REASON: &str = "missed: not backdated";
pub const ARCHIVE_NOT_CONFIGURED: &str =
    "not configured: CPX_SOSOVALUE_API_KEY is not set (no SoSoValue call made)";

/// The daily archive runs at or after this time of the UTC day.
pub const DEFAULT_ARCHIVE_AFTER_MS: EpochMs = 2 * 3_600_000;

#[derive(Clone)]
pub struct Config {
    pub lease_s: i32,
    pub grace_ms: EpochMs,
    pub archive_after_ms: EpochMs,
    /// SoSoValue API key. Never printed (see the Debug impl).
    pub sosovalue_api_key: Option<String>,
}

impl std::fmt::Debug for Config {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Config")
            .field("lease_s", &self.lease_s)
            .field("grace_ms", &self.grace_ms)
            .field("archive_after_ms", &self.archive_after_ms)
            .field(
                "sosovalue_api_key",
                &self.sosovalue_api_key.as_ref().map(|_| "<set>"),
            )
            .finish()
    }
}

impl Default for Config {
    fn default() -> Self {
        Self {
            lease_s: 600,
            grace_ms: DEFAULT_FORECAST_GRACE_MS,
            archive_after_ms: DEFAULT_ARCHIVE_AFTER_MS,
            sosovalue_api_key: None,
        }
    }
}

#[derive(Debug, Default)]
pub struct IngestSummary {
    pub claim: Option<Claim>,
    pub status: Option<RunStatus>,
    pub instruments: Vec<(String, String, Result<InstrumentReport, String>)>,
    pub error: Option<String>,
    pub lease_lost: bool,
}

#[derive(Debug, Default)]
pub struct ForecastSummary {
    pub claim: Option<Claim>,
    pub forecasts: usize,
    pub no_predictions: usize,
    pub duplicates: usize,
    pub lease_lost: bool,
}

#[derive(Debug, Default)]
pub struct ArchiveSummary {
    pub slot: EpochMs,
    pub claim: Option<Claim>,
    pub status: Option<RunStatus>,
    /// True if this tick recorded the day as skipped (no API key).
    pub skipped_not_configured: bool,
    pub datasets: Vec<(&'static str, Result<DatasetReport, String>)>,
    pub lease_lost: bool,
    /// SoSoValue calls sent by this run, retries included.
    pub sosovalue_calls: u32,
}

#[derive(Debug)]
pub struct TickReport {
    pub plan: TickPlan,
    pub ingest: IngestSummary,
    pub skipped_recorded: usize,
    pub forecast: ForecastSummary,
    /// None before `archive_after_ms` of the UTC day.
    pub archive: Option<ArchiveSummary>,
}

/// Record that this worker lost the lease of `key`. Not fenced.
fn report_lease_lost<S: Store>(store: &mut S, key: &str, e: &StoreError) -> Result<(), StoreError> {
    store.system_event(
        "run_lease_lost",
        &json!({"run_key": key, "error": e.to_string()}),
    )
}

/// Finish a run. Returns Ok(false) if the lease was lost (already reported).
fn finish<S: Store>(
    store: &mut S,
    lease: &Lease,
    status: RunStatus,
    watermark: Option<EpochMs>,
    error: Option<&str>,
) -> Result<bool, StoreError> {
    match store.finish_run(lease, status, watermark, error) {
        Ok(()) => Ok(true),
        Err(e) if e.is_lease_lost() => {
            report_lease_lost(store, &lease.run_key, &e)?;
            Ok(false)
        }
        Err(e) => Err(e),
    }
}

pub fn tick<S: Store, T: Transport, F: Forecaster>(
    store: &mut S,
    transport: &T,
    forecaster: &mut F,
    sleep: &mut dyn FnMut(Duration),
    now: EpochMs,
    cfg: &Config,
) -> Result<TickReport, StoreError> {
    let last = store.last_slot(JobKind::ForecastHourly)?;
    let plan = plan_tick(now, last, cfg.grace_ms);
    let assets: Vec<(&str, &str)> = ASSETS
        .iter()
        .copied()
        .zip(ASSET_NAMES.iter().copied())
        .collect();
    let ids = store.ensure_assets(&assets)?;

    let ingest = run_ingest(store, transport, sleep, now, &plan, &ids, cfg)?;

    let mut skipped_recorded = 0;
    for &slot in &plan.missed_forecast_slots {
        let key = idempotency_key(JobKind::ForecastHourly, slot);
        if store.record_skipped(&key, JobKind::ForecastHourly, slot, MISSED_REASON)? {
            skipped_recorded += 1;
        }
    }
    if plan.missed_not_recorded > 0 {
        store.system_event(
            "forecast_slots_not_recorded",
            &json!({"count": plan.missed_not_recorded, "reason": MISSED_REASON}),
        )?;
    }

    let mut forecast = ForecastSummary::default();
    if let Some(fs) = plan.forecast_slot {
        let key = idempotency_key(JobKind::ForecastHourly, fs);
        let co = store.claim_run(&key, JobKind::ForecastHourly, fs, cfg.lease_s)?;
        forecast.claim = Some(co.claim);
        if let Some(lease) = co.lease {
            match write_ledger(store, forecaster, fs, &lease, &ids, &mut forecast) {
                Ok(()) => {
                    forecast.lease_lost =
                        !finish(store, &lease, RunStatus::Succeeded, Some(fs), None)?;
                }
                Err(e) if e.is_lease_lost() => {
                    report_lease_lost(store, &key, &e)?;
                    forecast.lease_lost = true;
                }
                Err(e) => {
                    finish(store, &lease, RunStatus::Failed, None, Some(&e.to_string()))?;
                    return Err(e);
                }
            }
        }
    }

    // Last, so a slow or failing source cannot delay the forecast slot.
    let archive = run_archive(store, transport, sleep, now, cfg)?;

    Ok(TickReport {
        plan,
        ingest,
        skipped_recorded,
        forecast,
        archive,
    })
}

fn run_ingest<S: Store, T: Transport>(
    store: &mut S,
    transport: &T,
    sleep: &mut dyn FnMut(Duration),
    now: EpochMs,
    plan: &TickPlan,
    ids: &std::collections::HashMap<String, i16>,
    cfg: &Config,
) -> Result<IngestSummary, StoreError> {
    let slot = plan.ingest_slot;
    let key = idempotency_key(JobKind::Ingest15m, slot);
    let mut sum = IngestSummary::default();
    let co = store.claim_run(&key, JobKind::Ingest15m, slot, cfg.lease_s)?;
    sum.claim = Some(co.claim);
    let Some(lease) = co.lease else {
        return Ok(sum);
    };
    let w = Writer::Run(&lease);
    let lost = |store: &mut S, mut sum: IngestSummary, e: &StoreError| {
        report_lease_lost(store, &key, e)?;
        sum.lease_lost = true;
        sum.error = Some(e.to_string());
        Ok(sum)
    };
    let universe = match with_retry(sleep, || hyperliquid::fetch_universe(transport, &ASSETS)) {
        Ok(u) => u,
        Err(e) => {
            let msg = format!("instrument mapping: {e}");
            store.system_event(
                "ingest_mapping_failed",
                &json!({"run_key": key, "error": msg}),
            )?;
            sum.lease_lost = !finish(store, &lease, RunStatus::Failed, None, Some(&msg))?;
            sum.status = Some(RunStatus::Failed);
            sum.error = Some(msg);
            return Ok(sum);
        }
    };
    let mut perp_watermarks = Vec::new();
    let mut failures = 0;
    for inst in &universe {
        let id = *ids
            .get(&inst.asset)
            .ok_or_else(|| StoreError(format!("asset {} has no id", inst.asset)))?;
        match store.record_instrument(id, inst, &w) {
            Ok(()) => {}
            Err(e) if e.is_lease_lost() => return lost(store, sum, &e),
            Err(e) => return Err(e),
        }
        let r = match ingest_instrument(store, transport, sleep, id, inst, slot, now, &w) {
            Ok(r) => Ok(r),
            Err(crate::ingest::InstrumentError::Store(e)) if e.is_lease_lost() => {
                return lost(store, sum, &e);
            }
            Err(crate::ingest::InstrumentError::Store(e)) => {
                finish(store, &lease, RunStatus::Failed, None, Some(&e.to_string())).ok();
                return Err(e);
            }
            Err(crate::ingest::InstrumentError::Source(e)) => {
                failures += 1;
                store.system_event(
                    "ingest_instrument_failed",
                    &json!({"run_key": key, "asset": inst.asset, "source": inst.source(),
                            "coin": inst.coin, "error": e.to_string()}),
                )?;
                Err(e.to_string())
            }
        };
        if inst.market == Market::Perp {
            perp_watermarks.push(r.as_ref().ok().and_then(|r| r.watermark));
        }
        sum.instruments
            .push((inst.asset.clone(), inst.source().to_string(), r));
    }
    // One instrument's failure does not stop the others. The run fails only
    // if every instrument failed. The next slot reads again from the latest
    // stored bar, so a short outage is filled from the source, never invented.
    let (status, err) = if failures == universe.len() {
        (
            RunStatus::Failed,
            Some("every instrument failed".to_string()),
        )
    } else {
        (RunStatus::Succeeded, None)
    };
    let watermark = if perp_watermarks.iter().all(Option::is_some) {
        perp_watermarks.into_iter().flatten().min()
    } else {
        None
    };
    if finish(store, &lease, status, watermark, err.as_deref())? {
        sum.status = Some(status);
        sum.error = err;
    } else {
        sum.lease_lost = true;
    }
    Ok(sum)
}

fn run_archive<S: Store, T: Transport>(
    store: &mut S,
    transport: &T,
    sleep: &mut dyn FnMut(Duration),
    now: EpochMs,
    cfg: &Config,
) -> Result<Option<ArchiveSummary>, StoreError> {
    let job = JobKind::ArchiveSosovalueDaily;
    let day = slot_start(job, now);
    if now < day + cfg.archive_after_ms {
        return Ok(None);
    }
    let key = idempotency_key(job, day);
    let mut sum = ArchiveSummary {
        slot: day,
        ..Default::default()
    };
    let Some(api_key) = cfg.sosovalue_api_key.as_deref().filter(|k| !k.is_empty()) else {
        // Visible once per day in job_runs; never a silent gap.
        sum.skipped_not_configured =
            store.record_skipped(&key, job, day, ARCHIVE_NOT_CONFIGURED)?;
        return Ok(Some(sum));
    };
    let co = store.claim_run(&key, job, day, cfg.lease_s)?;
    sum.claim = Some(co.claim);
    let Some(lease) = co.lease else {
        return Ok(Some(sum));
    };
    let w = Writer::Run(&lease);
    // All SoSoValue calls of this run share one limit (quota, see archive.rs).
    let budget = CallBudget::new(transport, MAX_CALLS_PER_RUN);
    let transport = &budget;
    let mut failures = 0;
    for d in sosovalue::DATASETS {
        match archive_dataset(store, transport, sleep, api_key, d, &w) {
            Ok(r) => sum.datasets.push((d.name, Ok(r))),
            Err(ArchiveError::Store(e)) if e.is_lease_lost() => {
                report_lease_lost(store, &key, &e)?;
                sum.lease_lost = true;
                return Ok(Some(sum));
            }
            Err(ArchiveError::Store(e)) => {
                finish(store, &lease, RunStatus::Failed, None, Some(&e.to_string())).ok();
                return Err(e);
            }
            Err(e @ ArchiveError::Source(..)) => {
                failures += 1;
                store.system_event(
                    "archive_dataset_failed",
                    &json!({"run_key": key, "source": sosovalue::SOURCE, "dataset": d.name,
                            "error": e.to_string()}),
                )?;
                sum.datasets.push((d.name, Err(e.to_string())));
            }
        }
    }
    match archive_macro_event_histories(store, transport, sleep, api_key, &w) {
        Ok(r) => sum.datasets.push(("macro_event_history", Ok(r))),
        Err(ArchiveError::Store(e)) if e.is_lease_lost() => {
            report_lease_lost(store, &key, &e)?;
            sum.lease_lost = true;
            return Ok(Some(sum));
        }
        Err(ArchiveError::Store(e)) => {
            finish(store, &lease, RunStatus::Failed, None, Some(&e.to_string())).ok();
            return Err(e);
        }
        Err(e @ ArchiveError::Source(..)) => {
            failures += 1;
            store.system_event(
                "archive_dataset_failed",
                &json!({"run_key": key, "source": sosovalue::SOURCE,
                        "dataset": "macro_event_history", "error": e.to_string()}),
            )?;
            sum.datasets
                .push(("macro_event_history", Err(e.to_string())));
        }
    }
    match archive_currency_supply(store, transport, sleep, api_key, &w) {
        Ok(r) => sum.datasets.push(("currency_supply_tokenomics", Ok(r))),
        Err(ArchiveError::Store(e)) if e.is_lease_lost() => {
            report_lease_lost(store, &key, &e)?;
            sum.lease_lost = true;
            return Ok(Some(sum));
        }
        Err(ArchiveError::Store(e)) => {
            finish(store, &lease, RunStatus::Failed, None, Some(&e.to_string())).ok();
            return Err(e);
        }
        Err(e @ ArchiveError::Source(..)) => {
            failures += 1;
            store.system_event(
                "archive_dataset_failed",
                &json!({"run_key": key, "source": sosovalue::SOURCE,
                        "dataset": "currency_supply_tokenomics", "error": e.to_string()}),
            )?;
            sum.datasets
                .push(("currency_supply_tokenomics", Err(e.to_string())));
        }
    }
    sum.sosovalue_calls = budget.used();
    if budget.exhausted() {
        store.system_event(
            "archive_call_limit_reached",
            &json!({"run_key": key, "source": sosovalue::SOURCE, "limit": MAX_CALLS_PER_RUN}),
        )?;
    }
    // A failed dataset fails the run, so a later tick of the same day
    // retries it (at most 3 attempts). Stored items are not duplicated.
    let (status, err) = if failures > 0 {
        (
            RunStatus::Failed,
            Some(format!("{failures} dataset(s) failed")),
        )
    } else {
        (RunStatus::Succeeded, None)
    };
    if finish(store, &lease, status, None, err.as_deref())? {
        sum.status = Some(status);
    } else {
        sum.lease_lost = true;
    }
    Ok(Some(sum))
}

fn write_ledger<S: Store, F: Forecaster>(
    store: &mut S,
    forecaster: &mut F,
    fs: EpochMs,
    lease: &Lease,
    ids: &std::collections::HashMap<String, i16>,
    sum: &mut ForecastSummary,
) -> Result<(), StoreError> {
    let key = lease.run_key.as_str();
    for asset in ASSETS {
        let id = ids[asset];
        let data_end = store
            .latest_open_time(id, SOURCE_PERP, INTERVAL_S)?
            .map(|t| t + I);
        let fresh = data_end.is_some_and(|e| e >= fs);
        for h in HORIZONS {
            let p = if fresh {
                checked(forecaster.forecast(asset, h, fs))
            } else {
                Prediction::NoPrediction {
                    reason: match data_end {
                        Some(e) => format!(
                            "input data is stale: last closed bar ends {} min before the slot",
                            (fs - e) / 60_000
                        ),
                        None => "input data is stale: no stored bar".to_string(),
                    },
                }
            };
            let row = match p {
                Prediction::Forecast {
                    probabilities,
                    confidence,
                    model_version,
                } => {
                    sum.forecasts += 1;
                    PredictionRow {
                        run_key: key.into(),
                        asset_id: id,
                        horizon: horizon_str(h),
                        created_at: fs,
                        information_cutoff: fs,
                        probabilities: Some(probabilities),
                        confidence: Some(confidence),
                        model_version: Some(model_version),
                        data_quality: "ok",
                        reason: None,
                    }
                }
                Prediction::NoPrediction { reason } => {
                    sum.no_predictions += 1;
                    PredictionRow {
                        run_key: key.into(),
                        asset_id: id,
                        horizon: horizon_str(h),
                        created_at: fs,
                        information_cutoff: fs,
                        probabilities: None,
                        confidence: None,
                        model_version: None,
                        data_quality: if fresh { "ok" } else { "stale" },
                        reason: Some(reason),
                    }
                }
            };
            if !store.insert_prediction(lease, &row)? {
                sum.duplicates += 1;
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::forecast::{Unavailable, NOT_INTEGRATED};
    use crate::store::mem::MemStore;
    use cpx_core::forecast::Horizon;
    use cpx_ingest::IngestError;
    use serde_json::Value;

    const META: &[u8] = include_bytes!("../../cpx-ingest/tests/fixtures/hyperliquid_meta.json");
    const SPOT: &[u8] =
        include_bytes!("../../cpx-ingest/tests/fixtures/hyperliquid_spot_meta.json");
    const H: EpochMs = 3_600_000;
    const T0: EpochMs = 490_000 * H;

    struct Fake {
        down: Vec<&'static str>,
    }

    impl Transport for Fake {
        fn post_json(&self, _u: &str, b: &Value) -> Result<Vec<u8>, IngestError> {
            match b["type"].as_str().unwrap() {
                "meta" => Ok(META.to_vec()),
                "spotMeta" => Ok(SPOT.to_vec()),
                _ => {
                    let coin = b["req"]["coin"].as_str().unwrap();
                    if self.down.contains(&coin) {
                        return Err(IngestError::Http { status: 502 });
                    }
                    let (s, e) = (
                        b["req"]["startTime"].as_i64().unwrap(),
                        b["req"]["endTime"].as_i64().unwrap(),
                    );
                    let v: Vec<Value> = (0..)
                        .map(|k| s + k * I)
                        .take_while(|t| *t <= e)
                        .map(|t| json!({"t": t, "T": t + I - 1, "s": coin, "i": "15m",
                                        "o": "10", "h": "11", "l": "9", "c": "10.5", "v": "1", "n": 1}))
                        .collect();
                    Ok(serde_json::to_vec(&v).unwrap())
                }
            }
        }
        fn get(&self, _u: &str) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        /// SoSoValue: 3 items on page 1, then an empty page. "soso" in
        /// `down` makes every call fail.
        fn get_with_headers(&self, u: &str, h: &[(&str, &str)]) -> Result<Vec<u8>, IngestError> {
            assert_eq!(h, &[(sosovalue::API_KEY_HEADER, "test-key")]);
            if self.down.contains(&"soso") {
                return Err(IngestError::Http { status: 503 });
            }
            if u.ends_with("/macro/events") {
                return Ok(serde_json::to_vec(&json!({"code": 0, "data": [{
                    "date": "2026-12-13",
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
                let rows = vec![
                    json!({"date": "2026-12-13", "total_net_inflow": 123.5, "symbol": symbol}),
                ];
                return Ok(serde_json::to_vec(&json!({"code": 0, "data": rows})).unwrap());
            }
            let list: Vec<Value> = if u.contains("page_num=1&") {
                (1..=3).map(|i| json!({"id": i, "title": "t"})).collect()
            } else {
                vec![]
            };
            Ok(serde_json::to_vec(&json!({"data": {"list": list}})).unwrap())
        }
    }

    fn with_key() -> Config {
        Config {
            sosovalue_api_key: Some("test-key".into()),
            ..Config::default()
        }
    }

    struct Fixed;
    impl Forecaster for Fixed {
        fn forecast(&mut self, _a: &str, _h: Horizon, _c: EpochMs) -> Prediction {
            Prediction::Forecast {
                probabilities: [0.2, 0.5, 0.3],
                confidence: 0.5,
                model_version: "m".into(),
            }
        }
    }

    fn run(st: &mut MemStore, t: &Fake, now: EpochMs) -> TickReport {
        tick(
            st,
            t,
            &mut Unavailable,
            &mut |_| {},
            now,
            &Config::default(),
        )
        .unwrap()
    }

    #[test]
    fn on_time_tick_ingests_and_writes_15_ledger_rows() {
        let mut st = MemStore::default();
        let r = run(&mut st, &Fake { down: vec![] }, T0 + 30_000);
        assert_eq!(r.ingest.status, Some(RunStatus::Succeeded));
        assert_eq!(r.ingest.instruments.len(), 6);
        assert_eq!(st.instruments.len(), 6);
        assert_eq!(st.predictions.len(), 15);
        assert!(st
            .predictions
            .iter()
            .all(|p| p.reason.as_deref() == Some(NOT_INTEGRATED)
                && p.information_cutoff == T0
                && p.data_quality == "ok"));
        assert_eq!(st.runs[&format!("ingest_15m:{T0}")].watermark, Some(T0));
        assert_eq!(
            st.runs[&format!("forecast_hourly:{T0}")].status,
            "succeeded"
        );
    }

    #[test]
    fn repeated_tick_in_same_slot_does_nothing() {
        let mut st = MemStore::default();
        let t = Fake { down: vec![] };
        run(&mut st, &t, T0 + 30_000);
        let n = st.candles.len();
        let r = run(&mut st, &t, T0 + 60_000);
        assert_eq!(r.ingest.claim, Some(Claim::Done));
        assert_eq!(r.forecast.claim, None, "slot already has a row");
        assert_eq!((st.candles.len(), st.predictions.len()), (n, 15));
    }

    #[test]
    fn busy_lease_is_respected() {
        let mut st = MemStore {
            force_claim: Some(Claim::Busy),
            ..Default::default()
        };
        let r = run(&mut st, &Fake { down: vec![] }, T0 + 30_000);
        assert_eq!(r.ingest.claim, Some(Claim::Busy));
        assert!(st.candles.is_empty());
    }

    #[test]
    fn one_instrument_down_does_not_block_the_others() {
        let mut st = MemStore::default();
        let r = run(&mut st, &Fake { down: vec!["SOL"] }, T0 + 30_000);
        assert_eq!(r.ingest.status, Some(RunStatus::Succeeded));
        assert_eq!(
            r.ingest.instruments.iter().filter(|i| i.2.is_err()).count(),
            1
        );
        assert_eq!(
            st.system
                .iter()
                .filter(|s| s.0 == "ingest_instrument_failed")
                .count(),
            1
        );
        assert_eq!(
            st.runs[&format!("ingest_15m:{T0}")].watermark,
            None,
            "a perp has no data"
        );
        let sol = st.assets["SOL"];
        let stale: Vec<_> = st
            .predictions
            .iter()
            .filter(|p| p.asset_id == sol)
            .collect();
        assert_eq!(stale.len(), 3);
        assert!(stale.iter().all(|p| p.data_quality == "stale"));
    }

    #[test]
    fn all_down_fails_ingest_and_ledger_is_stale() {
        let mut st = MemStore::default();
        let r = run(
            &mut st,
            &Fake {
                down: vec!["BTC", "LINK", "ETH", "SOL", "HYPE", "@107"],
            },
            T0 + 30_000,
        );
        assert_eq!(r.ingest.status, Some(RunStatus::Failed));
        assert_eq!(st.predictions.len(), 15);
        assert!(st
            .predictions
            .iter()
            .all(|p| p.reason.as_deref() == Some("input data is stale: no stored bar")));
    }

    #[test]
    fn late_tick_records_skips_and_does_not_forecast() {
        let mut st = MemStore::default();
        let t = Fake { down: vec![] };
        run(&mut st, &t, T0 + 30_000);
        let r = run(&mut st, &t, T0 + 3 * H + 20 * 60_000);
        assert_eq!(r.forecast.claim, None);
        assert_eq!(r.skipped_recorded, 3);
        for k in 1..=3 {
            let run = &st.runs[&format!("forecast_hourly:{}", T0 + k * H)];
            assert_eq!(
                (run.status, run.error.as_deref()),
                ("skipped", Some(MISSED_REASON))
            );
        }
        assert_eq!(st.predictions.len(), 15, "no backdated rows");
    }

    #[test]
    fn fresh_data_reaches_the_forecaster() {
        let mut st = MemStore::default();
        let t = Fake { down: vec![] };
        tick(
            &mut st,
            &t,
            &mut Fixed,
            &mut |_| {},
            T0 + 30_000,
            &Config::default(),
        )
        .unwrap();
        assert!(st
            .predictions
            .iter()
            .all(|p| p.probabilities == Some([0.2, 0.5, 0.3])));
    }

    #[test]
    fn worker_taken_over_during_ingest_stops_and_does_not_finish() {
        let mut st = MemStore {
            take_over_after_writes: Some(4),
            ..Default::default()
        };
        let r = run(&mut st, &Fake { down: vec![] }, T0 + 30_000);
        assert!(r.ingest.lease_lost);
        assert_eq!(r.ingest.status, None, "the old worker does not finish");
        let run = &st.runs[&format!("ingest_15m:{T0}")];
        assert_eq!(
            (run.status, run.generation),
            ("running", 2),
            "left to the new owner"
        );
        assert_eq!(
            st.system.iter().filter(|s| s.0 == "run_lease_lost").count(),
            1
        );
        // Only the writes before the takeover reached the store: the
        // instruments after it were not recorded and have no candles.
        let n = st.instruments.len();
        assert!((1..6).contains(&n), "instruments recorded: {n}");
        let series: std::collections::BTreeSet<_> =
            st.candles.keys().map(|k| (k.0, k.1.clone())).collect();
        assert!(series.len() <= n);
        // The forecast run is a separate run and is not affected.
        assert_eq!(st.predictions.len(), 15);
    }

    #[test]
    fn worker_taken_over_during_forecast_writes_no_more_rows() {
        let t = Fake { down: vec![] };
        let mut probe = MemStore::default();
        run(&mut probe, &t, T0 + 30_000);
        let total = probe.fenced_writes;
        let mut st = MemStore {
            take_over_after_writes: Some(total - 10),
            ..Default::default()
        };
        let r = run(&mut st, &t, T0 + 30_000);
        assert_eq!(r.ingest.status, Some(RunStatus::Succeeded));
        assert!(r.forecast.lease_lost);
        assert_eq!(st.predictions.len(), 5);
        assert_eq!(
            st.runs[&format!("forecast_hourly:{T0}")].status,
            "running",
            "not finished by the old worker"
        );
    }

    #[test]
    fn archive_runs_once_per_day_with_a_key() {
        let mut st = MemStore::default();
        let t = Fake { down: vec![] };
        let r = tick(
            &mut st,
            &t,
            &mut Unavailable,
            &mut |_| {},
            T0 + 30_000,
            &with_key(),
        )
        .unwrap();
        let a = r.archive.unwrap();
        assert_eq!(a.status, Some(RunStatus::Succeeded));
        assert_eq!(a.datasets[0].1.as_ref().unwrap().inserted, 3);
        // news 2 pages + 4 ETF + rates + FOMC + 4 rate histories + calendar
        // + 2 event histories + catalog + 5 x (supply + token economics).
        assert_eq!(a.sosovalue_calls, 26);
        assert_eq!(st.observations.len(), 31);
        let r = tick(
            &mut st,
            &t,
            &mut Unavailable,
            &mut |_| {},
            T0 + 16 * 60_000,
            &with_key(),
        )
        .unwrap();
        assert_eq!(r.archive.unwrap().claim, Some(Claim::Done));
    }

    #[test]
    fn archive_failure_does_not_affect_ingest_or_forecast() {
        let mut st = MemStore::default();
        let t = Fake { down: vec!["soso"] };
        let r = tick(
            &mut st,
            &t,
            &mut Unavailable,
            &mut |_| {},
            T0 + 30_000,
            &with_key(),
        )
        .unwrap();
        assert_eq!(r.ingest.status, Some(RunStatus::Succeeded));
        assert_eq!(st.predictions.len(), 15);
        let a = r.archive.unwrap();
        assert_eq!(a.status, Some(RunStatus::Failed));
        assert_eq!(
            st.system
                .iter()
                .filter(|s| s.0 == "archive_dataset_failed")
                .count(),
            13
        );
        // The next tick of the same day retries (attempt 2).
        let t = Fake { down: vec![] };
        let r = tick(
            &mut st,
            &t,
            &mut Unavailable,
            &mut |_| {},
            T0 + 16 * 60_000,
            &with_key(),
        )
        .unwrap();
        assert_eq!(r.archive.unwrap().claim, Some(Claim::Retried));
        assert_eq!(st.observations.len(), 31);
    }

    #[test]
    fn archive_without_key_is_recorded_as_skipped_once() {
        let mut st = MemStore::default();
        let t = Fake { down: vec![] };
        let r = run(&mut st, &t, T0 + 30_000);
        let a = r.archive.unwrap();
        assert!(a.skipped_not_configured);
        let day = slot_start(JobKind::ArchiveSosovalueDaily, T0);
        let run_ = &st.runs[&format!("archive_sosovalue_daily:{day}")];
        assert_eq!(
            (run_.status, run_.error.as_deref()),
            ("skipped", Some(ARCHIVE_NOT_CONFIGURED))
        );
        let r = run(&mut st, &t, T0 + 16 * 60_000);
        assert!(!r.archive.unwrap().skipped_not_configured);
    }

    #[test]
    fn archive_waits_for_its_time_of_day() {
        let mut st = MemStore::default();
        let day = slot_start(JobKind::ArchiveSosovalueDaily, T0);
        let r = tick(
            &mut st,
            &Fake { down: vec![] },
            &mut Unavailable,
            &mut |_| {},
            day + 3_600_000 + 30_000,
            &with_key(),
        )
        .unwrap();
        assert!(r.archive.is_none());
    }

    #[test]
    fn config_debug_does_not_print_the_key() {
        let d = format!("{:?}", with_key());
        assert!(!d.contains("test-key") && d.contains("<set>"));
    }
}
