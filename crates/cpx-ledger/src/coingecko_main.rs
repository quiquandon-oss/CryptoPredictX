//! `cpx-coingecko <public-ledger-root>`
//!
//! QUI-66: point-in-time features from the PulseWorker V1 CoinGecko `global`
//! route, for the `G1-coingecko-global` 24h challenger. Appends derived values,
//! timestamps and the observations SHA-256 to `features/coingecko/<YYYY-MM>.jsonl`.
//! Raw provider observations are never written or printed. A row without the
//! provider URL, attribution notice and attribution URL is refused.
//!
//! Publication gate: CoinGecko API Terms clause 6.2 restricts storing and
//! deriving from its data. Do not enable this without the owner's recorded
//! permission basis. `btc_dominance_pct` is recorded but G1 does not use it.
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
    let provenance = |name: &str| {
        record.provenance[name]
            .as_str()
            .filter(|v| !v.trim().is_empty() && v.len() <= 200)
            .ok_or_else(|| format!("missing or invalid provenance.{name}"))
    };
    let link = |name: &str| {
        provenance(name).and_then(|v| {
            (v.starts_with("https://www.coingecko.com/")
                || v.starts_with("https://api.coingecko.com/"))
            .then_some(v)
            .ok_or_else(|| format!("unexpected host in provenance.{name}"))
        })
    };
    let consumer_ms = i64::try_from(record.consumer_retrieved_at_unix_ms)
        .map_err(|_| "consumer timestamp out of range")?;
    Ok(json!({
        "source": SOURCE,
        "collected_at_ms": now,
        "collected_at": iso_utc(now),
        "provider_updated_at_ms": updated.saturating_mul(1000),
        "worker_retrieved_at": record.retrieved_at,
        "consumer_retrieved_at_ms": consumer_ms,
        "provider_url": link("provider_url")?,
        "attribution_url": link("attribution_url")?,
        "observations_sha256": record.observations_sha256,
        "mcap_change_24h_pct": change,
        "btc_dominance_pct": dominance,
        "attribution": provenance("attribution_notice")?,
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
            consumer_retrieved_at_unix_ms: 1_797_746_401_000,
            provider_time_semantics: "last_updated".into(),
            observations,
            provenance: json!({"provider_url": "https://api.coingecko.com/api/v3/global",
                "raw": true, "attribution_notice": "Data provided by CoinGecko",
                "attribution_url": "https://www.coingecko.com/en/api"}),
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
    fn keeps_provenance_and_refuses_a_row_without_it() {
        let row = feature_row(0, &record(full())).unwrap();
        assert_eq!(row["attribution_url"], "https://www.coingecko.com/en/api");
        assert_eq!(row["consumer_retrieved_at_ms"], 1_797_746_401_000_i64);
        for key in ["provider_url", "attribution_notice", "attribution_url"] {
            let mut r = record(full());
            r.provenance.as_object_mut().unwrap().remove(key);
            assert!(feature_row(0, &r).is_err(), "{key}");
        }
        let mut r = record(full());
        r.provenance["attribution_url"] = json!("https://evil.example/");
        assert!(feature_row(0, &r).is_err());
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
