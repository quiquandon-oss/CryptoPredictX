//! Accuracy summary for the phone page: latest forecasts and scores by
//! horizon and model, all time and last 7 days. Pure function, tested.

use crate::baseline::HORIZONS;
use crate::iso_utc;
use cpx_core::EpochMs;
use serde_json::{json, Value};
use std::collections::{BTreeMap, HashSet};

const DAY: EpochMs = 86_400_000;
const REPORT_MODELS: [&str; 8] = [
    "B0-always-neutral",
    "B1-class-prior",
    "B2-persistence",
    "C1-chronos3-tiny",
    "C2-timesfm2.5",
    "C3-chronos+timesfm-equal",
    "E1-etf-flow",
    "S1-raw-sources",
];

fn argmax(p: &[Value]) -> Option<usize> {
    let v: Vec<f64> = p.iter().filter_map(Value::as_f64).collect();
    (v.len() == 3).then(|| (0..3).max_by(|a, b| v[*a].total_cmp(&v[*b])).unwrap())
}

fn class_index(label: &str) -> Option<usize> {
    ["UP", "DOWN", "NEUTRAL"].iter().position(|c| *c == label)
}

fn legacy_key(v: &Value) -> Option<String> {
    Some(format!(
        "legacy:{}:{}:{}",
        v["origin_ms"].as_i64()?,
        v["horizon"].as_str()?,
        v["model"].as_str()?
    ))
}

fn forecast_key(v: &Value) -> Option<String> {
    v["record_id"]
        .as_str()
        .map(str::to_string)
        .or_else(|| legacy_key(v))
}

fn outcome_key(v: &Value) -> Option<String> {
    v["forecast_record_id"]
        .as_str()
        .map(str::to_string)
        .or_else(|| legacy_key(v))
}

fn forecast_group_key(v: &Value) -> Option<String> {
    legacy_key(v)
}

fn latest_forecast_map(forecasts: &[Value]) -> BTreeMap<String, String> {
    let mut latest: BTreeMap<String, (EpochMs, String)> = BTreeMap::new();
    for forecast in forecasts {
        let (Some(group), Some(id)) = (forecast_group_key(forecast), forecast_key(forecast)) else {
            continue;
        };
        let created_at = forecast["created_at_ms"].as_i64().unwrap_or(i64::MIN);
        if latest
            .get(&group)
            .is_none_or(|(previous, _)| created_at >= *previous)
        {
            latest.insert(group, (created_at, id));
        }
    }
    latest
        .into_iter()
        .map(|(group, (_, id))| (group, id))
        .collect()
}

fn forecast_for_outcome<'a>(forecasts: &'a [Value], outcome: &Value) -> Option<&'a Value> {
    outcome["forecast_record_id"]
        .as_str()
        .and_then(|id| forecasts.iter().find(|f| f["record_id"] == id))
        .or_else(|| {
            let key = outcome_key(outcome)?;
            forecasts
                .iter()
                .find(|f| forecast_key(f).as_deref() == Some(key.as_str()))
        })
        .or_else(|| {
            forecasts.iter().find(|f| {
                f["origin_ms"] == outcome["origin_ms"]
                    && f["horizon"] == outcome["horizon"]
                    && f["model"] == outcome["model"]
            })
        })
}

/// Keep only the latest immutable outcome for each exact forecast. A later
/// record may supersede an earlier UNRESOLVED or RESOLVED result.
fn latest_outcomes(outcomes: &[Value]) -> Vec<Value> {
    let mut latest = BTreeMap::new();
    for outcome in outcomes {
        if let Some(key) = outcome_key(outcome) {
            latest.insert(key, outcome.clone());
        }
    }
    latest.into_values().collect()
}

/// Mean scores of latest resolved outcomes with `origin_ms >= since`.
fn metrics(
    forecasts: &[Value],
    outcomes: &[Value],
    latest_forecasts: &BTreeMap<String, String>,
    h: &str,
    m: &str,
    since: EpochMs,
) -> Value {
    let (mut n, mut ll, mut br, mut hit) = (0usize, 0.0, 0.0, 0usize);
    for outcome in outcomes {
        if outcome["horizon"] != h || outcome["model"] != m || outcome["status"] != "RESOLVED" {
            continue;
        }
        let origin = outcome["origin_ms"].as_i64().unwrap_or(i64::MIN);
        if origin < since {
            continue;
        }
        let Some(forecast) = forecast_for_outcome(forecasts, outcome) else {
            continue;
        };
        let (Some(group), Some(forecast_id)) =
            (forecast_group_key(forecast), forecast_key(forecast))
        else {
            continue;
        };
        if latest_forecasts.get(&group) != Some(&forecast_id) {
            continue;
        }
        let (Some(log_loss), Some(brier)) =
            (outcome["log_loss"].as_f64(), outcome["brier"].as_f64())
        else {
            continue;
        };
        n += 1;
        ll += log_loss;
        br += brier;
        let call = forecast["probs"].as_array().and_then(|probs| argmax(probs));
        if call.is_some() && call == outcome["label"].as_str().and_then(class_index) {
            hit += 1;
        }
    }
    if n == 0 {
        return json!({"n": 0});
    }
    let n_f = n as f64;
    json!({"n": n, "log_loss": ll / n_f, "brier": br / n_f, "accuracy": hit as f64 / n_f})
}

pub fn summarize(
    asset: &str,
    forecasts: &[Value],
    outcomes: &[Value],
    last_bar: Option<(EpochMs, &str)>,
    now: EpochMs,
) -> Value {
    let latest_origin = forecasts
        .iter()
        .filter_map(|f| f["origin_ms"].as_i64())
        .max();
    let mut latest_by_model: BTreeMap<(String, String), (EpochMs, Value)> = BTreeMap::new();
    for forecast in forecasts
        .iter()
        .filter(|f| f["origin_ms"].as_i64() == latest_origin && latest_origin.is_some())
    {
        let key = (
            forecast["horizon"].as_str().unwrap_or("").to_string(),
            forecast["model"].as_str().unwrap_or("").to_string(),
        );
        let created_at = forecast["created_at_ms"].as_i64().unwrap_or(i64::MIN);
        if latest_by_model
            .get(&key)
            .is_none_or(|(previous, _)| created_at >= *previous)
        {
            latest_by_model.insert(key, (created_at, forecast.clone()));
        }
    }
    let latest: Vec<Value> = latest_by_model
        .into_values()
        .map(|(_, f)| {
            json!({
                "horizon": f["horizon"],
                "model": f["model"],
                "model_version": f["model_version"],
                "model_revision": f["model_revision"],
                "model_artifact_sha256": f["model_artifact_sha256"],
                "model_runtime_version": f["model_runtime_version"],
                "model_config_sha256": f["model_config_sha256"],
                "workflow_commit_sha": f["workflow_commit_sha"],
                "run_id": f["run_id"],
                "probs": f["probs"],
                "band": f["band"],
                "target_utc": f["target_utc"],
                "feature_set_version": f["feature_set_version"],
                "feature_snapshot_ref": f["feature_snapshot_ref"],
                "feature_snapshot_record_id": f["feature_snapshot_record_id"],
                "feature_snapshot_sha256": f["feature_snapshot_sha256"],
                "regime_version": f["regime_version"],
                "regime_calibration_status": f["regime_calibration_status"],
                "feature_quality_status": f["feature_quality_status"],
                "feature_quality_reason": f["feature_quality_reason"],
                "trend_regime_probabilities": f["trend_regime_probabilities"],
                "volatility_regime_probabilities": f["volatility_regime_probabilities"],
                "transition_score": f["transition_score"]
            })
        })
        .collect();

    let latest_outcomes = latest_outcomes(outcomes);
    let latest_forecasts = latest_forecast_map(forecasts);
    let mut rows = Vec::new();
    for (h, _) in HORIZONS {
        let mut models: Vec<&str> = REPORT_MODELS.to_vec();
        let mut extra: Vec<&str> = forecasts
            .iter()
            .filter_map(|forecast| forecast["model"].as_str())
            .filter(|model| !REPORT_MODELS.contains(model))
            .collect();
        extra.sort_unstable();
        extra.dedup();
        models.extend(extra);
        for model in models.iter().copied() {
            rows.push(json!({
                "horizon": h, "model": model,
                "all": metrics(forecasts, &latest_outcomes, &latest_forecasts, h, model, i64::MIN),
                "last_7d": metrics(forecasts, &latest_outcomes, &latest_forecasts, h, model, now - 7 * DAY),
            }));
        }
    }

    let latest_outcomes_by_group: BTreeMap<String, Value> = latest_outcomes
        .iter()
        .filter_map(|outcome| {
            let forecast = forecast_for_outcome(forecasts, outcome)?;
            let group = forecast_group_key(forecast)?;
            let id = forecast_key(forecast)?;
            (latest_forecasts.get(&group) == Some(&id)).then(|| (group, outcome.clone()))
        })
        .collect();
    let forecast_groups: HashSet<String> = latest_forecasts.keys().cloned().collect();
    let outcome_groups: HashSet<String> = latest_outcomes_by_group.keys().cloned().collect();
    let pending = forecast_groups.difference(&outcome_groups).count();
    let resolved = latest_outcomes_by_group
        .values()
        .filter(|o| o["status"] == "RESOLVED")
        .count();
    let unresolved = latest_outcomes_by_group
        .values()
        .filter(|o| o["status"] == "UNRESOLVED")
        .count();

    json!({
        "generated_at": iso_utc(now),
        "asset": asset,
        "classes": ["UP", "DOWN", "NEUTRAL"],
        "last_bar": last_bar.map(|(t, c)| json!({"end_utc": iso_utc(t), "close": c})),
        "latest_origin_utc": latest_origin.map(iso_utc),
        "latest": latest,
        "metrics": rows,
        "counts": {
            "forecasts": forecast_groups.len(),
            "outcomes": outcome_groups.len(),
            "resolved": resolved,
            "unresolved": unresolved,
            "pending": pending
        },
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn f(origin: i64, h: &str, m: &str, probs: [f64; 3]) -> Value {
        json!({"origin_ms": origin, "horizon": h, "model": m, "probs": probs,
               "band": 0.01, "target_utc": "x"})
    }
    fn o(origin: i64, h: &str, m: &str, label: &str, ll: f64) -> Value {
        json!({"origin_ms": origin, "horizon": h, "model": m, "status": "RESOLVED",
               "label": label, "log_loss": ll, "brier": 0.5})
    }

    #[test]
    fn latest_and_metrics() {
        let now = 30 * DAY;
        let fs = vec![
            f(DAY, "1h", "B2-persistence", [0.98, 0.01, 0.01]),
            f(29 * DAY, "1h", "B2-persistence", [0.01, 0.98, 0.01]),
            f(
                29 * DAY + 3_600_000,
                "1h",
                "B2-persistence",
                [0.01, 0.01, 0.98],
            ),
        ];
        let os = vec![
            o(DAY, "1h", "B2-persistence", "UP", 0.02),
            o(29 * DAY, "1h", "B2-persistence", "UP", 4.6),
            json!({"origin_ms": 1, "horizon": "1h", "model": "B2-persistence", "status": "UNRESOLVED"}),
        ];
        let s = summarize("BTC", &fs, &os, Some((now, "100.5")), now);
        assert_eq!(s["latest"].as_array().unwrap().len(), 1);
        assert_eq!(s["latest"][0]["probs"][2], 0.98);
        let row = s["metrics"]
            .as_array()
            .unwrap()
            .iter()
            .find(|r| r["horizon"] == "1h" && r["model"] == "B2-persistence")
            .unwrap();
        assert_eq!(row["all"]["n"], 2);
        assert_eq!(row["all"]["accuracy"], 0.5);
        assert!((row["all"]["log_loss"].as_f64().unwrap() - 2.31).abs() < 1e-9);
        assert_eq!(row["last_7d"]["n"], 1);
        assert_eq!(row["last_7d"]["accuracy"], 0.0);
        assert_eq!(s["metrics"].as_array().unwrap().len(), 24); // 8 models x 3 horizons
        assert_eq!(s["last_bar"]["close"], "100.5");
    }

    #[test]
    fn superseded_outcomes_count_once_and_challenger_metrics_are_included() {
        let origin = 29 * DAY;
        let fs = vec![
            f(origin, "1h", "B2-persistence", [0.98, 0.01, 0.01]),
            f(origin, "1h", "C1-chronos3-tiny", [0.01, 0.98, 0.01]),
        ];
        let os = vec![
            o(origin, "1h", "B2-persistence", "UP", 4.6),
            o(origin, "1h", "B2-persistence", "DOWN", 0.1),
            o(origin, "1h", "C1-chronos3-tiny", "DOWN", 0.2),
        ];
        let s = summarize("BTC", &fs, &os, None, 30 * DAY);
        assert_eq!(s["counts"]["outcomes"], 2);
        assert_eq!(s["counts"]["resolved"], 2);
        let b2 = s["metrics"]
            .as_array()
            .unwrap()
            .iter()
            .find(|r| r["horizon"] == "1h" && r["model"] == "B2-persistence")
            .unwrap();
        assert_eq!(b2["all"]["n"], 1);
        assert!((b2["all"]["log_loss"].as_f64().unwrap() - 0.1).abs() < 1e-9);
        let c1 = s["metrics"]
            .as_array()
            .unwrap()
            .iter()
            .find(|r| r["horizon"] == "1h" && r["model"] == "C1-chronos3-tiny")
            .unwrap();
        assert_eq!(c1["all"]["n"], 1);
    }

    #[test]
    fn forecast_revisions_do_not_double_count_accuracy_or_pending() {
        let origin = 29 * DAY;
        let old = json!({
            "record_id": "old-record",
            "origin_ms": origin,
            "horizon": "1h",
            "model": "B2-persistence",
            "model_version": "baseline-v1",
            "created_at_ms": 100,
            "probs": [0.98, 0.01, 0.01],
            "band": 0.01,
            "target_utc": "old"
        });
        let latest = json!({
            "record_id": "latest-record",
            "origin_ms": origin,
            "horizon": "1h",
            "model": "B2-persistence",
            "model_version": "baseline-v1",
            "created_at_ms": 200,
            "probs": [0.01, 0.98, 0.01],
            "band": 0.01,
            "target_utc": "latest"
        });
        let old_outcome = json!({
            "forecast_record_id": "old-record",
            "origin_ms": origin,
            "horizon": "1h",
            "model": "B2-persistence",
            "status": "RESOLVED",
            "label": "UP",
            "log_loss": 0.1,
            "brier": 0.1
        });
        let latest_outcome = json!({
            "forecast_record_id": "latest-record",
            "origin_ms": origin,
            "horizon": "1h",
            "model": "B2-persistence",
            "status": "RESOLVED",
            "label": "DOWN",
            "log_loss": 0.2,
            "brier": 0.2
        });
        let s = summarize(
            "BTC",
            &[old, latest],
            &[old_outcome, latest_outcome],
            None,
            30 * DAY,
        );
        assert_eq!(s["counts"]["forecasts"], 1);
        assert_eq!(s["counts"]["outcomes"], 1);
        assert_eq!(s["counts"]["resolved"], 1);
        assert_eq!(s["counts"]["pending"], 0);
        let b2 = s["metrics"]
            .as_array()
            .unwrap()
            .iter()
            .find(|r| r["horizon"] == "1h" && r["model"] == "B2-persistence")
            .unwrap();
        assert_eq!(b2["all"]["n"], 1);
        assert_eq!(b2["all"]["accuracy"], 1.0);
        assert!((b2["all"]["log_loss"].as_f64().unwrap() - 0.2).abs() < 1e-9);
    }

    #[test]
    fn empty_ledger() {
        let s = summarize("BTC", &[], &[], None, 0);
        assert_eq!(s["latest"].as_array().unwrap().len(), 0);
        assert!(s["latest_origin_utc"].is_null());
        assert_eq!(s["metrics"][0]["all"]["n"], 0);
    }
}
