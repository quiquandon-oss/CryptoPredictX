//! Manual live check against the public Hyperliquid Info API. Not run in CI.
//! `cargo run -p cpx-ingest --example hyperliquid_live_smoke`

use cpx_ingest::{hyperliquid, source, transport::HttpTransport, universe::ASSETS};
use std::time::{SystemTime, UNIX_EPOCH};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let now = SystemTime::now().duration_since(UNIX_EPOCH)?.as_millis() as i64;
    let t = HttpTransport::default();
    let i = cpx_core::INTERVAL_15M_MS;
    for inst in hyperliquid::fetch_universe(&t, &ASSETS)? {
        let bars = hyperliquid::fetch_candles_15m(&t, &inst.coin, now - 8 * i, now + i)?;
        let b = source::validate(bars, i, now);
        let last = b.accepted.last().map(|c| c.open_time);
        println!(
            "{:<5} {:<17} coin={:<5} accepted={} not_closed={} issues={} gaps={} last_open={:?}",
            inst.asset,
            inst.source(),
            inst.coin,
            b.accepted.len(),
            b.not_closed,
            b.issues.len(),
            b.gaps.len(),
            last
        );
    }
    Ok(())
}
