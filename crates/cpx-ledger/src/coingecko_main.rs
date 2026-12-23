//! `cpx-coingecko <public-ledger-root>`
//!
//! QUI-66: point-in-time features from the PulseWorker V1 CoinGecko `global`
//! route, for the `G1-coingecko-global` 24h challenger. Appends derived values,
//! timestamps and the observations SHA-256 to `features/coingecko/<YYYY-MM>.jsonl`.
//! Raw provider observations are never written or printed.
//!
//! Environment: `CPX_CONTEXT_BASE_URL`, `CPX_CONTEXT_TOKEN` (V1 read token).
//! A Worker or provider failure writes a `source_health` event and exits 0:
//! this step must never block the forecasts.

use cpx_core::EpochMs;
use cpx_ingest::context::{ContextClient, ContextRecord, Worker};
use cpx_ingest::transport::HttpTransport;
use cpx_ledger::{append_jsonl, iso_utc, log_event};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

const DIR: &str = "features/coingecko";
const SOURCE: &str = "coingecko-global-v1";

/// The derived row. Fails closed when a needed value is missing or not finite.
fn feature_row(now: EpochMs, record: &ContextRecord) -> Result<Value, String> {
    let o = &record.observations;
    let number = |value: &Value, name: &str| {
        value
            .as_f64()
            .filter(|v| v.is_finite())
            .ok_or_else(|| format!("missing or invalid {name}"))
    };
    let change = number(
        &o["market_cap_change_percentage_24h_usd"],
        "market_cap_change_percentage_24h_usd",
    )?;
    let dominance = number(
        &o["market_cap_percentage"]["btc"],
        "market_cap_percentage.btc",
    )?;
    let updated = o["updated_at"]
        .as_i64()
        .filter(|v| *v > 0)
        .ok_or("missing or invalid updated_at")?;
    Ok(json!({
        "source": SOURCE,
        "collected_at_ms": now,
        "collected_at": iso_utc(now),
        "provider_updated_at_ms": updated.saturating_mul(1000),
        "worker_retrieved_at": record.retrieved_at,
        "observations_sha256": record.observations_sha256,
        "mcap_change_24h_pct": change,
        "btc_dominance_pct": dominance,
        "attribution": "Data provided by CoinGecko",
    }))
}

fn fetch() -> Result<ContextRecord, String> {
    let env = |name: &str| std::env::var(name).map_err(|_| format!("{name} is not set"));
    let base = env("CPX_CONTEXT_BASE_URL")?;
    let token = env("CPX_CONTEXT_TOKEN")?;
    let transport = HttpTransport::default();
    ContextClient::new(&transport, Worker::V1, &base, &token)
        .and_then(|client| client.coingecko_global())
        .map_err(|e| e.to_string())
}

fn run(root: &Path, now: EpochMs) -> Result<(), String> {
    match fetch().and_then(|record| feature_row(now, &record)) {
        Ok(row) => {
            append_jsonl(&root.join(DIR), now, std::slice::from_ref(&row))?;
            println!("coingecko: stored 1 feature row");
        }
        Err(error) => {
            log_event(
                root,
                now,
                json!({"at": iso_utc(now), "type": "source_health", "source": SOURCE,
                       "status": "unavailable", "error": error}),
            )?;
            println!("coingecko: unavailable ({error})");
        }
    }
    Ok(())
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let [root] = args.as_slice() else {
        eprintln!("usage: cpx-coingecko <public-ledger-root>");
        std::process::exit(2);
    };
    let result = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|e| e.to_string())
        .and_then(|now| run(&PathBuf::from(root), now.as_millis() as EpochMs));
    if let Err(e) = result {
        eprintln!("cpx-coingecko: {e}");
        std::process::exit(1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn record(observations: Value) -> ContextRecord {
        ContextRecord {
            schema_version: "context-api-v1".into(),
            worker: "pulseworker-v1".into(),
            provider: "CoinGecko".into(),
            dataset: "global".into(),
            request_id: "r".into(),
            retrieved_at: "2026-12-20T06:00:00.000Z".into(),
            consumer_retrieved_at_unix_ms: 0,
            provider_time_semantics: "last_updated".into(),
            observations,
            provenance: Value::Null,
            observations_sha256: "a".repeat(64),
        }
    }

    fn full() -> Value {
        json!({"market_cap_change_percentage_24h_usd": -1.5,
               "market_cap_percentage": {"btc": 57.1, "eth": 9.0},
               "active_cryptocurrencies": 12345, "updated_at": 1_797_746_400})
    }

    #[test]
    fn keeps_only_derived_values_and_provenance() {
        let row = feature_row(1_797_746_460_000, &record(full())).unwrap();
        assert_eq!(row["mcap_change_24h_pct"], -1.5);
        assert_eq!(row["btc_dominance_pct"], 57.1);
        assert_eq!(row["provider_updated_at_ms"], 1_797_746_400_000_i64);
        let text = row.to_string();
        for raw in ["active_cryptocurrencies", "market_cap_percentage", "eth"] {
            assert!(!text.contains(&format!("\"{raw}\"")), "{raw} leaked");
        }
    }

    #[test]
    fn a_missing_value_fails_closed() {
        for key in [
            "market_cap_change_percentage_24h_usd",
            "market_cap_percentage",
            "updated_at",
        ] {
            let mut o = full();
            o.as_object_mut().unwrap().remove(key);
            assert!(feature_row(0, &record(o)).is_err(), "{key}");
        }
    }
}
