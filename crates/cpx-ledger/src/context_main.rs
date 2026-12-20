//! `cpx-context <ledger-root>` | `cpx-context verify <ledger-root>`
//!
//! Daily DeFiLlama stablecoin context snapshot (QUI-56, step 2). Context data
//! only: nothing here feeds features, labels or forecasts.
//!
//! At most one snapshot per UTC day is written to
//! `context/defillama-stablecoins/<YYYY-MM>.jsonl`. It holds the parsed assets
//! (supply in each asset's own peg unit, nullable price) and the per-chain
//! totals, the full per-asset chain breakdown (`chain_circulating`), the
//! retrieval time and the validation result.
//!
//! Both raw responses are kept, gzip-compressed and content-addressed, at
//! `context/defillama-stablecoins/raw/<sha256 of the raw bytes>.json.gz`; the
//! snapshot names them and their SHA-256. `verify` decompresses each one,
//! checks the hash and re-parses it against the stored counts. The raw file is
//! written and checked before the snapshot that points to it.
//!
//! A provider failure or invalid response writes a `source_health` event and
//! exits 0: this step must never block the forecasts.

use cpx_core::EpochMs;
use cpx_ingest::defillama::{self, AssetsParse, ChainAggregate, StablecoinAsset};
use cpx_ingest::transport::HttpTransport;
use cpx_ledger::records::sha256_hex;
use cpx_ledger::{append_jsonl, civil, iso_utc, log_event, read_jsonl};
use flate2::read::GzDecoder;
use flate2::write::GzEncoder;
use flate2::Compression;
use serde_json::{json, Value};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const DIR: &str = "context/defillama-stablecoins";
const RAW_DIR: &str = "context/defillama-stablecoins/raw";

/// True for exactly 64 lowercase hex characters: the only hash form ever
/// turned into a path.
fn is_sha256_hex(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

/// Ledger-relative path of a raw body with this SHA-256.
fn raw_rel(sha: &str) -> String {
    format!("{RAW_DIR}/{sha}.json.gz")
}

fn read_raw(root: &Path, rel: &str) -> Result<Vec<u8>, String> {
    let gz = std::fs::read(root.join(rel)).map_err(|e| format!("{rel}: {e}"))?;
    let mut out = Vec::new();
    GzDecoder::new(&gz[..])
        .read_to_end(&mut out)
        .map_err(|e| format!("{rel}: {e}"))?;
    Ok(out)
}

/// Store a raw body under its hash (idempotent) and check it reads back.
fn store_raw(root: &Path, body: &[u8]) -> Result<String, String> {
    let sha = sha256_hex(body);
    let rel = raw_rel(&sha);
    let path = root.join(&rel);
    if !path.exists() {
        std::fs::create_dir_all(root.join(RAW_DIR)).map_err(|e| e.to_string())?;
        let mut enc = GzEncoder::new(Vec::new(), Compression::best());
        enc.write_all(body).map_err(|e| e.to_string())?;
        let gz = enc.finish().map_err(|e| e.to_string())?;
        let tmp = path.with_extension("tmp");
        std::fs::write(&tmp, gz).map_err(|e| format!("{rel}: {e}"))?;
        std::fs::rename(&tmp, &path).map_err(|e| format!("{rel}: {e}"))?;
    }
    if sha256_hex(&read_raw(root, &rel)?) != sha {
        return Err(format!("{rel}: stored body does not match its hash"));
    }
    Ok(rel)
}

/// Check one snapshot against its raw files: hash equality, then a re-parse
/// that must give the stored counts.
pub fn verify_snapshot(root: &Path, s: &Value) -> Result<(), String> {
    let date = s["date"].as_str().unwrap_or("?");
    let mut bodies = Vec::new();
    for key in ["assets", "chains"] {
        let sha = s[format!("{key}_raw_sha256")]
            .as_str()
            .ok_or_else(|| format!("{date}: no {key}_raw_sha256"))?;
        if !is_sha256_hex(sha) {
            return Err(format!(
                "{date}: {key}_raw_sha256 is not a SHA-256 hex digest"
            ));
        }
        let rel = s["raw"][key]
            .as_str()
            .ok_or_else(|| format!("{date}: no raw.{key} reference"))?;
        if rel != raw_rel(sha) {
            return Err(format!(
                "{date}: raw.{key} is not content-addressed by its hash"
            ));
        }
        let body = read_raw(root, rel)?;
        if sha256_hex(&body) != sha {
            return Err(format!("{date}: {key} raw body hash mismatch"));
        }
        bodies.push(body);
    }
    let a = defillama::parse_assets(&bodies[0]).map_err(|e| format!("{date}: {e}"))?;
    let c = defillama::parse_chains(&bodies[1]).map_err(|e| format!("{date}: {e}"))?;
    let expected = content(&a, &c);
    for key in ["validation", "rejected", "assets", "chains"] {
        if s[key] != expected[key] {
            return Err(format!(
                "{date}: stored {key} differ from the re-parsed raw body"
            ));
        }
    }
    Ok(())
}

fn verify_all(root: &Path) -> Result<usize, String> {
    let snaps = read_jsonl(&root.join(DIR))?;
    for s in &snaps {
        verify_snapshot(root, s)?;
    }
    Ok(snaps.len())
}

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
        "chain_circulating": a.chain_circulating,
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
    let (assets_sha, chains_sha) = (sha256_hex(assets_body), sha256_hex(chains_body));
    let mut out = json!({
        "schema_version": defillama::SCHEMA_VERSION,
        "source": defillama::SOURCE,
        "date": day(now),
        "retrieved_at": iso_utc(now),
        "endpoints": [
            format!("{}{}", defillama::API_BASE, defillama::ASSETS_PATH),
            format!("{}{}", defillama::API_BASE, defillama::CHAINS_PATH),
        ],
        "raw": {"assets": raw_rel(&assets_sha), "chains": raw_rel(&chains_sha),
                "encoding": "gzip"},
        "assets_raw_sha256": assets_sha,
        "chains_raw_sha256": chains_sha,
    });
    let o = out.as_object_mut().expect("object");
    for (k, v) in content(assets, chains).as_object().expect("object") {
        o.insert(k.clone(), v.clone());
    }
    out
}

/// The part of a snapshot that is derived from the raw bodies alone:
/// `verify` rebuilds it and requires an exact match.
fn content(assets: &AssetsParse, chains: &[ChainAggregate]) -> Value {
    let status = if assets.rejected.is_empty() {
        "OK"
    } else {
        "PARTIAL"
    };
    json!({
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
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.first().map(String::as_str) == Some("verify") {
        let root = PathBuf::from(
            args.get(1)
                .ok_or("usage: cpx-context verify <ledger-root>")?,
        );
        let n = verify_all(&root)?;
        println!("defillama: verified {n} snapshots against their raw bodies");
        return Ok(());
    }
    let root = PathBuf::from(args.first().ok_or("usage: cpx-context <ledger-root>")?);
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
    store_raw(&root, &assets_body)?;
    store_raw(&root, &chains_body)?;
    let record = snapshot(now, &assets_body, &chains_body, &assets, &chains);
    verify_snapshot(&root, &record)?;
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

    fn temp_root(tag: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("cpx-context-{tag}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    fn stored(root: &Path) -> Value {
        store_raw(root, ASSETS).unwrap();
        store_raw(root, CHAINS).unwrap();
        let a = defillama::parse_assets(ASSETS).unwrap();
        let c = defillama::parse_chains(CHAINS).unwrap();
        snapshot(1_797_703_200_000, ASSETS, CHAINS, &a, &c)
    }

    #[test]
    fn full_chain_distribution_is_kept() {
        let a = defillama::parse_assets(ASSETS).unwrap();
        let c = defillama::parse_chains(CHAINS).unwrap();
        let s = snapshot(1_797_703_200_000, ASSETS, CHAINS, &a, &c);
        let usdt = &s["assets"][0];
        assert_eq!(usdt["chain_count"], 2);
        assert_eq!(usdt["chain_circulating"]["Manta"], 2007171.570764855);
        assert_eq!(
            usdt["chain_circulating"]["ThunderCore"], 0.0,
            "zero is kept"
        );
        for asset in s["assets"].as_array().unwrap() {
            let n = asset["chain_circulating"].as_object().unwrap().len();
            assert_eq!(asset["chain_count"].as_u64().unwrap() as usize, n);
        }
    }

    #[test]
    fn raw_bodies_are_content_addressed_and_verify() {
        let root = temp_root("ok");
        let s = stored(&root);
        assert_eq!(s["raw"]["assets"], raw_rel(&sha256_hex(ASSETS)));
        assert_eq!(
            read_raw(&root, s["raw"]["assets"].as_str().unwrap()).unwrap(),
            ASSETS
        );
        verify_snapshot(&root, &s).unwrap();
        // storing the same body again is a no-op
        assert_eq!(
            store_raw(&root, ASSETS).unwrap(),
            raw_rel(&sha256_hex(ASSETS))
        );
    }

    #[test]
    fn hash_mismatch_is_detected() {
        let root = temp_root("bad");
        let s = stored(&root);
        // replace the stored assets body with different bytes under the same name
        let rel = s["raw"]["assets"].as_str().unwrap();
        let mut enc = GzEncoder::new(Vec::new(), Compression::default());
        enc.write_all(b"{\"peggedAssets\":[]}").unwrap();
        std::fs::write(root.join(rel), enc.finish().unwrap()).unwrap();
        assert!(verify_snapshot(&root, &s)
            .unwrap_err()
            .contains("hash mismatch"));
        // a reference that is not the hash path is refused
        let root2 = temp_root("ref");
        let mut s2 = stored(&root2);
        s2["raw"]["chains"] = json!("context/defillama-stablecoins/raw/other.json.gz");
        assert!(verify_snapshot(&root2, &s2)
            .unwrap_err()
            .contains("content-addressed"));
        // tampered counts are caught by the re-parse
        let mut s3 = stored(&root2);
        s3["validation"]["assets"] = json!(2);
        assert!(verify_snapshot(&root2, &s3)
            .unwrap_err()
            .contains("re-parse"));
        // a missing raw file fails
        std::fs::remove_dir_all(root2.join(RAW_DIR)).unwrap();
        assert!(verify_snapshot(&root2, &stored_without_raw()).is_err());
    }

    type Edit = Box<dyn Fn(&mut Value)>;

    #[test]
    fn tampered_snapshot_content_is_detected_with_counts_unchanged() {
        let root = temp_root("tamper");
        let base = stored(&root);
        verify_snapshot(&root, &base).unwrap();
        let edits: Vec<(&str, Edit)> = vec![
            (
                "assets",
                Box::new(|s| s["assets"][0]["circulating"] = json!(1.0)),
            ),
            (
                "assets",
                Box::new(|s| s["assets"][0]["chain_circulating"]["Manta"] = json!(1.0)),
            ),
            (
                "assets",
                Box::new(|s| s["assets"][0]["chain_circulating"]["ThunderCore"] = Value::Null),
            ),
            (
                "assets",
                Box::new(|s| {
                    let i = s["assets"]
                        .as_array()
                        .unwrap()
                        .iter()
                        .position(|x| x["id"] == "214")
                        .unwrap();
                    s["assets"][i]["price"] = json!(0.0); // null price turned into zero
                }),
            ),
            (
                "assets",
                Box::new(|s| s["assets"][1]["symbol"] = json!("FAKE")),
            ),
            (
                "assets",
                Box::new(|s| s["assets"].as_array_mut().unwrap().swap(0, 1)),
            ),
            (
                "chains",
                Box::new(|s| s["chains"][0]["total_circulating"]["peggedUSD"] = json!(7.0)),
            ),
            (
                "chains",
                Box::new(|s| s["chains"][1]["name"] = json!("Elsewhere")),
            ),
            (
                "validation",
                Box::new(|s| s["validation"]["status"] = json!("PARTIAL")),
            ),
        ];
        for (i, (key, edit)) in edits.iter().enumerate() {
            let mut t = base.clone();
            edit(&mut t);
            let err = verify_snapshot(&root, &t).unwrap_err();
            assert!(err.contains(&format!("stored {key}")), "edit #{i}: {err}");
        }
    }

    #[test]
    fn tampered_rejected_reason_is_detected() {
        let root = temp_root("rej");
        let body = br#"{"peggedAssets":[{"id":"1","name":"A","symbol":"A","pegType":"peggedUSD","circulating":{"peggedUSD":-1}}]}"#;
        store_raw(&root, body).unwrap();
        store_raw(&root, CHAINS).unwrap();
        let a = defillama::parse_assets(body).unwrap();
        let c = defillama::parse_chains(CHAINS).unwrap();
        let s = snapshot(1_797_703_200_000, body, CHAINS, &a, &c);
        verify_snapshot(&root, &s).unwrap();
        let mut t = s.clone();
        t["rejected"][0]["reason"] = json!("fine");
        assert!(verify_snapshot(&root, &t)
            .unwrap_err()
            .contains("stored rejected"));
    }

    #[test]
    fn traversal_shaped_hash_is_refused_before_any_file_is_opened() {
        let root = temp_root("trav");
        let outside = root.join("secret.json.gz");
        let mut enc = GzEncoder::new(Vec::new(), Compression::default());
        enc.write_all(ASSETS).unwrap();
        std::fs::write(&outside, enc.finish().unwrap()).unwrap();
        let mut s = stored(&root);
        let evil = "../../../secret";
        s["assets_raw_sha256"] = json!(evil);
        s["raw"]["assets"] = json!(raw_rel(evil));
        let err = verify_snapshot(&root, &s).unwrap_err();
        assert!(err.contains("not a SHA-256"), "{err}");
        for bad in [
            "",
            "ABC",
            &"A".repeat(64),
            &"g".repeat(64),
            &"a".repeat(65),
            "a/../b",
        ] {
            assert!(!is_sha256_hex(bad), "{bad}");
        }
        assert!(is_sha256_hex(&sha256_hex(b"x")));
    }

    fn stored_without_raw() -> Value {
        let a = defillama::parse_assets(ASSETS).unwrap();
        let c = defillama::parse_chains(CHAINS).unwrap();
        snapshot(1_797_703_200_000, ASSETS, CHAINS, &a, &c)
    }

    #[test]
    fn malformed_and_duplicate_payloads_store_nothing() {
        assert!(defillama::parse_assets(b"{not json").is_err());
        let dup = br#"{"peggedAssets":[{"id":"1","name":"A","symbol":"A","pegType":"peggedUSD"},
            {"id":"1","name":"B","symbol":"B","pegType":"peggedUSD"}]}"#;
        assert!(defillama::parse_assets(dup).is_err());
        let dup_chain =
            br#"[{"name":"x","totalCirculatingUSD":{}},{"name":"x","totalCirculatingUSD":{}}]"#;
        assert!(defillama::parse_chains(dup_chain).is_err());
    }

    #[test]
    fn missing_id_is_listed_as_rejected_in_the_snapshot() {
        let body = br#"{"peggedAssets":[{"name":"A","symbol":"A","pegType":"peggedUSD"},
            {"id":"2","name":"B","symbol":"B","pegType":"peggedUSD","circulating":{"peggedUSD":-1}}]}"#;
        let a = defillama::parse_assets(body).unwrap();
        let s = snapshot(1_797_703_200_000, body, CHAINS, &a, &[]);
        assert_eq!(s["validation"]["status"], "PARTIAL");
        assert_eq!(s["rejected"][0]["id"], "#0");
        assert_eq!(s["rejected"][1]["id"], "2");
        assert!(s["rejected"][1]["reason"]
            .as_str()
            .unwrap()
            .contains("negative"));
    }
}
