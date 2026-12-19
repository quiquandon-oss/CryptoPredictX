//! `cpx-forecast <ledger-root> [asset]`
//!
//! 1. Resolve stored forecasts whose exact target bar is now in the ledger.
//! 2. Issue baseline forecasts for the latest hourly origin.
//!
//! Forecast and outcome records are versioned, sealed and idempotent. Forecasts
//! are written before outcomes; outcome records reference the exact forecast ID.

use cpx_core::{EpochMs, INTERVAL_15M_MS as I};
use cpx_ledger::baseline::{self, Series, CLASSES, HORIZONS, HOUR, PROTOCOL};
use cpx_ledger::records::{snapshot_hash, ForecastRecordV1, OutcomeRecordV1};
use cpx_ledger::{append_jsonl_idempotent, iso_utc, log_event, read_jsonl, Ledger, Row};
use serde_json::{json, Value};
use std::collections::HashSet;
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};

const SOURCE: &str = "hyperliquid-perp";
const MAX_LAG: EpochMs = 45 * 60_000;
/// After this, a missing target bar is recorded as UNRESOLVED.
const UNRESOLVED_AFTER: EpochMs = 24 * HOUR;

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

fn snapshot_ref(asset: &str, origin: EpochMs, created_at: &str) -> String {
    format!(
        "candles/{SOURCE}/{asset}/15m/*.csv#close_time_ms<={origin};first_seen_utc<={created_at}"
    )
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
    let mut bars = Vec::with_capacity(rows.len());
    for r in rows.values() {
        let c: f64 = r
            .close
            .parse()
            .map_err(|_| format!("bad close {:?}", r.close))?;
        bars.push((r.open_time, c));
    }
    let s = Series::new(bars);

    let fdir = root.join("forecasts").join(&asset);
    let odir = root.join("outcomes").join(&asset);
    let forecasts = read_jsonl(&fdir)?;
    let outcomes_existing = read_jsonl(&odir)?;
    let resolved: HashSet<_> = outcomes_existing
        .iter()
        .filter_map(outcome_forecast_id)
        .collect();

    // 1. Resolve outcomes. Each outcome is linked to the exact forecast record.
    let mut outcomes: Vec<(EpochMs, Value)> = Vec::new();
    for f in &forecasts {
        let forecast_id = forecast_record_id(f).ok_or("forecast record without identity")?;
        if resolved.contains(&forecast_id) {
            continue;
        }
        let k = key(f).ok_or("forecast record without key")?;
        let origin = k.0;
        let n = f["n_bars"].as_i64().ok_or("forecast without n_bars")?;
        let target = origin + n * I;
        let (snapshot_ref, snapshot_sha256) = outcome_snapshot(&rows, origin, target, &asset);

        let mut rec = match (s.close_at(origin), s.close_at(target)) {
            (Some(c0), Some(c1)) => {
                let r = (c1 / c0).ln();
                let band = f["band"].as_f64().ok_or("forecast without band")?;
                let c = baseline::label(r, band);
                let p: Vec<f64> = f["probs"]
                    .as_array()
                    .ok_or("forecast without probs")?
                    .iter()
                    .filter_map(Value::as_f64)
                    .collect();
                let probs: [f64; 3] = p.try_into().map_err(|_| "probs must have 3 values")?;
                let (log_loss, brier) = baseline::scores(probs, c);
                OutcomeRecordV1 {
                    schema_version: 0,
                    record_type: String::new(),
                    record_id: String::new(),
                    record_hash: String::new(),
                    forecast_record_id: forecast_id,
                    origin_ms: origin,
                    horizon: k.1,
                    model: k.2,
                    target_utc: iso_utc(target),
                    resolved_at: at.clone(),
                    resolved_at_ms: now,
                    protocol: f["protocol"].as_str().unwrap_or(PROTOCOL).to_string(),
                    status: "RESOLVED".into(),
                    outcome_source_id: SOURCE.into(),
                    outcome_snapshot_ref: snapshot_ref,
                    outcome_snapshot_sha256: snapshot_sha256,
                    log_return: Some(r),
                    label: Some(CLASSES[c].into()),
                    log_loss: Some(log_loss),
                    brier: Some(brier),
                    reason: None,
                }
            }
            _ if now > target + UNRESOLVED_AFTER => OutcomeRecordV1 {
                schema_version: 0,
                record_type: String::new(),
                record_id: String::new(),
                record_hash: String::new(),
                forecast_record_id: forecast_id,
                origin_ms: origin,
                horizon: k.1,
                model: k.2,
                target_utc: iso_utc(target),
                resolved_at: at.clone(),
                resolved_at_ms: now,
                protocol: f["protocol"].as_str().unwrap_or(PROTOCOL).to_string(),
                status: "UNRESOLVED".into(),
                outcome_source_id: SOURCE.into(),
                outcome_snapshot_ref: snapshot_ref,
                outcome_snapshot_sha256: snapshot_sha256,
                log_return: None,
                label: None,
                log_loss: None,
                brier: None,
                reason: Some("origin or target bar missing".into()),
            },
            _ => continue,
        };
        rec.seal()?;
        outcomes.push((
            origin,
            serde_json::to_value(rec).map_err(|e| e.to_string())?,
        ));
    }
    let n_out = outcomes.len();
    for (origin, rec) in outcomes {
        append_jsonl_idempotent(&odir, origin, &[rec])?;
    }

    // 2. New baseline forecasts for the latest hourly origin.
    let origin = now - now.rem_euclid(HOUR);
    let done: HashSet<_> = forecasts.iter().filter_map(key).collect();
    let mut new = Vec::new();
    if now - origin > MAX_LAG {
        log_event(
            &root,
            now,
            json!({"at": at, "type": "forecast_skipped", "asset": asset,
                   "origin": iso_utc(origin), "reason": "run started too late"}),
        )?;
    } else if s.close_at(origin).is_none() {
        log_event(
            &root,
            now,
            json!({"at": at, "type": "forecast_skipped", "asset": asset,
                   "origin": iso_utc(origin), "reason": "origin bar not in ledger",
                   "last_bar_end": s.last_end().map(iso_utc)}),
        )?;
    } else {
        let snapshot_rows: Vec<String> = rows
            .values()
            .filter(|r| r.open_time + I <= origin)
            .map(Row::to_csv)
            .collect();
        let snapshot_sha256 = snapshot_hash(snapshot_rows.iter().map(String::as_str));
        let snapshot_reference = snapshot_ref(&asset, origin, &at);
        let run_id = std::env::var("GITHUB_RUN_ID").ok();
        let commit_sha = std::env::var("GITHUB_SHA").ok();

        for (h, n) in HORIZONS {
            match baseline::forecast(&s, origin, h, n) {
                Ok(fs) => {
                    for f in fs {
                        if done.contains(&(origin, h.to_string(), f.model.to_string())) {
                            continue;
                        }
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
                            information_cutoff_ms: origin,
                            target_utc: iso_utc(origin + n * I),
                            created_at: at.clone(),
                            created_at_ms: now,
                            model: f.model.into(),
                            model_version: format!("baseline-v1-{PROTOCOL}"),
                            feature_set_version: "none-baseline".into(),
                            protocol: PROTOCOL.into(),
                            input_snapshot_ref: snapshot_reference.clone(),
                            input_snapshot_sha256: snapshot_sha256.clone(),
                            run_id: run_id.clone(),
                            workflow_commit_sha: commit_sha.clone(),
                            classes: CLASSES.map(str::to_string).to_vec(),
                            probs: f.probs,
                            k: f.k,
                            sigma: f.sigma,
                            band: f.band,
                            n_train: f.n_train,
                        };
                        record.seal()?;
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
        "{asset}: origin={} forecasts_written={} outcomes_written={n_out}",
        iso_utc(origin),
        forecasts_written
    );
    Ok(())
}
