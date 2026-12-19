//! `cpx-context <ledger-root>`
//!
//! Daily DeFiLlama stablecoin context snapshot (QUI-56, step 2). Context data
//! only: nothing here feeds features, labels or forecasts.
//!
//! At most one snapshot per UTC day is written to
//! `context/defillama-stablecoins/<YYYY-MM>.jsonl`. It holds the parsed assets
//! (supply in each asset's own peg unit, nullable price) and the per-chain
//! totals, plus the SHA-256 of both raw responses, the retrieval time and the
//! validation result. The per-asset chain breakdown is not stored, to keep the
//! public ledger small; the chain totals are.
//!
//! A provider failure or invalid response writes a `source_health` event and
//! exits 0: this step must never block the forecasts.

use cpx_core::EpochMs;
use cpx_ingest::defillama::{self, AssetsParse, ChainAggregate, StablecoinAsset};
use cpx_ingest::transport::HttpTransport;
use cpx_ledger::records::sha256_hex;
use cpx_ledger::{append_jsonl, civil, iso_utc, log_event, read_jsonl};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const DIR: &str = "context/defillama-stablecoins";

fn main() {
    if let Err(e) = run() {
        eprintln!("cpx-context: {e}");
        std::process::exit(1);
    }
}

fn day(t: EpochMs) -> String {
    let (y, m, d) = civil(t);
    format!("{y:04}-{m:02}-{d:02}")
}

fn asset_json(a: &StablecoinAsset) -> Value {
    json!({
        "id": a.id, "name": a.name, "symbol": a.symbol, "peg_type": a.peg_type,
        "peg_mechanism": a.peg_mechanism, "circulating": a.circulating,
        "circulating_prev_day": a.circulating_prev_day,
        "circulating_prev_week": a.circulating_prev_week,
        "circulating_prev_month": a.circulating_prev_month,
        "chain_count": a.chain_circulating.len(),
        "price": a.price, "price_source": a.price_source,
    })
}

fn chain_json(c: &ChainAggregate) -> Value {
    json!({"name": c.name, "total_circulating": c.total_circulating})
}

/// The snapshot record for one day. Pure, for tests.
pub fn snapshot(
    now: EpochMs,
    assets_body: &[u8],
    chains_body: &[u8],
    assets: &AssetsParse,
    chains: &[ChainAggregate],
) -> Value {
    let status = if assets.rejected.is_empty() {
        "OK"
    } else {
        "PARTIAL"
    };
    json!({
        "schema_version": defillama::SCHEMA_VERSION,
        "source": defillama::SOURCE,
        "date": day(now),
        "retrieved_at": iso_utc(now),
        "endpoints": [
            format!("{}{}", defillama::API_BASE, defillama::ASSETS_PATH),
            format!("{}{}", defillama::API_BASE, defillama::CHAINS_PATH),
        ],
        "assets_raw_sha256": sha256_hex(assets_body),
        "chains_raw_sha256": sha256_hex(chains_body),
        "validation": {
            "status": status,
            "assets": assets.assets.len(),
            "rejected": assets.rejected.len(),
            "chains": chains.len(),
        },
        "rejected": assets.rejected.iter()
            .map(|(id, why)| json!({"id": id, "reason": why})).collect::<Vec<_>>(),
        "assets": assets.assets.iter().map(asset_json).collect::<Vec<_>>(),
        "chains": chains.iter().map(chain_json).collect::<Vec<_>>(),
    })
}

fn health(root: &Path, now: EpochMs, status: &str, error: &str) -> Result<(), String> {
    log_event(
        root,
        now,
        json!({"at": iso_utc(now), "type": "source_health", "source": defillama::SOURCE,
               "status": status, "error": error}),
    )
}

fn run() -> Result<(), String> {
    let root = PathBuf::from(
        std::env::args()
            .nth(1)
            .ok_or("usage: cpx-context <ledger-root>")?,
    );
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|e| e.to_string())?
        .as_millis() as EpochMs;
    let dir = root.join(DIR);
    let today = day(now);
    if read_jsonl(&dir)?
        .iter()
        .any(|r| r["date"].as_str() == Some(today.as_str()))
    {
        println!("defillama: snapshot for {today} already stored");
        return Ok(());
    }
    let t = HttpTransport::default();
    let (assets_body, chains_body) = match defillama::fetch_raw(&t, Duration::from_secs(5)) {
        Ok(b) => b,
        Err(e) => {
            health(&root, now, "unavailable", &e.to_string())?;
            println!("defillama: unavailable ({e}); context left empty");
            return Ok(());
        }
    };
    let parsed = defillama::parse_assets(&assets_body)
        .and_then(|a| defillama::parse_chains(&chains_body).map(|c| (a, c)));
    let (assets, chains) = match parsed {
        Ok(p) => p,
        Err(e) => {
            health(&root, now, "invalid_response", &e.to_string())?;
            println!("defillama: invalid response ({e}); context left empty");
            return Ok(());
        }
    };
    if !assets.rejected.is_empty() {
        health(
            &root,
            now,
            "partial",
            &format!("{} assets rejected", assets.rejected.len()),
        )?;
    }
    let record = snapshot(now, &assets_body, &chains_body, &assets, &chains);
    append_jsonl(&dir, now, &[record])?;
    println!(
        "defillama: {today} stored {} assets ({} rejected), {} chains",
        assets.assets.len(),
        assets.rejected.len(),
        chains.len()
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    const ASSETS: &[u8] =
        include_bytes!("../../cpx-ingest/tests/fixtures/defillama_stablecoins.json");
    const CHAINS: &[u8] =
        include_bytes!("../../cpx-ingest/tests/fixtures/defillama_stablecoinchains.json");

    #[test]
    fn snapshot_keeps_nulls_hashes_and_counts() {
        let a = defillama::parse_assets(ASSETS).unwrap();
        let c = defillama::parse_chains(CHAINS).unwrap();
        let s = snapshot(1_797_703_200_000, ASSETS, CHAINS, &a, &c);
        assert_eq!(s["date"], "2026-12-19");
        assert_eq!(s["validation"]["status"], "OK");
        assert_eq!(s["validation"]["assets"], 3);
        assert_eq!(s["validation"]["chains"], 3);
        assert_eq!(s["assets_raw_sha256"], sha256_hex(ASSETS));
        let usdx = s["assets"]
            .as_array()
            .unwrap()
            .iter()
            .find(|x| x["id"] == "214")
            .unwrap();
        assert!(usdx["price"].is_null(), "null price stays null");
        let volt = s["assets"]
            .as_array()
            .unwrap()
            .iter()
            .find(|x| x["id"] == "39")
            .unwrap();
        assert_eq!(volt["circulating"], 0.0);
        assert_eq!(volt["peg_type"], "peggedVAR");
    }
}
