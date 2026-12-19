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
use std::collections::{BTreeMap, HashMap, HashSet};
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};

const SOURCE: &str = "hyperliquid-perp";
const MAX_LAG: EpochMs = 45 * 60_000;
/// After this, a missing target bar is recorded as UNRESOLVED.
const UNRESOLVED_AFTER: EpochMs = 24 * HOUR;

type ForecastRevisionKey = (EpochMs, String, String);
#[derive(Clone)]
struct ForecastRevisionState {
    record_id: String,
    input_snapshot_sha256: String,
    feature_snapshot_sha256: String,
    model_version: String,
    feature_set_version: String,
    protocol: String,
    model_revision: Option<String>,
    model_artifact_sha256: Option<String>,
    model_runtime_version: Option<String>,
    model_config_sha256: Option<String>,
    workflow_commit_sha: Option<String>,
}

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
        status == expected_status
            && (hash == snapshot_sha256 || id.starts_with("legacy-outcome:"))
    })
}

fn is_legacy_forecast_revision(record_id: &str) -> bool {
    record_id.starts_with("legacy-forecast:")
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
    let mut latest_forecasts: HashMap<ForecastRevisionKey, ForecastRevisionState> = HashMap::new();
    for forecast in &forecasts {
        let Some(k) = key(forecast) else {
            continue;
        };
        let id = forecast["record_id"]
            .as_str()
            .map(str::to_string)
            .unwrap_or_else(|| format!("legacy-forecast:{}:{}:{}", k.0, k.1, k.2));
        latest_forecasts.insert(
            k,
            ForecastRevisionState {
                record_id: id,
                input_snapshot_sha256: forecast["input_snapshot_sha256"]
                    .as_str()
                    .unwrap_or("")
                    .to_string(),
                feature_snapshot_sha256: forecast["feature_snapshot_sha256"]
                    .as_str()
                    .unwrap_or("")
                    .to_string(),
                model_version: forecast["model_version"]
                    .as_str()
                    .unwrap_or("legacy")
                    .to_string(),
                feature_set_version: forecast["feature_set_version"]
                    .as_str()
                    .unwrap_or("legacy")
                    .to_string(),
                protocol: forecast["protocol"]
                    .as_str()
                    .unwrap_or("legacy")
                    .to_string(),
                model_revision: forecast["model_revision"].as_str().map(str::to_string),
                model_artifact_sha256: forecast["model_artifact_sha256"]
                    .as_str()
                    .map(str::to_string),
                model_runtime_version: forecast["model_runtime_version"]
                    .as_str()
                    .map(str::to_string),
                model_config_sha256: forecast["model_config_sha256"].as_str().map(str::to_string),
                workflow_commit_sha: forecast["workflow_commit_sha"].as_str().map(str::to_string),
            },
        );
    }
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
        let feature_snapshot = compute_point_in_time(&feature_request)?;
        let feature_dir = root.join("features").join(&asset);
        let existing_features = read_jsonl(&feature_dir)?;
        let previous_feature = existing_features
            .iter()
            .rev()
            .find(|record| record["origin_ms"].as_i64() == Some(origin));
        let (feature_record_id, feature_record_hash) = if previous_feature.is_some_and(|record| {
            record["feature_set_version"] == TECHNICAL_FEATURE_SET_VERSION
                && record["regime_version"] == feature_snapshot.regime_version
                && record["information_cutoff_ms"].as_i64() == Some(now)
                && record["workflow_commit_sha"].as_str() == commit_sha.as_deref()
                && record["input_snapshot_sha256"].as_str() == Some(snapshot_sha256.as_str())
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
                            feature_snapshot_ref: Some(feature_snapshot_ref.clone()),
                            feature_snapshot_record_id: Some(feature_record_id.clone()),
                            feature_snapshot_sha256: Some(feature_record_hash.clone()),
                            regime_version: Some(feature_snapshot.regime_version.clone()),
                            regime_calibration_status: Some(
                                feature_snapshot.regime_calibration_status.clone(),
                            ),
                            feature_quality_status: Some(feature_snapshot.quality_status.clone()),
                            feature_quality_reason: feature_snapshot.quality_reason.clone(),
                            trend_regime_probabilities: (feature_snapshot.quality_status
                                == "ACCEPTED")
                                .then_some(feature_snapshot.trend_probabilities)
                                .flatten(),
                            volatility_regime_probabilities: (feature_snapshot.quality_status
                                == "ACCEPTED")
                                .then_some(feature_snapshot.volatility_probabilities)
                                .flatten(),
                            transition_score: (feature_snapshot.quality_status == "ACCEPTED")
                                .then_some(feature_snapshot.transition_score)
                                .flatten(),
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
                        if let Some(previous) = latest_forecasts.get(&forecast_key) {
                            // A legacy forecast has no reproducible snapshot hash. Preserve it as
                            // the original record; do not manufacture a revision on a plain rerun.
                            if is_legacy_forecast_revision(&previous.record_id) {
                                continue;
                            }
                            if previous.input_snapshot_sha256 == record.input_snapshot_sha256
                                && record.feature_snapshot_sha256.as_deref()
                                    == Some(previous.feature_snapshot_sha256.as_str())
                                && previous.model_version == record.model_version
                                && previous.feature_set_version == record.feature_set_version
                                && previous.protocol == record.protocol
                                && previous.model_revision == record.model_revision
                                && previous.model_artifact_sha256 == record.model_artifact_sha256
                                && previous.model_runtime_version == record.model_runtime_version
                                && previous.model_config_sha256 == record.model_config_sha256
                                && previous.workflow_commit_sha == record.workflow_commit_sha
                            {
                                continue;
                            }
                            record.supersedes_record_id = Some(previous.record_id.clone());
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
    fn existing_legacy_forecast_is_not_reissued_on_plain_rerun() {
        assert!(is_legacy_forecast_revision(
            "legacy-forecast:1797685200000:1h:B0-always-neutral"
        ));
        assert!(!is_legacy_forecast_revision("sealed-forecast-record"));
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
}
