//! `cpx-context --private-out <private-root> <public-ledger-root>`
//! `cpx-context verify <private-root>`
//!
//! Daily DeFiLlama stablecoin context snapshot (QUI-56, step 2; QUI-63 split).
//! Candidate input, not active: nothing here feeds features, labels or forecasts.
//!
//! In split mode (`--private-out`), the full normalized snapshot
//! (`context/defillama-stablecoins/<YYYY-MM>.jsonl`) and gzip-compressed,
//! content-addressed raw bodies
//! (`context/defillama-stablecoins/raw/<sha256>.json.gz`) are written
//! **exclusively** under `<private-root>`. `<public-ledger-root>` receives
//! **only** a metadata-only JSONL record at
//! `context/defillama-stablecoins/metadata/<YYYY-MM>.jsonl` with zero raw,
//! asset, chain, `peggedAssets`, or `chainCirculating` keys.
//!
//! `verify` decompresses each raw file under `<private-root>`, checks the
//! hash, and re-parses it against the stored counts. The raw file is written
//! and checked before either JSONL record is appended.
//!
//! A provider failure or invalid response writes a `source_health` event and
//! exits with [`PROVIDER_FAILURE_EXIT`], so it cannot look like a fresh
//! snapshot. It runs in its own job: the forecasts and the publish job do not
//! depend on its success.

use cpx_core::EpochMs;
use cpx_ingest::defillama::{self, AssetsParse, ChainAggregate, StablecoinAsset};
use cpx_ingest::transport::{HttpTransport, Transport};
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
const METADATA_DIR: &str = "context/defillama-stablecoins/metadata";

/// Exit code when the provider is unavailable or its response is invalid.
const PROVIDER_FAILURE_EXIT: i32 = 3;

#[derive(Debug, PartialEq, Eq)]
enum Outcome {
    /// Today's snapshot is stored and verified.
    Stored,
    /// Nothing was stored. The text is a fixed category, never provider data.
    ProviderFailure(&'static str),
}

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
    match run() {
        Ok(Outcome::Stored) => {}
        Ok(Outcome::ProviderFailure(category)) => {
            eprintln!("cpx-context: provider failure ({category}); nothing stored");
            std::process::exit(PROVIDER_FAILURE_EXIT);
        }
        Err(e) => {
            eprintln!("cpx-context: {e}");
            std::process::exit(1);
        }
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

/// Public metadata-only snapshot record. Must contain zero forbidden keys
/// (`assets`, `chains`, `raw`, `peggedAssets`, `chainCirculating`) at any
/// nesting depth so `scripts/ledger_integrity.py` accepts it.
pub fn metadata_snapshot(
    now: EpochMs,
    assets_body: &[u8],
    chains_body: &[u8],
    full_snapshot: &Value,
    assets: &AssetsParse,
    chains: &[ChainAggregate],
) -> Result<Value, String> {
    let serialized = serde_json::to_vec(full_snapshot).map_err(|e| e.to_string())?;
    let status = if assets.rejected.is_empty() {
        "OK"
    } else {
        "PARTIAL"
    };
    Ok(json!({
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
        "normalized_sha256": sha256_hex(&serialized),
        "validation": {
            "status": status,
            "asset_count": assets.assets.len(),
            "chain_count": chains.len(),
            "rejected_count": assets.rejected.len(),
        },
        "rejected_count": assets.rejected.len(),
    }))
}

/// Canonicalize `path`, resolving symlinks and `..` even when `path` (or trailing
/// components) does not yet exist on disk. Uses `symlink_metadata` so dangling
/// symlinks, intermediate dangling symlinks, and symlink loops fail closed instead
/// of being treated as ordinary missing path segments.
fn canonicalize_for_isolation(path: &Path) -> Result<PathBuf, String> {
    let abs = if path.is_absolute() {
        path.to_path_buf()
    } else {
        std::env::current_dir()
            .map_err(|e| format!("current_dir failed: {e}"))?
            .join(path)
    };
    let mut existing = abs.as_path();
    let mut suffix: Vec<std::ffi::OsString> = Vec::new();
    let mut out = loop {
        match std::fs::symlink_metadata(existing) {
            Ok(meta) if meta.file_type().is_symlink() => {
                break std::fs::canonicalize(existing).map_err(|e| {
                    format!(
                        "{}: refusing dangling or cyclic symlink: {e}",
                        existing.display()
                    )
                })?;
            }
            Ok(_) => {
                break std::fs::canonicalize(existing)
                    .map_err(|e| format!("{}: canonicalize failed: {e}", existing.display()))?;
            }
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
                let name = existing
                    .file_name()
                    .ok_or_else(|| format!("{}: no existing ancestor", path.display()))?;
                suffix.push(name.to_os_string());
                existing = existing
                    .parent()
                    .ok_or_else(|| format!("{}: no existing ancestor", path.display()))?;
            }
            Err(e) => {
                return Err(format!(
                    "{}: symlink_metadata failed: {e}",
                    existing.display()
                ));
            }
        }
    };
    for part in suffix.into_iter().rev() {
        match part.to_str() {
            Some(".") => {}
            Some("..") => {
                out.pop();
            }
            _ => out.push(part),
        }
    }
    Ok(out)
}

/// Reject identical, symlink-equivalent, or parent/child-overlapping roots in
/// either direction so private raw/full files can never land inside the public tree.
fn ensure_isolated_roots(public_root: &Path, private_root: &Path) -> Result<(), String> {
    let pub_c = canonicalize_for_isolation(public_root)?;
    let priv_c = canonicalize_for_isolation(private_root)?;
    if pub_c == priv_c {
        return Err("private output dir must differ from public ledger root".to_string());
    }
    if priv_c.starts_with(&pub_c) {
        return Err("private output dir must not be nested inside public ledger root".to_string());
    }
    if pub_c.starts_with(&priv_c) {
        return Err("public ledger root must not be nested inside private output dir".to_string());
    }
    Ok(())
}

/// Build the strict allowlisted public metadata record from an already-verified
/// full snapshot record (used for deterministic partial-write recovery).
fn metadata_from_full(full_snapshot: &Value) -> Result<Value, String> {
    let serialized = serde_json::to_vec(full_snapshot).map_err(|e| e.to_string())?;
    let val = &full_snapshot["validation"];
    let rejected_count = val["rejected"]
        .as_u64()
        .ok_or("full snapshot missing validation.rejected count")?;
    let asset_count = val["assets"]
        .as_u64()
        .ok_or("full snapshot missing validation.assets count")?;
    let chain_count = val["chains"]
        .as_u64()
        .ok_or("full snapshot missing validation.chains count")?;
    let status = val["status"]
        .as_str()
        .ok_or("full snapshot missing validation.status")?;
    Ok(json!({
        "schema_version": full_snapshot["schema_version"],
        "source": full_snapshot["source"],
        "date": full_snapshot["date"],
        "retrieved_at": full_snapshot["retrieved_at"],
        "endpoints": full_snapshot["endpoints"],
        "assets_raw_sha256": full_snapshot["assets_raw_sha256"],
        "chains_raw_sha256": full_snapshot["chains_raw_sha256"],
        "normalized_sha256": sha256_hex(&serialized),
        "validation": {
            "status": status,
            "asset_count": asset_count,
            "chain_count": chain_count,
            "rejected_count": rejected_count,
        },
        "rejected_count": rejected_count,
    }))
}

/// Verify both public metadata and private full/raw storage for `today`.
/// - Neither exists -> `Ok(false)` (caller collects).
/// - Both exist -> verifies private raw/re-parse and full public metadata record equality (`Ok(true)`).
/// - Public exists, private missing -> fail closed (`Err`).
/// - Private exists, public missing -> verify private, repair public deterministically (`Ok(true)`).
pub fn check_or_repair_existing_day(
    public_root: &Path,
    private_root: &Path,
    today: &str,
    now: EpochMs,
) -> Result<bool, String> {
    ensure_isolated_roots(public_root, private_root)?;
    let meta_dir = public_root.join(METADATA_DIR);
    let priv_dir = private_root.join(DIR);
    let pub_rec = read_jsonl(&meta_dir)?
        .into_iter()
        .find(|r| r["date"].as_str() == Some(today));
    let priv_rec = read_jsonl(&priv_dir)?
        .into_iter()
        .find(|r| r["date"].as_str() == Some(today));

    match (pub_rec, priv_rec) {
        (None, None) => Ok(false),
        (Some(_), None) => Err(format!(
            "{today}: partial state — public metadata exists but private snapshot is missing"
        )),
        (None, Some(full)) => {
            verify_snapshot(private_root, &full)?;
            let meta = metadata_from_full(&full)?;
            append_jsonl(&meta_dir, now, &[meta])?;
            Ok(true)
        }
        (Some(meta), Some(full)) => {
            verify_snapshot(private_root, &full)?;
            let expected_meta = metadata_from_full(&full)?;
            if meta != expected_meta {
                return Err(format!(
                    "{today}: public metadata record does not match private snapshot"
                ));
            }
            Ok(true)
        }
    }
}

/// Write raw bodies + full normalized snapshot exclusively to `private_root`,
/// verify them against the raw hashes and re-parse, and write only metadata to
/// `public_root/context/defillama-stablecoins/metadata/<YYYY-MM>.jsonl`.
pub fn write_split_snapshot(
    public_root: &Path,
    private_root: &Path,
    now: EpochMs,
    assets_body: &[u8],
    chains_body: &[u8],
    assets: &AssetsParse,
    chains: &[ChainAggregate],
) -> Result<Value, String> {
    ensure_isolated_roots(public_root, private_root)?;
    store_raw(private_root, assets_body)?;
    store_raw(private_root, chains_body)?;
    let full = snapshot(now, assets_body, chains_body, assets, chains);
    verify_snapshot(private_root, &full)?;
    let meta = metadata_snapshot(now, assets_body, chains_body, &full, assets, chains)?;
    let today = day(now);
    let priv_dir = private_root.join(DIR);
    if !read_jsonl(&priv_dir)?
        .iter()
        .any(|r| r["date"].as_str() == Some(today.as_str()))
    {
        append_jsonl(&priv_dir, now, &[full])?;
    }
    append_jsonl(
        &public_root.join(METADATA_DIR),
        now,
        std::slice::from_ref(&meta),
    )?;
    Ok(meta)
}

#[derive(Debug, PartialEq, Eq)]
enum Command {
    Verify(PathBuf),
    Collect {
        private_root: PathBuf,
        public_root: PathBuf,
    },
}

const USAGE: &str =
    "usage: cpx-context --private-out <private-root> <public-ledger-root> | cpx-context verify <private-root>";

fn parse_args(args: &[String]) -> Result<Command, String> {
    match args {
        [cmd, root] if cmd == "verify" => Ok(Command::Verify(PathBuf::from(root))),
        [flag, priv_root, pub_root] if flag == "--private-out" => {
            if priv_root.is_empty() || pub_root.is_empty() {
                return Err(USAGE.to_string());
            }
            Ok(Command::Collect {
                private_root: PathBuf::from(priv_root),
                public_root: PathBuf::from(pub_root),
            })
        }
        _ => Err(USAGE.to_string()),
    }
}

fn health(root: &Path, now: EpochMs, status: &str, error: &str) -> Result<(), String> {
    log_event(
        root,
        now,
        json!({"at": iso_utc(now), "type": "source_health", "source": defillama::SOURCE,
               "status": status, "error": error}),
    )
}

fn run() -> Result<Outcome, String> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let (private_root, public_root) = match parse_args(&args)? {
        Command::Verify(root) => {
            let n = verify_all(&root)?;
            println!("defillama: verified {n} snapshots against their raw bodies");
            return Ok(Outcome::Stored);
        }
        Command::Collect {
            private_root,
            public_root,
        } => (private_root, public_root),
    };
    ensure_isolated_roots(&public_root, &private_root)?;
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|e| e.to_string())?
        .as_millis() as EpochMs;
    collect(
        &HttpTransport::default(),
        &public_root,
        &private_root,
        now,
        Duration::from_secs(5),
    )
}

fn collect<T: Transport>(
    t: &T,
    public_root: &Path,
    private_root: &Path,
    now: EpochMs,
    backoff: Duration,
) -> Result<Outcome, String> {
    let today = day(now);
    if check_or_repair_existing_day(public_root, private_root, &today, now)? {
        println!("defillama: snapshot pair for {today} verified (already stored)");
        return Ok(Outcome::Stored);
    }
    let (assets_body, chains_body) = match defillama::fetch_raw(t, backoff) {
        Ok(b) => b,
        Err(e) => {
            health(public_root, now, "unavailable", &e.to_string())?;
            return Ok(Outcome::ProviderFailure("unavailable"));
        }
    };
    let parsed = defillama::parse_assets(&assets_body)
        .and_then(|a| defillama::parse_chains(&chains_body).map(|c| (a, c)));
    let (assets, chains) = match parsed {
        Ok(p) => p,
        Err(e) => {
            health(public_root, now, "invalid_response", &e.to_string())?;
            return Ok(Outcome::ProviderFailure("invalid_response"));
        }
    };
    if !assets.rejected.is_empty() {
        health(
            public_root,
            now,
            "partial",
            &format!("{} assets rejected", assets.rejected.len()),
        )?;
    }
    write_split_snapshot(
        public_root,
        private_root,
        now,
        &assets_body,
        &chains_body,
        &assets,
        &chains,
    )?;
    println!(
        "defillama: {today} stored {} assets ({} rejected), {} chains (raw/full private, metadata public)",
        assets.assets.len(),
        assets.rejected.len(),
        chains.len()
    );
    Ok(Outcome::Stored)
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

    /// Both endpoints answer with `body`, or fail when it is `None`.
    struct FixedTransport(Option<&'static [u8]>);

    impl Transport for FixedTransport {
        fn post_json(&self, _: &str, _: &Value) -> Result<Vec<u8>, cpx_ingest::IngestError> {
            unreachable!("DeFiLlama is read with GET")
        }
        fn get(&self, _: &str) -> Result<Vec<u8>, cpx_ingest::IngestError> {
            self.0
                .map(<[u8]>::to_vec)
                .ok_or_else(|| cpx_ingest::IngestError::Transport("down".into()))
        }
    }

    #[test]
    fn provider_failure_is_not_success_and_leaves_no_public_metadata() {
        for (tag, body, category) in [
            ("down", None, "unavailable"),
            ("garbage", Some(&b"SECRET-RAW"[..]), "invalid_response"),
        ] {
            let public = temp_root(&format!("{tag}-pub"));
            let private = temp_root(&format!("{tag}-priv"));
            let outcome = collect(
                &FixedTransport(body),
                &public,
                &private,
                1_797_703_200_000,
                Duration::ZERO,
            )
            .unwrap();
            assert_eq!(outcome, Outcome::ProviderFailure(category));
            assert!(!public.join(METADATA_DIR).exists());
            assert!(!private.join(DIR).exists());
        }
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

    fn assert_no_forbidden_keys(v: &Value) {
        const FORBIDDEN: &[&str] = &[
            "assets",
            "chains",
            "raw",
            "peggedAssets",
            "chainCirculating",
        ];
        match v {
            Value::Object(map) => {
                for (k, val) in map {
                    assert!(
                        !FORBIDDEN.contains(&k.as_str()),
                        "forbidden key {k:?} leaked into public metadata"
                    );
                    assert_no_forbidden_keys(val);
                }
            }
            Value::Array(items) => {
                for item in items {
                    assert_no_forbidden_keys(item);
                }
            }
            _ => {}
        }
    }

    #[test]
    fn split_mode_writes_raw_private_only_and_metadata_only_public() {
        let pub_root = temp_root("split-pub");
        let priv_root = temp_root("split-priv");
        let a = defillama::parse_assets(ASSETS).unwrap();
        let c = defillama::parse_chains(CHAINS).unwrap();
        let now = 1_797_703_200_000;
        let meta =
            write_split_snapshot(&pub_root, &priv_root, now, ASSETS, CHAINS, &a, &c).unwrap();

        assert_no_forbidden_keys(&meta);
        assert_eq!(meta["validation"]["status"], "OK");
        assert_eq!(meta["validation"]["asset_count"], 3);
        assert_eq!(meta["validation"]["chain_count"], 3);
        assert_eq!(meta["validation"]["rejected_count"], 0);
        assert_eq!(meta["rejected_count"], 0);
        assert_eq!(meta["assets_raw_sha256"], sha256_hex(ASSETS));
        assert_eq!(meta["chains_raw_sha256"], sha256_hex(CHAINS));

        // Private root holds raw archives and full normalized snapshot, and passes verify_all.
        assert_eq!(verify_all(&priv_root).unwrap(), 1);
        assert!(priv_root.join(raw_rel(&sha256_hex(ASSETS))).exists());
        assert!(priv_root.join(raw_rel(&sha256_hex(CHAINS))).exists());
        let priv_snaps = read_jsonl(&priv_root.join(DIR)).unwrap();
        assert_eq!(priv_snaps.len(), 1);
        assert_eq!(
            meta["normalized_sha256"],
            sha256_hex(&serde_json::to_vec(&priv_snaps[0]).unwrap())
        );

        // Public root holds ONLY metadata/2026-12.jsonl — no raw dir, no full snapshot JSONL.
        assert!(!pub_root.join(RAW_DIR).exists());
        assert!(!pub_root.join(DIR).join("2026-12.jsonl").exists());
        let pub_meta = read_jsonl(&pub_root.join(METADATA_DIR)).unwrap();
        assert_eq!(pub_meta.len(), 1);
        assert_no_forbidden_keys(&pub_meta[0]);
        assert_eq!(pub_meta[0], meta);
    }

    #[test]
    fn legacy_single_arg_and_same_dir_are_rejected() {
        assert!(parse_args(&["ledger".into()]).is_err());
        assert!(parse_args(&["--private-out".into(), "".into(), "ledger".into()]).is_err());
        assert!(parse_args(&["--private-out".into(), "priv".into()]).is_err());
        assert_eq!(
            parse_args(&["verify".into(), "priv".into()]).unwrap(),
            Command::Verify(PathBuf::from("priv"))
        );
        assert_eq!(
            parse_args(&["--private-out".into(), "priv".into(), "pub".into()]).unwrap(),
            Command::Collect {
                private_root: PathBuf::from("priv"),
                public_root: PathBuf::from("pub"),
            }
        );

        let same = temp_root("same-dir");
        let a = defillama::parse_assets(ASSETS).unwrap();
        let c = defillama::parse_chains(CHAINS).unwrap();
        let err = write_split_snapshot(&same, &same, 1_797_703_200_000, ASSETS, CHAINS, &a, &c)
            .unwrap_err();
        assert!(err.contains("must differ"), "{err}");
        assert!(!same.join(RAW_DIR).exists());
        assert!(!same.join(METADATA_DIR).exists());
    }

    #[test]
    fn overlapping_symlink_and_nonexistent_nested_roots_are_rejected() {
        let base = temp_root("overlap");
        let pub_root = base.join("public");
        std::fs::create_dir_all(&pub_root).unwrap();
        let priv_inside_existing = pub_root.join("private");
        std::fs::create_dir_all(&priv_inside_existing).unwrap();
        let priv_inside_missing = pub_root.join("missing/nested/private");
        let pub_dot = pub_root.join(".");
        let pub_parent_of_priv = base.join("private_parent");
        std::fs::create_dir_all(pub_parent_of_priv.join("public_child")).unwrap();
        let pub_child = pub_parent_of_priv.join("public_child");

        let a = defillama::parse_assets(ASSETS).unwrap();
        let c = defillama::parse_chains(CHAINS).unwrap();
        let now = 1_797_703_200_000;

        for (label, p, r) in [
            ("dot", pub_root.as_path(), pub_dot.as_path()),
            (
                "priv_in_pub",
                pub_root.as_path(),
                priv_inside_existing.as_path(),
            ),
            (
                "missing_priv_in_pub",
                pub_root.as_path(),
                priv_inside_missing.as_path(),
            ),
            (
                "pub_in_priv",
                pub_child.as_path(),
                pub_parent_of_priv.as_path(),
            ),
        ] {
            let err = write_split_snapshot(p, r, now, ASSETS, CHAINS, &a, &c).unwrap_err();
            assert!(
                err.contains("must differ") || err.contains("must not be nested"),
                "{label}: unexpected err {err}"
            );
            assert!(
                !p.join(RAW_DIR).exists(),
                "{label}: raw dir leaked into public"
            );
        }

        #[cfg(unix)]
        {
            let link = base.join("priv-symlink");
            std::os::unix::fs::symlink(&pub_root, &link).unwrap();
            let err =
                write_split_snapshot(&pub_root, &link, now, ASSETS, CHAINS, &a, &c).unwrap_err();
            assert!(err.contains("must differ"), "symlink: {err}");
            assert!(!pub_root.join(RAW_DIR).exists());

            let link_child = link.join("nonexistent-child");
            let err2 = write_split_snapshot(&pub_root, &link_child, now, ASSETS, CHAINS, &a, &c)
                .unwrap_err();
            assert!(err2.contains("must not be nested"), "symlink child: {err2}");
        }
    }

    #[test]
    fn partial_write_detection_and_deterministic_recovery() {
        let now = 1_797_703_200_000;
        let today = day(now);
        let a = defillama::parse_assets(ASSETS).unwrap();
        let c = defillama::parse_chains(CHAINS).unwrap();

        // Case 1: neither exists -> Ok(false).
        let pub1 = temp_root("pw-pub1");
        let priv1 = temp_root("pw-priv1");
        assert!(!check_or_repair_existing_day(&pub1, &priv1, &today, now).unwrap());

        // Case 2: complete pair -> Ok(true).
        let meta = write_split_snapshot(&pub1, &priv1, now, ASSETS, CHAINS, &a, &c).unwrap();
        assert!(check_or_repair_existing_day(&pub1, &priv1, &today, now).unwrap());

        // Case 3: public metadata exists, private missing -> fail closed.
        let priv_empty = temp_root("pw-priv-empty");
        let err = check_or_repair_existing_day(&pub1, &priv_empty, &today, now).unwrap_err();
        assert!(err.contains("partial state"), "{err}");

        // Case 4: private exists & verifies, public metadata missing -> repaired deterministically.
        let pub_empty = temp_root("pw-pub-empty");
        assert!(check_or_repair_existing_day(&pub_empty, &priv1, &today, now).unwrap());
        let repaired = read_jsonl(&pub_empty.join(METADATA_DIR)).unwrap();
        assert_eq!(repaired.len(), 1);
        assert_eq!(repaired[0], meta);
        assert_no_forbidden_keys(&repaired[0]);

        // Case 5: both exist, public normalized_sha256 tampered -> fail closed.
        let pub_bad = temp_root("pw-pub-bad");
        let mut bad_meta = meta.clone();
        bad_meta["normalized_sha256"] = json!("0".repeat(64));
        append_jsonl(&pub_bad.join(METADATA_DIR), now, &[bad_meta]).unwrap();
        let err = check_or_repair_existing_day(&pub_bad, &priv1, &today, now).unwrap_err();
        assert!(err.contains("does not match private snapshot"), "{err}");
    }

    #[cfg(unix)]
    #[test]
    fn dangling_and_cyclic_symlinks_fail_closed_in_write_and_recovery() {
        let base = temp_root("dangling");
        let pub_root = base.join("public");
        std::fs::create_dir_all(&pub_root).unwrap();
        let target_in_pub = pub_root.join("future-private");
        let dangling_leaf = base.join("dangling-leaf");
        std::os::unix::fs::symlink(&target_in_pub, &dangling_leaf).unwrap();
        let dangling_intermediate = dangling_leaf.join("nested/dir");

        let loop_a = base.join("loop-a");
        let loop_b = base.join("loop-b");
        std::os::unix::fs::symlink(&loop_b, &loop_a).unwrap();
        std::os::unix::fs::symlink(&loop_a, &loop_b).unwrap();

        let a = defillama::parse_assets(ASSETS).unwrap();
        let c = defillama::parse_chains(CHAINS).unwrap();
        let now = 1_797_703_200_000;
        let today = day(now);

        for (label, priv_path) in [
            ("dangling_leaf", dangling_leaf.as_path()),
            ("dangling_intermediate", dangling_intermediate.as_path()),
            ("symlink_loop", loop_a.as_path()),
        ] {
            let err_w = write_split_snapshot(&pub_root, priv_path, now, ASSETS, CHAINS, &a, &c)
                .unwrap_err();
            assert!(
                err_w.contains("dangling or cyclic symlink"),
                "{label} write: {err_w}"
            );
            let err_r =
                check_or_repair_existing_day(&pub_root, priv_path, &today, now).unwrap_err();
            assert!(
                err_r.contains("dangling or cyclic symlink"),
                "{label} recovery: {err_r}"
            );
            assert!(!pub_root.join(RAW_DIR).exists(), "{label}: raw dir created");
            assert!(
                !pub_root.join(METADATA_DIR).exists(),
                "{label}: metadata dir created"
            );
        }

        // Target created after rejected validation must still be rejected as nested inside pub_root.
        std::fs::create_dir_all(&target_in_pub).unwrap();
        let err_after =
            write_split_snapshot(&pub_root, &dangling_leaf, now, ASSETS, CHAINS, &a, &c)
                .unwrap_err();
        assert!(err_after.contains("must not be nested"), "{err_after}");
        let err_after_r =
            check_or_repair_existing_day(&pub_root, &dangling_leaf, &today, now).unwrap_err();
        assert!(err_after_r.contains("must not be nested"), "{err_after_r}");
        assert!(!target_in_pub.join(RAW_DIR).exists());
        assert!(!pub_root.join(RAW_DIR).exists());
        assert!(!pub_root.join(METADATA_DIR).exists());
    }

    #[test]
    fn both_present_rejects_any_public_metadata_mismatch_preserving_norm_sha() {
        let now = 1_797_703_200_000;
        let today = day(now);
        let a = defillama::parse_assets(ASSETS).unwrap();
        let c = defillama::parse_chains(CHAINS).unwrap();

        let pub_orig = temp_root("bp-pub-orig");
        let priv_root = temp_root("bp-priv");
        let meta =
            write_split_snapshot(&pub_orig, &priv_root, now, ASSETS, CHAINS, &a, &c).unwrap();
        let priv_file = priv_root.join(DIR).join("2026-12.jsonl");
        let priv_bytes_before = std::fs::read(&priv_file).unwrap();

        let mut cases: Vec<(&str, Value)> = Vec::new();
        for (label, mutate) in [
            (
                "schema_version",
                Box::new(|m: &mut Value| m["schema_version"] = json!(2)) as Box<dyn Fn(&mut Value)>,
            ),
            (
                "source",
                Box::new(|m: &mut Value| m["source"] = json!("tampered-source")),
            ),
            (
                "retrieved_at",
                Box::new(|m: &mut Value| m["retrieved_at"] = json!("2026-12-19T00:00:00Z")),
            ),
            (
                "endpoints",
                Box::new(|m: &mut Value| m["endpoints"] = json!(["https://example.invalid"])),
            ),
            (
                "assets_raw_sha256",
                Box::new(|m: &mut Value| m["assets_raw_sha256"] = json!("a".repeat(64))),
            ),
            (
                "chains_raw_sha256",
                Box::new(|m: &mut Value| m["chains_raw_sha256"] = json!("b".repeat(64))),
            ),
            (
                "rejected_count",
                Box::new(|m: &mut Value| m["rejected_count"] = json!(99)),
            ),
            (
                "validation_status",
                Box::new(|m: &mut Value| m["validation"]["status"] = json!("PARTIAL")),
            ),
            (
                "validation_asset_count",
                Box::new(|m: &mut Value| m["validation"]["asset_count"] = json!(999)),
            ),
            (
                "validation_chain_count",
                Box::new(|m: &mut Value| m["validation"]["chain_count"] = json!(999)),
            ),
            (
                "validation_rejected_count",
                Box::new(|m: &mut Value| m["validation"]["rejected_count"] = json!(99)),
            ),
            (
                "missing_validation",
                Box::new(|m: &mut Value| {
                    m.as_object_mut().unwrap().remove("validation");
                }),
            ),
            (
                "missing_endpoints",
                Box::new(|m: &mut Value| {
                    m.as_object_mut().unwrap().remove("endpoints");
                }),
            ),
            (
                "extra_raw_field",
                Box::new(|m: &mut Value| m["raw"] = json!({"assets": "leak"})),
            ),
            (
                "extra_assets_field",
                Box::new(|m: &mut Value| m["assets"] = json!([])),
            ),
        ] {
            let mut bad = meta.clone();
            mutate(&mut bad);
            // Preserve normalized_sha256 on every mutation case.
            assert_eq!(
                bad["normalized_sha256"], meta["normalized_sha256"],
                "{label}"
            );
            cases.push((label, bad));
        }

        for (label, bad) in cases {
            let pub_bad = temp_root(&format!("bp-bad-{label}"));
            append_jsonl(&pub_bad.join(METADATA_DIR), now, &[bad]).unwrap();
            let meta_file = pub_bad.join(METADATA_DIR).join("2026-12.jsonl");
            let before_bytes = std::fs::read(&meta_file).unwrap();

            let err = check_or_repair_existing_day(&pub_bad, &priv_root, &today, now).unwrap_err();
            assert!(
                err.contains("public metadata record does not match private snapshot"),
                "{label}: unexpected err {err}"
            );
            let after_bytes = std::fs::read(&meta_file).unwrap();
            assert_eq!(
                before_bytes, after_bytes,
                "{label}: public metadata file was modified"
            );
            assert_eq!(
                priv_bytes_before,
                std::fs::read(&priv_file).unwrap(),
                "{label}: private snapshot file was modified"
            );
        }
    }
}
