//! `cpx-forecast <ledger-root> [asset]`
//!
//! 1. Resolve stored forecasts whose exact target bar is now in the ledger.
//! 2. Issue baseline forecasts for the latest hourly origin.
//!
//! Forecast and outcome records are versioned, sealed and idempotent. Forecasts
//! are written before outcomes; outcome records reference the exact forecast ID.

use cpx_core::technical_features::{
    compute_point_in_time, FeatureRequest, MarketBar, TechnicalFeatureSnapshot,
    TECHNICAL_FEATURE_SET_VERSION,
};
use cpx_core::{EpochMs, INTERVAL_15M_MS as I};
use cpx_ledger::baseline::{self, Series, CLASSES, HORIZONS, HOUR, PROTOCOL};
use cpx_ledger::records::{snapshot_hash, FeatureRecordV1, ForecastRecordV1, OutcomeRecordV1};
use cpx_ledger::{
    append_jsonl_idempotent, iso_utc, log_event, parse_iso_utc, read_jsonl, Ledger, Row,
};
use serde_json::{json, Value};
use std::collections::{BTreeMap, HashSet};
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};

const SOURCE: &str = "hyperliquid-perp";
const MAX_LAG: EpochMs = 45 * 60_000;
/// After this, a missing target bar is recorded as UNRESOLVED.
const UNRESOLVED_AFTER: EpochMs = 24 * HOUR;

type ForecastRevisionKey = (EpochMs, String, String);

fn main() {
    if let Err(e) = run() {
        eprintln!("cpx-forecast: {e}");
        std::process::exit(1);
    }
}

fn key(v: &Value) -> Option<(i64, String, String)> {
    Some((
        v["origin_ms"].as_i64()?,
        v["horizon"].as_str()?.to_string(),
        v["model"].as_str()?.to_string(),
    ))
}

fn legacy_id(k: &(i64, String, String)) -> String {
    format!("legacy:{}:{}:{}", k.0, k.1, k.2)
}

fn forecast_record_id(v: &Value) -> Option<String> {
    v["record_id"]
        .as_str()
        .map(str::to_string)
        .or_else(|| key(v).map(|k| legacy_id(&k)))
}

fn outcome_forecast_id(v: &Value) -> Option<String> {
    v["forecast_record_id"]
        .as_str()
        .map(str::to_string)
        .or_else(|| key(v).map(|k| legacy_id(&k)))
}

fn outcome_is_unchanged(
    previous: Option<&(String, String, String)>,
    expected_status: &str,
    snapshot_sha256: &str,
) -> bool {
    previous.is_some_and(|(id, hash, status)| {
        status == expected_status && (hash == snapshot_sha256 || id.starts_with("legacy-outcome:"))
    })
}

fn has_forecast_for_key(latest: &HashSet<ForecastRevisionKey>, key: &ForecastRevisionKey) -> bool {
    latest.contains(key)
}

fn snapshot_ref(asset: &str, origin: EpochMs, cutoff_utc: &str) -> String {
    format!(
        "candles/{SOURCE}/{asset}/15m/*.csv#close_time_ms<={origin};first_seen_utc<={cutoff_utc}"
    )
}

fn row_to_market_bar(row: &Row) -> Result<MarketBar, String> {
    let parse = |field: &str, value: &str| {
        value
            .parse::<f64>()
            .map_err(|_| format!("invalid {field} value {value:?}"))
    };
    Ok(MarketBar {
        open_time_ms: row.open_time,
        first_seen_ms: parse_iso_utc(&row.first_seen_utc)?,
        open: parse("open", &row.open)?,
        high: parse("high", &row.high)?,
        low: parse("low", &row.low)?,
        close: parse("close", &row.close)?,
        volume: parse("volume", &row.volume)?,
    })
}

struct FeatureRecordContext<'a> {
    asset: &'a str,
    input_snapshot_ref: String,
    input_snapshot_sha256: String,
    created_at: &'a str,
    created_at_ms: EpochMs,
    run_id: Option<String>,
    workflow_commit_sha: Option<String>,
    supersedes_record_id: Option<String>,
}

fn feature_record(
    snapshot: &TechnicalFeatureSnapshot,
    context: FeatureRecordContext<'_>,
) -> Result<FeatureRecordV1, String> {
    let mut record = FeatureRecordV1 {
        schema_version: 0,
        record_type: String::new(),
        record_id: String::new(),
        record_hash: String::new(),
        asset: context.asset.into(),
        source_id: SOURCE.into(),
        instrument_id: context.asset.into(),
        interval_ms: I,
        origin_ms: snapshot.origin_ms,
        information_cutoff_ms: snapshot.information_cutoff_ms,
        created_at: context.created_at.into(),
        created_at_ms: context.created_at_ms,
        run_id: context.run_id,
        workflow_commit_sha: context.workflow_commit_sha,
        feature_set_version: snapshot.feature_set_version.clone(),
        input_snapshot_ref: context.input_snapshot_ref,
        input_snapshot_sha256: context.input_snapshot_sha256,
        input_bar_count: snapshot.input_bar_count,
        excluded_unfinished_bars: snapshot.excluded_unfinished_bars,
        excluded_late_bars: snapshot.excluded_late_bars,
        input_first_open_time_ms: snapshot.input_first_open_time_ms,
        last_bar_open_time_ms: snapshot.last_bar_open_time_ms,
        last_bar_close_time_ms: snapshot.last_bar_close_time_ms,
        max_first_seen_ms: snapshot.max_first_seen_ms,
        features: snapshot.features.clone(),
        quality_status: snapshot.quality_status.clone(),
        quality_reason: snapshot.quality_reason.clone(),
        missing_features: snapshot.missing_features.clone(),
        regime_version: snapshot.regime_version.clone(),
        regime_calibration_status: snapshot.regime_calibration_status.clone(),
        trend_probabilities: snapshot.trend_probabilities,
        volatility_probabilities: snapshot.volatility_probabilities,
        transition_score: snapshot.transition_score,
        supersedes_record_id: context.supersedes_record_id,
    };
    record.seal()?;
    Ok(record)
}

fn outcome_snapshot(
    rows: &std::collections::BTreeMap<EpochMs, Row>,
    origin: EpochMs,
    target: EpochMs,
    asset: &str,
) -> (String, String) {
    let origin_open = origin - I;
    let target_open = target - I;
    let lines: Vec<String> = [origin_open, target_open]
        .iter()
        .filter_map(|t| rows.get(t))
        .map(Row::to_csv)
        .collect();
    let hash = snapshot_hash(lines.iter().map(String::as_str));
    let reference =
        format!("candles/{SOURCE}/{asset}/15m#open_time_ms={origin_open},{target_open}");
    (reference, hash)
}

fn run() -> Result<(), String> {
    let mut args = std::env::args().skip(1);
    let root = PathBuf::from(
        args.next()
            .ok_or("usage: cpx-forecast <ledger-root> [asset]")?,
    );
    let asset = args.next().unwrap_or_else(|| "BTC".into());
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|e| e.to_string())?
        .as_millis() as EpochMs;
    run_at(root, asset, now)
}

/// One hourly run at a given time. `main` passes the clock; the tests pass a fixed time.
fn run_at(root: PathBuf, asset: String, now: EpochMs) -> Result<(), String> {
    let at = iso_utc(now);

    let rows = Ledger::new(&root, SOURCE, &asset).load()?;
    let mut all_bars = Vec::with_capacity(rows.len());
    let mut market_bars = Vec::with_capacity(rows.len());
    for row in rows.values() {
        let close: f64 = row
            .close
            .parse()
            .map_err(|_| format!("bad close {:?}", row.close))?;
        all_bars.push((row.open_time, close));
        market_bars.push(row_to_market_bar(row)?);
    }
    let all_series = Series::new(all_bars);

    let fdir = root.join("forecasts").join(&asset);
    let odir = root.join("outcomes").join(&asset);
    let forecasts = read_jsonl(&fdir)?;
    let outcomes_existing = read_jsonl(&odir)?;
    let mut latest_outcomes: std::collections::HashMap<String, (String, String, String)> =
        std::collections::HashMap::new();
    for outcome in &outcomes_existing {
        if let Some(forecast_id) = outcome_forecast_id(outcome) {
            let outcome_id = outcome["record_id"]
                .as_str()
                .map(str::to_string)
                .unwrap_or_else(|| {
                    key(outcome)
                        .map(|k| format!("legacy-outcome:{}:{}:{}", k.0, k.1, k.2))
                        .unwrap_or_else(|| "legacy-outcome:unknown".into())
                });
            let snapshot_sha = outcome["outcome_snapshot_sha256"]
                .as_str()
                .unwrap_or("")
                .to_string();
            let status = outcome["status"].as_str().unwrap_or("").to_string();
            // JSONL is append ordered within the forecast-origin month. The
            // last record for a forecast is its current immutable outcome.
            latest_outcomes.insert(forecast_id, (outcome_id, snapshot_sha, status));
        }
    }

    // 1. Resolve outcomes. A changed target snapshot appends a superseding
    // record; an unchanged unresolved record is an idempotent no-op.
    let mut outcomes: Vec<(EpochMs, Value)> = Vec::new();
    let mut visited = HashSet::new();
    for forecast in &forecasts {
        let forecast_id = forecast_record_id(forecast).ok_or("forecast record without identity")?;
        if !visited.insert(forecast_id.clone()) {
            continue;
        }
        let k = key(forecast).ok_or("forecast record without key")?;
        let origin = k.0;
        let n = forecast["n_bars"]
            .as_i64()
            .ok_or("forecast without n_bars")?;
        let target = origin + n * I;
        let (snapshot_ref, snapshot_sha256) = outcome_snapshot(&rows, origin, target, &asset);
        let previous = latest_outcomes.get(&forecast_id).cloned();

        let mut record = match (all_series.close_at(origin), all_series.close_at(target)) {
            (Some(c0), Some(c1)) => {
                if outcome_is_unchanged(previous.as_ref(), "RESOLVED", &snapshot_sha256) {
                    continue;
                }
                let realized = (c1 / c0).ln();
                let band = forecast["band"].as_f64().ok_or("forecast without band")?;
                let class = baseline::label(realized, band);
                let p: Vec<f64> = forecast["probs"]
                    .as_array()
                    .ok_or("forecast without probs")?
                    .iter()
                    .filter_map(Value::as_f64)
                    .collect();
                let probs: [f64; 3] = p.try_into().map_err(|_| "probs must have 3 values")?;
                let (log_loss, brier) = baseline::scores(probs, class);
                OutcomeRecordV1 {
                    schema_version: 0,
                    record_type: String::new(),
                    record_id: String::new(),
                    record_hash: String::new(),
                    forecast_record_id: forecast_id,
                    supersedes_record_id: previous.map(|p| p.0),
                    origin_ms: origin,
                    horizon: k.1,
                    model: k.2,
                    target_utc: iso_utc(target),
                    resolved_at: at.clone(),
                    resolved_at_ms: now,
                    created_at: at.clone(),
                    created_at_ms: now,
                    protocol: forecast["protocol"]
                        .as_str()
                        .unwrap_or(PROTOCOL)
                        .to_string(),
                    status: "RESOLVED".into(),
                    outcome_source_id: SOURCE.into(),
                    outcome_snapshot_ref: snapshot_ref,
                    outcome_snapshot_sha256: snapshot_sha256,
                    log_return: Some(realized),
                    label: Some(CLASSES[class].into()),
                    log_loss: Some(log_loss),
                    brier: Some(brier),
                    reason: None,
                }
            }
            _ if now > target + UNRESOLVED_AFTER => {
                if outcome_is_unchanged(previous.as_ref(), "UNRESOLVED", &snapshot_sha256) {
                    continue;
                }
                let unresolved_at = target + UNRESOLVED_AFTER;
                OutcomeRecordV1 {
                    schema_version: 0,
                    record_type: String::new(),
                    record_id: String::new(),
                    record_hash: String::new(),
                    forecast_record_id: forecast_id,
                    supersedes_record_id: previous.map(|p| p.0),
                    origin_ms: origin,
                    horizon: k.1,
                    model: k.2,
                    target_utc: iso_utc(target),
                    resolved_at: iso_utc(unresolved_at),
                    resolved_at_ms: unresolved_at,
                    created_at: at.clone(),
                    created_at_ms: now,
                    protocol: forecast["protocol"]
                        .as_str()
                        .unwrap_or(PROTOCOL)
                        .to_string(),
                    status: "UNRESOLVED".into(),
                    outcome_source_id: SOURCE.into(),
                    outcome_snapshot_ref: snapshot_ref,
                    outcome_snapshot_sha256: snapshot_sha256,
                    log_return: None,
                    label: None,
                    log_loss: None,
                    brier: None,
                    reason: Some("origin or target bar missing".into()),
                }
            }
            _ => continue,
        };
        record.seal()?;
        outcomes.push((
            origin,
            serde_json::to_value(record).map_err(|e| e.to_string())?,
        ));
    }
    let mut outcomes_written = 0usize;
    for (origin, record) in outcomes {
        outcomes_written += append_jsonl_idempotent(&odir, origin, &[record])?;
    }

    // 2. New baseline forecasts and a point-in-time technical feature snapshot.
    let origin = now - now.rem_euclid(HOUR);
    let cutoff_utc = iso_utc(now);
    let origin_utc = iso_utc(origin);
    let mut forecast_rows = BTreeMap::new();
    for (open_time, row) in &rows {
        let first_seen_ms = parse_iso_utc(&row.first_seen_utc)?;
        if *open_time + I <= origin && first_seen_ms <= now {
            forecast_rows.insert(*open_time, row.clone());
        }
    }
    let forecast_bars: Vec<(EpochMs, f64)> = forecast_rows
        .values()
        .map(|row| {
            row.close
                .parse::<f64>()
                .map(|close| (row.open_time, close))
                .map_err(|_| format!("bad close {:?}", row.close))
        })
        .collect::<Result<_, _>>()?;
    let forecast_series = Series::new(forecast_bars);
    let done_ids: HashSet<String> = forecasts
        .iter()
        .filter_map(|f| f["record_id"].as_str().map(str::to_string))
        .collect();
    let latest_forecasts: HashSet<ForecastRevisionKey> = forecasts.iter().filter_map(key).collect();
    let mut new = Vec::new();
    if now - origin > MAX_LAG {
        log_event(
            &root,
            now,
            json!({"at": at, "type": "forecast_skipped", "asset": asset,
                   "origin": iso_utc(origin), "reason": "run started too late"}),
        )?;
    } else if forecast_series.close_at(origin).is_none() {
        log_event(
            &root,
            now,
            json!({"at": at, "type": "forecast_skipped", "asset": asset,
                   "origin": iso_utc(origin), "reason": "origin bar not in ledger",
                   "last_bar_end": all_series.last_end().map(iso_utc)}),
        )?;
    } else {
        let snapshot_rows: Vec<String> = forecast_rows.values().map(Row::to_csv).collect();
        let snapshot_sha256 = snapshot_hash(snapshot_rows.iter().map(String::as_str));
        let snapshot_reference = snapshot_ref(&asset, origin, &cutoff_utc);
        let run_id = std::env::var("GITHUB_RUN_ID").ok();
        let commit_sha = std::env::var("GITHUB_SHA").ok();
        let feature_request = FeatureRequest {
            asset: &asset,
            interval_ms: I,
            origin_ms: origin,
            information_cutoff_ms: now,
            now_ms: now,
            max_staleness_ms: MAX_LAG,
            bars: &market_bars,
            benchmark_bars: None,
            peers: &[],
        };
        // Baselines never depend on features: a feature error is logged and the
        // forecasts are issued without a feature link. No snapshot is written for
        // an origin that already has forecasts (it would be referenced by none).
        let origin_already_forecast = read_jsonl(&root.join("forecasts").join(&asset))?
            .iter()
            .any(|r| r["origin_ms"].as_i64() == Some(origin));
        let feature_link: Option<(TechnicalFeatureSnapshot, String, String, String)> =
            if origin_already_forecast {
                None
            } else {
                let built = (|| -> Result<_, String> {
                    let feature_snapshot =
                        compute_point_in_time(&feature_request).map_err(|e| e.to_string())?;
                    let feature_dir = root.join("features").join(&asset);
                    let existing_features = read_jsonl(&feature_dir)?;
                    let previous_feature = existing_features
                        .iter()
                        .rev()
                        .find(|record| record["origin_ms"].as_i64() == Some(origin));
                    let (feature_record_id, feature_record_hash) =
                        if previous_feature.is_some_and(|record| {
                            record["feature_set_version"] == TECHNICAL_FEATURE_SET_VERSION
                                && record["regime_version"] == feature_snapshot.regime_version
                                && record["input_snapshot_sha256"].as_str()
                                    == Some(snapshot_sha256.as_str())
                        }) {
                            let previous = previous_feature.unwrap();
                            (
                                previous["record_id"]
                                    .as_str()
                                    .ok_or("existing feature record missing record_id")?
                                    .to_string(),
                                previous["record_hash"]
                                    .as_str()
                                    .ok_or("existing feature record missing record_hash")?
                                    .to_string(),
                            )
                        } else {
                            let supersedes = previous_feature
                                .and_then(|record| record["record_id"].as_str())
                                .map(str::to_string);
                            let record = feature_record(
                                &feature_snapshot,
                                FeatureRecordContext {
                                    asset: &asset,
                                    input_snapshot_ref: snapshot_reference.clone(),
                                    input_snapshot_sha256: snapshot_sha256.clone(),
                                    created_at: &at,
                                    created_at_ms: now,
                                    run_id: run_id.clone(),
                                    workflow_commit_sha: commit_sha.clone(),
                                    supersedes_record_id: supersedes,
                                },
                            )?;
                            let record_id = record.record_id.clone();
                            let record_hash = record.record_hash.clone();
                            let value = serde_json::to_value(record).map_err(|e| e.to_string())?;
                            append_jsonl_idempotent(&feature_dir, origin, &[value])?;
                            (record_id, record_hash)
                        };
                    let feature_snapshot_ref = format!(
                        "features/{asset}/{}.jsonl#record_id={feature_record_id}",
                        &origin_utc[..7]
                    );
                    Ok((
                        feature_snapshot,
                        feature_snapshot_ref,
                        feature_record_id,
                        feature_record_hash,
                    ))
                })();
                match built {
                    Ok(link) => Some(link),
                    Err(e) => {
                        log_event(
                            &root,
                            now,
                            json!({"at": at, "type": "feature_snapshot_failed", "asset": asset,
                                   "origin": iso_utc(origin), "error": e}),
                        )?;
                        None
                    }
                }
            };
        let fsnap = feature_link.as_ref().map(|l| &l.0);
        for (h, n) in HORIZONS {
            match baseline::forecast(&forecast_series, origin, h, n) {
                Ok(fs) => {
                    for f in fs {
                        let mut record = ForecastRecordV1 {
                            schema_version: 0,
                            record_type: String::new(),
                            record_id: String::new(),
                            record_hash: String::new(),
                            asset: asset.clone(),
                            source: SOURCE.into(),
                            instrument_id: asset.clone(),
                            interval_ms: I,
                            horizon: h.into(),
                            n_bars: n,
                            origin_ms: origin,
                            information_cutoff_ms: now,
                            target_utc: iso_utc(origin + n * I),
                            created_at: at.clone(),
                            created_at_ms: now,
                            model: f.model.into(),
                            model_version: format!("baseline-v1-{PROTOCOL}"),
                            model_revision: None,
                            model_artifact_sha256: None,
                            model_runtime_version: None,
                            model_config_sha256: None,
                            supersedes_record_id: None,
                            feature_set_version: "none-baseline".into(),
                            protocol: PROTOCOL.into(),
                            input_snapshot_ref: snapshot_reference.clone(),
                            input_snapshot_sha256: snapshot_sha256.clone(),
                            feature_snapshot_ref: feature_link.as_ref().map(|l| l.1.clone()),
                            feature_snapshot_record_id: feature_link.as_ref().map(|l| l.2.clone()),
                            feature_snapshot_sha256: feature_link.as_ref().map(|l| l.3.clone()),
                            regime_version: fsnap.map(|f| f.regime_version.clone()),
                            regime_calibration_status: fsnap
                                .map(|f| f.regime_calibration_status.clone()),
                            feature_quality_status: fsnap.map(|f| f.quality_status.clone()),
                            feature_quality_reason: fsnap.and_then(|f| f.quality_reason.clone()),
                            trend_regime_probabilities: fsnap
                                .filter(|f| f.quality_status == "ACCEPTED")
                                .and_then(|f| f.trend_probabilities),
                            volatility_regime_probabilities: fsnap
                                .filter(|f| f.quality_status == "ACCEPTED")
                                .and_then(|f| f.volatility_probabilities),
                            transition_score: fsnap
                                .filter(|f| f.quality_status == "ACCEPTED")
                                .and_then(|f| f.transition_score),
                            run_id: run_id.clone(),
                            workflow_commit_sha: commit_sha.clone(),
                            classes: CLASSES.map(str::to_string).to_vec(),
                            probs: f.probs,
                            k: f.k,
                            sigma: f.sigma,
                            band: f.band,
                            n_train: f.n_train,
                        };
                        let forecast_key = (origin, h.to_string(), f.model.to_string());
                        // A forecast is immutable for its (origin, horizon, model) key.
                        // A plain rerun must never create a superseding forecast merely because
                        // the run timestamp, feature snapshot, or workflow metadata changed.
                        // Any future revision path must be an explicit, separately authorised action.
                        if has_forecast_for_key(&latest_forecasts, &forecast_key) {
                            continue;
                        }
                        record.seal()?;
                        if done_ids.contains(&record.record_id) {
                            continue;
                        }
                        new.push(serde_json::to_value(record).map_err(|e| e.to_string())?);
                    }
                }
                Err(e) => log_event(
                    &root,
                    now,
                    json!({"at": at, "type": "no_prediction", "asset": asset,
                           "origin": iso_utc(origin), "horizon": h,
                           "reason": format!("{e:?}")}),
                )?,
            }
        }
    }
    let forecasts_written = append_jsonl_idempotent(&fdir, origin, &new)?;
    println!(
        "{asset}: origin={} forecasts_written={} outcomes_written={outcomes_written}",
        iso_utc(origin),
        forecasts_written
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn existing_forecast_key_is_noop_even_when_feature_snapshot_changes() {
        let key = (1_800_000_000_000, "1h".to_string(), "B0".to_string());
        let latest = HashSet::from([key.clone()]);

        // A later rerun may produce a different feature snapshot hash, but it is
        // not permission to append a second forecast for the same key.
        assert!(has_forecast_for_key(&latest, &key));
        assert!(!has_forecast_for_key(
            &latest,
            &(key.0, "24h".to_string(), key.2.clone())
        ));
    }

    #[test]
    fn legacy_resolved_outcome_is_not_written_again_without_snapshot_hash() {
        let legacy = (
            "legacy-outcome:1797660000000:1h:B0-always-neutral".to_string(),
            String::new(),
            "RESOLVED".to_string(),
        );
        assert!(outcome_is_unchanged(
            Some(&legacy),
            "RESOLVED",
            "new-snapshot-hash"
        ));
        assert!(!outcome_is_unchanged(
            Some(&legacy),
            "UNRESOLVED",
            "new-snapshot-hash"
        ));
    }

    #[test]
    fn sealed_outcome_is_idempotent_only_for_same_snapshot() {
        let sealed = (
            "record-id".to_string(),
            "snapshot-hash".to_string(),
            "RESOLVED".to_string(),
        );
        assert!(outcome_is_unchanged(
            Some(&sealed),
            "RESOLVED",
            "snapshot-hash"
        ));
        assert!(!outcome_is_unchanged(
            Some(&sealed),
            "RESOLVED",
            "changed-snapshot-hash"
        ));
    }

    // ---- a missed hourly run (release gate check 3) ----
    fn at(utc: &str) -> EpochMs {
        parse_iso_utc(utc).unwrap()
    }

    fn price(open_time: EpochMs) -> f64 {
        let x = (open_time / I) as f64;
        40_000.0 + 900.0 * (x / 37.0).sin() + 350.0 * (x / 5.3).cos() + 120.0 * (x * 1.7).sin()
    }

    /// What one collect run adds: every closed bar that is not stored yet, first seen now.
    fn collect(root: &std::path::Path, from: EpochMs, now: EpochMs) {
        let ledger = Ledger::new(root, SOURCE, "BTC");
        let start = ledger
            .load()
            .unwrap()
            .keys()
            .next_back()
            .map_or(from, |last| last + I);
        let rows: Vec<Row> = (0..)
            .map(|i| start + i * I)
            .take_while(|open| open + I <= now)
            .map(|open| {
                let c = price(open);
                Row {
                    open_time: open,
                    open: format!("{c:.1}"),
                    high: format!("{:.1}", c + 5.0),
                    low: format!("{:.1}", c - 5.0),
                    close: format!("{c:.1}"),
                    volume: "10".into(),
                    trades: "10".into(),
                    first_seen_utc: iso_utc(now),
                }
            })
            .collect();
        ledger.append(&rows).unwrap();
    }

    struct Hourly(PathBuf);

    impl Hourly {
        fn new(name: &str) -> Self {
            let root =
                std::env::temp_dir().join(format!("cpx-missed-{name}-{}", std::process::id()));
            let _ = std::fs::remove_dir_all(&root);
            Self(root)
        }
        fn run(&self, utc: &str) {
            let now = at(utc);
            collect(&self.0, at("2026-11-10T00:00:00Z"), now);
            run_at(self.0.clone(), "BTC".into(), now).unwrap();
        }
        fn read(&self, dir: &str) -> Vec<Value> {
            read_jsonl(&self.0.join(dir)).unwrap()
        }
        fn origins(&self) -> Vec<String> {
            let set: std::collections::BTreeSet<EpochMs> = self
                .read("forecasts/BTC")
                .iter()
                .map(|f| key(f).unwrap().0)
                .collect();
            set.into_iter().map(iso_utc).collect()
        }
        fn no_doubles(&self) {
            for dir in ["forecasts/BTC", "outcomes/BTC"] {
                let rows = self.read(dir);
                let keys: HashSet<_> = rows.iter().map(|r| key(r).unwrap()).collect();
                assert_eq!(keys.len(), rows.len(), "double record in {dir}");
            }
            for f in self.read("forecasts/BTC") {
                let delay = f["created_at_ms"].as_i64().unwrap() - f["origin_ms"].as_i64().unwrap();
                assert!(
                    (0..=MAX_LAG).contains(&delay),
                    "a forecast was written after the fact"
                );
            }
        }
    }

    impl Drop for Hourly {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn missed_hours_get_no_late_forecast_and_no_double_record() {
        let h = Hourly::new("gap");
        h.run("2026-12-20T10:08:00Z");
        assert_eq!(h.read("forecasts/BTC").len(), 9);
        // 11:00, 12:00 and 13:00 are missed. The next run is at 14:08.
        h.run("2026-12-20T14:08:00Z");
        assert_eq!(
            h.origins(),
            ["2026-12-20T10:00:00Z", "2026-12-20T14:00:00Z"]
        );
        assert_eq!(h.read("forecasts/BTC").len(), 18);
        h.no_doubles();
        // The 1 h and 4 h forecasts of 10:00 are resolved with the price at their own target time.
        let outcomes = h.read("outcomes/BTC");
        assert_eq!(outcomes.len(), 6);
        let origin = at("2026-12-20T10:00:00Z");
        let close = |t: EpochMs| format!("{:.1}", price(t - I)).parse::<f64>().unwrap();
        for o in &outcomes {
            let hours = if o["horizon"] == "1h" { 1 } else { 4 };
            assert_eq!(o["status"], "RESOLVED");
            assert_eq!(o["target_utc"], iso_utc(origin + hours * HOUR));
            let want = (close(origin + hours * HOUR) / close(origin)).ln();
            assert!((o["log_return"].as_f64().unwrap() - want).abs() < 1e-12);
        }
        // The backup run of the same hour adds nothing.
        h.run("2026-12-20T14:38:00Z");
        assert_eq!(h.read("forecasts/BTC").len(), 18);
        assert_eq!(h.read("outcomes/BTC").len(), 6);
        // The hour after the recovery is normal again.
        h.run("2026-12-20T15:08:00Z");
        assert_eq!(h.origins().len(), 3);
        h.no_doubles();
    }

    #[test]
    fn a_run_that_starts_too_late_resolves_outcomes_but_makes_no_forecast() {
        let h = Hourly::new("late");
        h.run("2026-12-20T10:08:00Z");
        h.run("2026-12-20T14:46:00Z");
        assert_eq!(h.origins(), ["2026-12-20T10:00:00Z"]);
        assert_eq!(h.read("outcomes/BTC").len(), 6);
        assert!(h
            .read("events")
            .iter()
            .any(|e| e["type"] == "forecast_skipped" && e["reason"] == "run started too late"));
        h.no_doubles();
    }

    #[test]
    fn more_than_a_day_without_runs_recovers_when_the_bars_can_still_be_read() {
        let h = Hourly::new("days");
        h.run("2026-12-20T10:08:00Z");
        h.run("2026-12-22T16:08:00Z");
        assert_eq!(
            h.origins(),
            ["2026-12-20T10:00:00Z", "2026-12-22T16:00:00Z"]
        );
        let outcomes = h.read("outcomes/BTC");
        assert_eq!(outcomes.len(), 9);
        assert!(outcomes.iter().all(|o| o["status"] == "RESOLVED"));
        h.no_doubles();
    }

    #[test]
    fn a_target_bar_that_never_arrives_is_unresolved_and_never_guessed() {
        let h = Hourly::new("hole");
        h.run("2026-12-20T10:08:00Z");
        // The provider has no bars from 10:00 to 12:00: the 1 h target price does not exist.
        let now = at("2026-12-21T12:08:00Z");
        let ledger = Ledger::new(&h.0, SOURCE, "BTC");
        let other = Hourly::new("hole-source");
        collect(&other.0, at("2026-11-10T00:00:00Z"), now);
        let hole = at("2026-12-20T10:00:00Z")..at("2026-12-20T12:00:00Z");
        let rows: Vec<Row> = Ledger::new(&other.0, SOURCE, "BTC")
            .load()
            .unwrap()
            .into_values()
            .filter(|r| r.open_time >= hole.end)
            .collect();
        ledger.append(&rows).unwrap();
        run_at(h.0.clone(), "BTC".into(), now).unwrap();
        for o in h.read("outcomes/BTC") {
            let want = if o["horizon"] == "1h" {
                "UNRESOLVED"
            } else {
                "RESOLVED"
            };
            assert_eq!(o["status"], want);
            assert_eq!(o["log_return"].is_null(), want == "UNRESOLVED");
        }
        assert_eq!(h.read("outcomes/BTC").len(), 9);
        h.no_doubles();
    }
}
