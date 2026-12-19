//! Accuracy summary for the phone page: latest forecasts and scores by
//! horizon and model, all time and last 7 days. Pure function, tested.

use crate::baseline::{HORIZONS, MODELS};
use crate::iso_utc;
use cpx_core::EpochMs;
use serde_json::{json, Value};

const DAY: EpochMs = 86_400_000;

fn argmax(p: &[Value]) -> Option<usize> {
    let v: Vec<f64> = p.iter().filter_map(Value::as_f64).collect();
    (v.len() == 3).then(|| (0..3).max_by(|a, b| v[*a].total_cmp(&v[*b])).unwrap())
}

fn class_index(label: &str) -> Option<usize> {
    ["UP", "DOWN", "NEUTRAL"].iter().position(|c| *c == label)
}

/// Mean scores of resolved outcomes with `origin_ms >= since`.
fn metrics(forecasts: &[Value], outcomes: &[Value], h: &str, m: &str, since: EpochMs) -> Value {
    let (mut n, mut ll, mut br, mut hit) = (0usize, 0.0, 0.0, 0usize);
    for o in outcomes {
        if o["horizon"] != h || o["model"] != m || o["status"] != "RESOLVED" {
            continue;
        }
        let origin = o["origin_ms"].as_i64().unwrap_or(i64::MIN);
        if origin < since {
            continue;
        }
        let (Some(l), Some(b)) = (o["log_loss"].as_f64(), o["brier"].as_f64()) else {
            continue;
        };
        n += 1;
        ll += l;
        br += b;
        let f = forecasts.iter().find(|f| {
            f["origin_ms"].as_i64() == Some(origin) && f["horizon"] == h && f["model"] == m
        });
        let call = f.and_then(|f| argmax(f["probs"].as_array()?));
        if call.is_some() && call == o["label"].as_str().and_then(class_index) {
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
    let latest: Vec<Value> = forecasts
        .iter()
        .filter(|f| f["origin_ms"].as_i64() == latest_origin && latest_origin.is_some())
        .map(|f| {
            json!({"horizon": f["horizon"], "model": f["model"], "probs": f["probs"],
                   "band": f["band"], "target_utc": f["target_utc"]})
        })
        .collect();
    // Baselines first, then every other model found in the ledger (challengers).
    let mut models: Vec<&str> = MODELS.to_vec();
    let mut extra: Vec<&str> = forecasts
        .iter()
        .filter_map(|f| f["model"].as_str())
        .filter(|m| !MODELS.contains(m))
        .collect();
    extra.sort_unstable();
    extra.dedup();
    models.extend(extra);
    let mut rows = Vec::new();
    for (h, _) in HORIZONS {
        for m in &models {
            rows.push(json!({
                "horizon": h, "model": m,
                "all": metrics(forecasts, outcomes, h, m, i64::MIN),
                "last_7d": metrics(forecasts, outcomes, h, m, now - 7 * DAY),
            }));
        }
    }
    let pending = forecasts.len().saturating_sub(outcomes.len());
    json!({
        "generated_at": iso_utc(now),
        "asset": asset,
        "classes": ["UP", "DOWN", "NEUTRAL"],
        "last_bar": last_bar.map(|(t, c)| json!({"end_utc": iso_utc(t), "close": c})),
        "latest_origin_utc": latest_origin.map(iso_utc),
        "latest": latest,
        "metrics": rows,
        "counts": {"forecasts": forecasts.len(), "outcomes": outcomes.len(), "pending": pending},
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn f(origin: i64, h: &str, m: &str, probs: [f64; 3]) -> Value {
        json!({"origin_ms": origin, "horizon": h, "model": m, "probs": probs, "band": 0.01, "target_utc": "x"})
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
        assert_eq!(s["metrics"].as_array().unwrap().len(), 9);
        // A challenger found in the ledger gets its own rows.
        let mut fs2 = fs.clone();
        fs2.push(f(DAY, "4h", "C1-chronos3-tiny", [0.2, 0.2, 0.6]));
        let s2 = summarize("BTC", &fs2, &os, None, now);
        assert_eq!(s2["metrics"].as_array().unwrap().len(), 12);
        assert_eq!(s["last_bar"]["close"], "100.5");
    }

    #[test]
    fn empty_ledger() {
        let s = summarize("BTC", &[], &[], None, 0);
        assert_eq!(s["latest"].as_array().unwrap().len(), 0);
        assert!(s["latest_origin_utc"].is_null());
        assert_eq!(s["metrics"][0]["all"]["n"], 0);
    }
}
