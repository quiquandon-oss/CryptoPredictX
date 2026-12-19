//! `cpx-forecast <ledger-root> [asset]`
//!
//! 1. Resolve stored forecasts whose target bar is now in the ledger
//!    (append to `outcomes/<asset>/<YYYY-MM>.jsonl`).
//! 2. Issue the baseline forecasts for the latest hourly origin
//!    (append to `forecasts/<asset>/<YYYY-MM>.jsonl`), once per origin.
//!
//! A forecast is written only while its origin is at most `MAX_LAG` old,
//! so every stored forecast was made before any of its outcomes existed.
//! Records are never changed.

use cpx_core::{EpochMs, INTERVAL_15M_MS as I};
use cpx_ledger::baseline::{self, Series, CLASSES, HORIZONS, HOUR, PROTOCOL};
use cpx_ledger::{append_jsonl, iso_utc, log_event, read_jsonl, Ledger};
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
    let resolved: HashSet<_> = read_jsonl(&odir)?.iter().filter_map(key).collect();

    // 1. Outcomes.
    let mut outcomes: Vec<(EpochMs, Value)> = Vec::new();
    for f in &forecasts {
        let k = key(f).ok_or("forecast record without key")?;
        if resolved.contains(&k) {
            continue;
        }
        let origin = k.0;
        let n = f["n_bars"].as_i64().ok_or("forecast without n_bars")?;
        let target = origin + n * I;
        let base = json!({"origin_ms": origin, "origin_utc": iso_utc(origin), "horizon": k.1,
                          "model": k.2, "target_utc": iso_utc(target), "resolved_at": at,
                          "protocol": PROTOCOL});
        let rec = match (s.close_at(origin), s.close_at(target)) {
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
                let mut b = base;
                b["status"] = json!("RESOLVED");
                b["log_return"] = json!(r);
                b["label"] = json!(CLASSES[c]);
                b["log_loss"] = json!(log_loss);
                b["brier"] = json!(brier);
                b
            }
            _ if now > target + UNRESOLVED_AFTER => {
                let mut b = base;
                b["status"] = json!("UNRESOLVED");
                b["reason"] = json!("origin or target bar missing");
                b
            }
            _ => continue,
        };
        outcomes.push((origin, rec));
    }
    let n_out = outcomes.len();
    for (origin, rec) in outcomes {
        append_jsonl(&odir, origin, &[rec])?;
    }

    // 2. New forecasts for the latest hourly origin.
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
        for (h, n) in HORIZONS {
            match baseline::forecast(&s, origin, h, n) {
                Ok(fs) => {
                    for f in fs {
                        if done.contains(&(origin, h.to_string(), f.model.to_string())) {
                            continue;
                        }
                        new.push(json!({
                            "origin_ms": origin, "origin_utc": iso_utc(origin),
                            "data_cutoff_utc": iso_utc(origin), "created_at": at,
                            "asset": asset, "source": SOURCE, "horizon": h, "n_bars": n,
                            "target_utc": iso_utc(origin + n * I),
                            "model": f.model, "classes": CLASSES, "probs": f.probs,
                            "k": f.k, "sigma": f.sigma, "band": f.band, "n_train": f.n_train,
                            "protocol": PROTOCOL
                        }));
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
    append_jsonl(&fdir, origin, &new)?;
    println!(
        "{asset}: origin={} forecasts_written={} outcomes_written={n_out}",
        iso_utc(origin),
        new.len()
    );
    Ok(())
}
