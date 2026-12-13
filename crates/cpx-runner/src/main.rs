//! `cpx-runner` command line.
//!
//!   cpx-runner tick                       one scheduler tick (needs CPX_DATABASE_URL;
//!                                         CPX_SOSOVALUE_API_KEY enables the daily archive)
//!   cpx-runner plan                       print the slot plan for now (no database)
//!   cpx-runner resolve                    print the Hyperliquid instrument mapping (no database)
//!   cpx-runner import-kraken-csv ASSET FILE
//!                                         store a Kraken OHLCVT 15-minute file (needs CPX_DATABASE_URL)
//!
//! Exit codes: 0 done, 1 run failed, 2 usage or configuration error.

use cpx_core::{EpochMs, INTERVAL_15M_MS as I};
use cpx_ingest::transport::HttpTransport;
use cpx_ingest::universe::{ASSETS, ASSET_NAMES};
use cpx_ingest::{hyperliquid, kraken, source};
use cpx_runner::forecast::Unavailable;
use cpx_runner::ingest::INTERVAL_S;
use cpx_runner::pg::PgStore;
use cpx_runner::plan::{plan_tick, DEFAULT_FORECAST_GRACE_MS};
use cpx_runner::store::{Put, RunStatus, Store, Writer};
use cpx_runner::tick::{tick, Config};
use serde_json::json;
use std::process::ExitCode;
use std::time::{SystemTime, UNIX_EPOCH};

fn now_ms() -> EpochMs {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as EpochMs)
        .unwrap_or(0)
}

fn usage() -> ExitCode {
    eprintln!("usage: cpx-runner tick | plan | resolve | import-kraken-csv ASSET FILE");
    ExitCode::from(2)
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let r = match args
        .iter()
        .map(String::as_str)
        .collect::<Vec<_>>()
        .as_slice()
    {
        ["tick"] => cmd_tick(),
        ["plan"] => {
            let p = plan_tick(now_ms(), None, DEFAULT_FORECAST_GRACE_MS);
            println!(
                "ingest_slot={} forecast_slot={:?}",
                p.ingest_slot, p.forecast_slot
            );
            Ok(ExitCode::SUCCESS)
        }
        ["resolve"] => cmd_resolve(),
        ["import-kraken-csv", asset, file] => cmd_import(asset, file),
        _ => return usage(),
    };
    match r {
        Ok(c) => c,
        Err(msg) => {
            eprintln!("cpx-runner: {msg}");
            ExitCode::from(2)
        }
    }
}

fn cmd_tick() -> Result<ExitCode, String> {
    let mut store = PgStore::from_env().map_err(|e| e.to_string())?;
    let t = HttpTransport::default();
    let mut sleep = |d| std::thread::sleep(d);
    // The key is read here and passed on. It is never printed.
    let cfg = Config {
        sosovalue_api_key: std::env::var("CPX_SOSOVALUE_API_KEY").ok(),
        ..Config::default()
    };
    let r = tick(&mut store, &t, &mut Unavailable, &mut sleep, now_ms(), &cfg)
        .map_err(|e| e.to_string())?;
    println!(
        "ingest slot={} claim={:?} status={:?} | skipped_recorded={} | forecast slot={:?} claim={:?} forecasts={} no_predictions={}",
        r.plan.ingest_slot, r.ingest.claim, r.ingest.status, r.skipped_recorded,
        r.plan.forecast_slot, r.forecast.claim, r.forecast.forecasts, r.forecast.no_predictions
    );
    for (asset, src, res) in &r.ingest.instruments {
        match res {
            Ok(x) => println!(
                "  {asset:<5} {src:<17} fetched={} inserted={} unchanged={} revised={} rejected={} gaps={} not_closed={}",
                x.fetched, x.inserted, x.unchanged, x.revised, x.rejected, x.gaps, x.not_closed
            ),
            Err(e) => println!("  {asset:<5} {src:<17} FAILED: {e}"),
        }
    }
    if r.ingest.lease_lost || r.forecast.lease_lost {
        println!("  lease lost: another worker owns a run of this tick (see system_events)");
    }
    if let Some(a) = &r.archive {
        println!(
            "archive_sosovalue_daily slot={} claim={:?} status={:?} not_configured={} lease_lost={}",
            a.slot, a.claim, a.status, a.skipped_not_configured, a.lease_lost
        );
        for (name, res) in &a.datasets {
            match res {
                Ok(x) => println!(
                    "  {name:<8} pages={} inserted={} unchanged={} revised={}",
                    x.pages, x.inserted, x.unchanged, x.revised
                ),
                Err(e) => println!("  {name:<8} FAILED: {e}"),
            }
        }
    }
    Ok(if r.ingest.status == Some(RunStatus::Failed) {
        ExitCode::from(1)
    } else {
        ExitCode::SUCCESS
    })
}

fn cmd_resolve() -> Result<ExitCode, String> {
    let t = HttpTransport::default();
    for i in hyperliquid::fetch_universe(&t, &ASSETS).map_err(|e| e.to_string())? {
        println!(
            "{:<5} {:<17} coin={} token_id={:?}",
            i.asset,
            i.source(),
            i.coin,
            i.base_token_id
        );
    }
    Ok(ExitCode::SUCCESS)
}

fn cmd_import(asset: &str, file: &str) -> Result<ExitCode, String> {
    let pos = ASSETS
        .iter()
        .position(|a| *a == asset)
        .ok_or("asset is not in the universe")?;
    let text = std::fs::read_to_string(file).map_err(|e| format!("{file}: {e}"))?;
    let bars = kraken::parse_ohlcvt_csv(&text, I).map_err(|e| e.to_string())?;
    let b = source::validate(bars, I, now_ms());
    let (Some(first), Some(last)) = (b.accepted.first(), b.accepted.last()) else {
        return Err("no closed bars in file".into());
    };
    let key = format!(
        "import_kraken:{asset}:{}-{}",
        first.open_time, last.open_time
    );
    let mut store = PgStore::from_env().map_err(|e| e.to_string())?;
    // An operator import, not a scheduled run: it has no lease.
    let w = Writer::Manual(&key);
    let ids = store
        .ensure_assets(&[(ASSETS[pos], ASSET_NAMES[pos])])
        .map_err(|e| e.to_string())?;
    let id = ids[asset];
    let (mut ins, mut same, mut rev) = (0, 0, 0);
    for p in store
        .put_candles(id, kraken::SOURCE, INTERVAL_S, &b.accepted, &w)
        .map_err(|e| e.to_string())?
    {
        match p {
            Put::Inserted => ins += 1,
            Put::Unchanged => same += 1,
            Put::Revised => rev += 1,
        }
    }
    for g in &b.gaps {
        store
            .quality_event(Some(id), "candle_gap", &json!({"source": kraken::SOURCE, "from": g.from, "missing": g.missing, "run_key": key}), &w)
            .map_err(|e| e.to_string())?;
    }
    for i in &b.issues {
        store
            .quality_event(
                Some(id),
                "candle_rejected",
                &json!({"source": kraken::SOURCE, "issue": i, "run_key": key}),
                &w,
            )
            .map_err(|e| e.to_string())?;
    }
    println!(
        "{asset}: inserted={ins} unchanged={same} revised={rev} gaps={} rejected={} not_closed={}",
        b.gaps.len(),
        b.issues.len(),
        b.not_closed
    );
    Ok(ExitCode::SUCCESS)
}
