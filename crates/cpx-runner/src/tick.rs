//! One scheduler tick: ingest the current 15-minute slot, record missed
//! hourly slots, and write the hourly ledger rows if the slot is on time.

use crate::forecast::{checked, horizon_str, Forecaster, Prediction, HORIZONS};
use crate::ingest::{ingest_instrument, with_retry, InstrumentReport, INTERVAL_S};
use crate::plan::{plan_tick, TickPlan, DEFAULT_FORECAST_GRACE_MS};
use crate::store::{Claim, PredictionRow, RunStatus, Store, StoreError};
use cpx_core::jobs::{idempotency_key, JobKind};
use cpx_core::{EpochMs, INTERVAL_15M_MS as I};
use cpx_ingest::hyperliquid::{self, Market, SOURCE_PERP};
use cpx_ingest::transport::Transport;
use cpx_ingest::universe::{ASSETS, ASSET_NAMES};
use serde_json::json;
use std::time::Duration;

pub const MISSED_REASON: &str = "missed: not backdated";

#[derive(Debug, Clone)]
pub struct Config {
    pub lease_s: i32,
    pub grace_ms: EpochMs,
}

impl Default for Config {
    fn default() -> Self {
        Self {
            lease_s: 600,
            grace_ms: DEFAULT_FORECAST_GRACE_MS,
        }
    }
}

#[derive(Debug, Default)]
pub struct IngestSummary {
    pub claim: Option<Claim>,
    pub status: Option<RunStatus>,
    pub instruments: Vec<(String, String, Result<InstrumentReport, String>)>,
    pub error: Option<String>,
}

#[derive(Debug, Default)]
pub struct ForecastSummary {
    pub claim: Option<Claim>,
    pub forecasts: usize,
    pub no_predictions: usize,
    pub duplicates: usize,
}

#[derive(Debug)]
pub struct TickReport {
    pub plan: TickPlan,
    pub ingest: IngestSummary,
    pub skipped_recorded: usize,
    pub forecast: ForecastSummary,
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
        let claim = store.claim_run(&key, JobKind::ForecastHourly, fs, cfg.lease_s)?;
        forecast.claim = Some(claim);
        if claim.owns() {
            match write_ledger(store, forecaster, fs, &key, &ids, &mut forecast) {
                Ok(()) => store.finish_run(&key, RunStatus::Succeeded, Some(fs), None)?,
                Err(e) => {
                    store.finish_run(&key, RunStatus::Failed, None, Some(&e.to_string()))?;
                    return Err(e);
                }
            }
        }
    }
    Ok(TickReport {
        plan,
        ingest,
        skipped_recorded,
        forecast,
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
    let claim = store.claim_run(&key, JobKind::Ingest15m, slot, cfg.lease_s)?;
    sum.claim = Some(claim);
    if !claim.owns() {
        return Ok(sum);
    }
    let universe = match with_retry(sleep, || hyperliquid::fetch_universe(transport, &ASSETS)) {
        Ok(u) => u,
        Err(e) => {
            let msg = format!("instrument mapping: {e}");
            store.system_event(
                "ingest_mapping_failed",
                &json!({"run_key": key, "error": msg}),
            )?;
            store.finish_run(&key, RunStatus::Failed, None, Some(&msg))?;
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
        store.record_instrument(id, inst, &key)?;
        let r = match ingest_instrument(store, transport, sleep, id, inst, slot, now, &key) {
            Ok(r) => Ok(r),
            Err(crate::ingest::InstrumentError::Store(e)) => {
                store
                    .finish_run(&key, RunStatus::Failed, None, Some(&e.to_string()))
                    .ok();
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
    store.finish_run(&key, status, watermark, err.as_deref())?;
    sum.status = Some(status);
    sum.error = err;
    Ok(sum)
}

fn write_ledger<S: Store, F: Forecaster>(
    store: &mut S,
    forecaster: &mut F,
    fs: EpochMs,
    key: &str,
    ids: &std::collections::HashMap<String, i16>,
    sum: &mut ForecastSummary,
) -> Result<(), StoreError> {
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
            if !store.insert_prediction(&row)? {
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
}
