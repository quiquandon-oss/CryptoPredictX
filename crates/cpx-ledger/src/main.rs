//! `cpx-collect <ledger-root> [asset]`
//!
//! Fetch closed 15-minute bars from the Hyperliquid perpetual market and
//! append the new ones to the ledger. Default asset: BTC.
//! First run: backfill `BACKFILL_DAYS`. Later runs: from the last stored bar,
//! with an overlap of `OVERLAP_BARS` so late provider revisions are seen.
//! Exit code 0 also when there is nothing new; non-zero on any fetch,
//! parse or storage error (the workflow then commits nothing).

use cpx_core::{EpochMs, INTERVAL_15M_MS as I};
use cpx_ingest::hyperliquid::{self, Market};
use cpx_ingest::{source, transport::HttpTransport};
use cpx_ledger::{iso_utc, log_event, merge, Ledger};
use serde_json::json;
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};

const SOURCE: &str = "hyperliquid-perp";
const BACKFILL_DAYS: i64 = 30;
const OVERLAP_BARS: i64 = 8;

fn main() {
    if let Err(e) = run() {
        eprintln!("cpx-collect: {e}");
        std::process::exit(1);
    }
}

fn run() -> Result<(), String> {
    let mut args = std::env::args().skip(1);
    let root = PathBuf::from(
        args.next()
            .ok_or("usage: cpx-collect <ledger-root> [asset]")?,
    );
    let asset = args.next().unwrap_or_else(|| "BTC".into());
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|e| e.to_string())?
        .as_millis() as EpochMs;

    let t = HttpTransport::default();
    let inst = hyperliquid::fetch_universe(&t, &[asset.as_str()])
        .map_err(|e| e.to_string())?
        .into_iter()
        .find(|i| i.market == Market::Perp)
        .ok_or_else(|| format!("{asset}: no Hyperliquid perpetual market"))?;

    let ledger = Ledger::new(&root, SOURCE, &asset);
    let stored = ledger.load()?;
    let from = match stored.keys().next_back() {
        Some(last) => last - OVERLAP_BARS * I,
        None => (now - BACKFILL_DAYS * 86_400_000).div_euclid(I) * I,
    };
    let raw =
        hyperliquid::fetch_candles_15m(&t, &inst.coin, from, now + I).map_err(|e| e.to_string())?;
    let batch = source::validate(raw, I, now);
    let m = merge(&stored, &batch.accepted, now);

    ledger.append(&m.append)?;
    let at = iso_utc(now);
    for (old, new) in &m.revisions {
        log_event(
            &root,
            now,
            json!({"at": at, "type": "revision", "source": SOURCE, "asset": asset,
                   "open_time": iso_utc(old.open_time), "stored": old.to_csv(), "provider": new.to_csv()}),
        )?;
    }
    for issue in &batch.issues {
        log_event(
            &root,
            now,
            json!({"at": at, "type": "quality", "source": SOURCE, "asset": asset, "issue": format!("{issue:?}")}),
        )?;
    }
    for g in &batch.gaps {
        log_event(
            &root,
            now,
            json!({"at": at, "type": "gap", "source": SOURCE, "asset": asset, "gap": format!("{g:?}")}),
        )?;
    }
    println!(
        "{asset} {SOURCE}: appended={} unchanged={} revisions={} issues={} gaps={} not_closed={} last={}",
        m.append.len(),
        m.unchanged,
        m.revisions.len(),
        batch.issues.len(),
        batch.gaps.len(),
        batch.not_closed,
        m.append
            .last()
            .or(stored.values().next_back())
            .map(|r| iso_utc(r.open_time))
            .unwrap_or_else(|| "-".into())
    );
    Ok(())
}
