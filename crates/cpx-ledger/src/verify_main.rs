//! `cpx-verify <copied-ledger-root> [asset]`: read-only ledger integrity check.
use cpx_ledger::{read_jsonl, Ledger};
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};

fn main() {
    if let Err(error) = run() {
        eprintln!("cpx-verify: {error}");
        std::process::exit(1);
    }
}

fn read_unsealed_jsonl(dir: &Path) -> Result<Vec<Value>, String> {
    let entries = match fs::read_dir(dir) {
        Ok(entries) => entries,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(Vec::new()),
        Err(error) => return Err(format!("{}: {error}", dir.display())),
    };
    let mut files = entries
        .map(|entry| {
            entry
                .map(|entry| entry.path())
                .map_err(|error| error.to_string())
        })
        .collect::<Result<Vec<_>, _>>()?;
    files.retain(|path| {
        path.extension()
            .is_some_and(|extension| extension == "jsonl")
    });
    files.sort();
    let mut rows = Vec::new();
    for path in files {
        let text =
            fs::read_to_string(&path).map_err(|error| format!("{}: {error}", path.display()))?;
        for (index, line) in text.lines().enumerate() {
            if line.trim().is_empty() {
                continue;
            }
            let value: Value = serde_json::from_str(line)
                .map_err(|error| format!("{}:{}: {error}", path.display(), index + 1))?;
            if !value.is_object() {
                return Err(format!(
                    "{}:{}: row must be an object",
                    path.display(),
                    index + 1
                ));
            }
            rows.push(value);
        }
    }
    Ok(rows)
}

fn contains_key(value: &Value, key: &str) -> bool {
    match value {
        Value::Object(object) => object
            .iter()
            .any(|(name, child)| name == key || contains_key(child, key)),
        Value::Array(values) => values.iter().any(|child| contains_key(child, key)),
        _ => false,
    }
}

fn valid_sha256(value: &str) -> bool {
    value.len() == 64 && value.bytes().all(|byte| byte.is_ascii_hexdigit())
}

fn verify_etf_features(root: &Path, asset: &str) -> Result<usize, String> {
    let rows = read_unsealed_jsonl(&root.join("features").join("etf").join(asset))?;
    for (index, row) in rows.iter().enumerate() {
        if contains_key(row, "raw_response") || contains_key(row, "netFlowUsdM") {
            return Err(format!(
                "ETF feature row {} contains a raw provider field",
                index + 1
            ));
        }
        if let Some(hash) = row.get("snapshot_sha256").and_then(Value::as_str) {
            if !valid_sha256(hash) {
                return Err(format!(
                    "ETF feature row {} has an invalid snapshot SHA-256",
                    index + 1
                ));
            }
        }
    }
    Ok(rows.len())
}

fn run() -> Result<(), String> {
    let mut args = std::env::args().skip(1);
    let root = PathBuf::from(
        args.next()
            .ok_or("usage: cpx-verify <copied-ledger-root> [asset]")?,
    );
    let asset = args.next().unwrap_or_else(|| "BTC".into());

    let candles = Ledger::new(&root, "hyperliquid-perp", &asset).load()?;
    let forecasts = read_jsonl(&root.join("forecasts").join(&asset))?;
    let outcomes = read_jsonl(&root.join("outcomes").join(&asset))?;
    let features = read_jsonl(&root.join("features").join(&asset))?;
    let etf_features = verify_etf_features(&root, &asset)?;

    println!(
        "{asset}: verified candles={} forecasts={} outcomes={} technical_features={} etf_features={}",
        candles.len(),
        forecasts.len(),
        outcomes.len(),
        features.len(),
        etf_features
    );
    println!("Sealed record hashes and candle rows passed validation; no files were changed.");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn recursively_detects_raw_etf_payload_fields() {
        let value = serde_json::json!({
            "status": "OK",
            "features": {"flow_3d_usd_m": 12.5},
            "nested": [{"raw_response": {"days": []}}]
        });
        assert!(contains_key(&value, "raw_response"));
        assert!(!contains_key(&value, "netFlowUsdM"));
    }

    #[test]
    fn accepts_only_64_character_hex_snapshot_hashes() {
        assert!(valid_sha256(&"a".repeat(64)));
        assert!(!valid_sha256("abc"));
        assert!(!valid_sha256(&"g".repeat(64)));
    }
}
