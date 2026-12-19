//! `cpx-report <ledger-root> [asset]`: write `<ledger-root>/summary.json`.

use cpx_core::{EpochMs, INTERVAL_15M_MS as I};
use cpx_ledger::{read_jsonl, report, Ledger};
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};

fn main() {
    if let Err(e) = run() {
        eprintln!("cpx-report: {e}");
        std::process::exit(1);
    }
}

fn run() -> Result<(), String> {
    let mut args = std::env::args().skip(1);
    let root = PathBuf::from(
        args.next()
            .ok_or("usage: cpx-report <ledger-root> [asset]")?,
    );
    let asset = args.next().unwrap_or_else(|| "BTC".into());
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|e| e.to_string())?
        .as_millis() as EpochMs;
    let rows = Ledger::new(&root, "hyperliquid-perp", &asset).load()?;
    let last = rows.values().next_back();
    let forecasts = read_jsonl(&root.join("forecasts").join(&asset))?;
    let outcomes = read_jsonl(&root.join("outcomes").join(&asset))?;
    let s = report::summarize(
        &asset,
        &forecasts,
        &outcomes,
        last.map(|r| (r.open_time + I, r.close.as_str())),
        now,
    );
    let text = serde_json::to_string_pretty(&s).map_err(|e| e.to_string())?;
    std::fs::write(root.join("summary.json"), text + "\n").map_err(|e| e.to_string())?;
    println!(
        "{asset}: summary.json written ({} forecasts, {} outcomes)",
        forecasts.len(),
        outcomes.len()
    );
    Ok(())
}
