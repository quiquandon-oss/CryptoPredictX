//! Kraken public market data: REST OHLC, AssetPairs and the downloadable
//! OHLCVT history files. No API key. Used for historical backfill and
//! independent validation (QUI-35).
//!
//! Documented contract:
//! - `GET /0/public/OHLC?pair=<altname>&interval=15&since=<unix s>` ->
//!   `{"error":[],"result":{"<pair key>":[[time,open,high,low,close,vwap,volume,count],..],"last":<s>}}`.
//!   `time` is the interval start in seconds. At most 720 bars. The last bar
//!   is the current, not-yet-committed frame: it is always removed here.
//! - `GET /0/public/AssetPairs` -> `{"error":[],"result":{"<pair key>":{"altname":..,"wsname":..,"base":..,"quote":..}}}`.
//! - Downloadable OHLCVT file `<PAIR>_15.csv`: `timestamp,open,high,low,close,volume,trades`,
//!   no header, timestamp in seconds. An interval with no trades has no row:
//!   that is a gap, never filled.

use crate::source::SourceCandle;
use crate::transport::Transport;
use crate::IngestError;
use cpx_core::EpochMs;
use serde_json::Value;

pub const API_BASE: &str = "https://api.kraken.com/0/public";
pub const SOURCE: &str = "kraken";
pub const MAX_OHLC_BARS: usize = 720;

/// Kraken REST `altname` for each asset against USD.
///
/// Kraken names Bitcoin "XBT". Pair coverage is confirmed at run time with
/// [`resolve_pair`]; an asset with no pair is reported as not covered, not
/// replaced by another market.
pub fn usd_altname(asset: &str) -> Option<&'static str> {
    match asset {
        "BTC" => Some("XBTUSD"),
        "ETH" => Some("ETHUSD"),
        "LINK" => Some("LINKUSD"),
        "SOL" => Some("SOLUSD"),
        "HYPE" => Some("HYPEUSD"),
        _ => None,
    }
}

fn body_json(body: &[u8]) -> Result<Value, IngestError> {
    let v: Value =
        serde_json::from_slice(body).map_err(|e| IngestError::Parse(format!("kraken: {e}")))?;
    match v.get("error").and_then(Value::as_array) {
        Some(e) if e.is_empty() => Ok(v),
        Some(e) => Err(IngestError::Parse(format!("kraken error: {e:?}"))),
        None => Err(IngestError::Parse("kraken: no error array".into())),
    }
}

/// Find the result key for an `altname` in an AssetPairs response.
/// Returns `Ok(None)` if Kraken lists no such pair.
pub fn resolve_pair(asset_pairs_body: &[u8], altname: &str) -> Result<Option<String>, IngestError> {
    let v = body_json(asset_pairs_body)?;
    let result = v
        .get("result")
        .and_then(Value::as_object)
        .ok_or_else(|| IngestError::Parse("AssetPairs: no result object".into()))?;
    let hits: Vec<&String> = result
        .iter()
        .filter(|(_, p)| p.get("altname").and_then(Value::as_str) == Some(altname))
        .map(|(k, _)| k)
        .collect();
    match hits.len() {
        0 => Ok(None),
        1 => Ok(Some(hits[0].clone())),
        n => Err(IngestError::Mapping(format!(
            "{altname}: {n} Kraken pairs match"
        ))),
    }
}

fn text(v: &Value, what: &str) -> Result<String, IngestError> {
    match v {
        Value::String(s) => Ok(s.clone()),
        _ => Err(IngestError::Parse(format!(
            "OHLC {what}: expected decimal text"
        ))),
    }
}

/// Parse an OHLC response for one pair. Removes the uncommitted last bar.
/// Returns the bars and the `last` cursor (seconds) for the next call.
pub fn parse_ohlc(
    body: &[u8],
    interval_ms: EpochMs,
) -> Result<(Vec<SourceCandle>, i64), IngestError> {
    let v = body_json(body)?;
    let result = v
        .get("result")
        .and_then(Value::as_object)
        .ok_or_else(|| IngestError::Parse("OHLC: no result object".into()))?;
    let last = result
        .get("last")
        .and_then(Value::as_i64)
        .ok_or_else(|| IngestError::Parse("OHLC: no last cursor".into()))?;
    let series: Vec<(&String, &Value)> = result.iter().filter(|(k, _)| *k != "last").collect();
    if series.len() != 1 {
        return Err(IngestError::Parse(format!(
            "OHLC: {} series, expected 1",
            series.len()
        )));
    }
    let rows = series[0]
        .1
        .as_array()
        .ok_or_else(|| IngestError::Parse("OHLC: series is not an array".into()))?;
    if rows.len() > MAX_OHLC_BARS {
        return Err(IngestError::Parse(format!(
            "OHLC: {} bars exceed 720",
            rows.len()
        )));
    }
    let committed = rows.len().saturating_sub(1);
    let mut out = Vec::with_capacity(committed);
    for r in &rows[..committed] {
        let a = r
            .as_array()
            .filter(|a| a.len() == 8)
            .ok_or_else(|| IngestError::Parse("OHLC row: expected 8 fields".into()))?;
        let secs = a[0]
            .as_i64()
            .ok_or_else(|| IngestError::Parse("OHLC time: expected integer seconds".into()))?;
        let t = secs * 1000;
        if t.rem_euclid(interval_ms) != 0 {
            return Err(IngestError::Parse(format!(
                "OHLC time {secs}: not on the grid"
            )));
        }
        out.push(SourceCandle::new(
            t,
            &text(&a[1], "open")?,
            &text(&a[2], "high")?,
            &text(&a[3], "low")?,
            &text(&a[4], "close")?,
            &text(&a[6], "volume")?,
            a[7].as_i64(),
        )?);
    }
    Ok((out, last))
}

/// Parse a downloadable OHLCVT CSV file (`timestamp,open,high,low,close,volume,trades`).
/// Fails on the first malformed line, with its line number.
pub fn parse_ohlcvt_csv(
    text: &str,
    interval_ms: EpochMs,
) -> Result<Vec<SourceCandle>, IngestError> {
    let mut out = Vec::new();
    for (n, line) in text.lines().enumerate() {
        let line = line.trim_end_matches('\r');
        if line.is_empty() {
            continue;
        }
        let f: Vec<&str> = line.split(',').collect();
        let bad = |m: &str| IngestError::Parse(format!("OHLCVT line {}: {m}", n + 1));
        if f.len() != 7 {
            return Err(bad("expected 7 fields"));
        }
        let secs: i64 = f[0].parse().map_err(|_| bad("bad timestamp"))?;
        let t = secs * 1000;
        if t.rem_euclid(interval_ms) != 0 {
            return Err(bad("timestamp not on the grid"));
        }
        let trades: i64 = f[6].parse().map_err(|_| bad("bad trade count"))?;
        out.push(
            SourceCandle::new(t, f[1], f[2], f[3], f[4], f[5], Some(trades))
                .map_err(|e| bad(&e.to_string()))?,
        );
    }
    Ok(out)
}

pub fn ohlc_url(altname: &str, interval_min: u32, since_s: Option<i64>) -> String {
    match since_s {
        Some(s) => format!("{API_BASE}/OHLC?pair={altname}&interval={interval_min}&since={s}"),
        None => format!("{API_BASE}/OHLC?pair={altname}&interval={interval_min}"),
    }
}

pub fn asset_pairs_url() -> String {
    format!("{API_BASE}/AssetPairs")
}

/// Fetch recent committed 15-minute bars (at most 719) for one pair.
pub fn fetch_ohlc_15m<T: Transport>(
    t: &T,
    altname: &str,
    since_s: Option<i64>,
) -> Result<(Vec<SourceCandle>, i64), IngestError> {
    let body = t.get(&ohlc_url(altname, 15, since_s))?;
    parse_ohlc(&body, cpx_core::INTERVAL_15M_MS)
}

#[cfg(test)]
mod tests {
    use super::*;
    use cpx_core::INTERVAL_15M_MS as I;

    // Synthetic fixtures in the documented format. This session cannot reach
    // api.kraken.com; the owner confirmed this is not a blocker (QUI-34).
    const OHLC: &str = r#"{"error":[],"result":{"XXBTZUSD":[
        [1765584000,"90000.0","90100.5","89950.1","90050.0","90020.3","1.25000000",42],
        [1765584900,"90050.0","90200.0","90000.0","90150.0","90110.0","0.75000000",17],
        [1765586700,"90150.0","90160.0","90140.0","90155.0","90150.0","0.01000000",1]
      ],"last":1765585800}}"#;

    #[test]
    fn ohlc_drops_uncommitted_bar_and_keeps_text() {
        let (bars, last) = parse_ohlc(OHLC.as_bytes(), I).unwrap();
        assert_eq!(bars.len(), 2);
        assert_eq!(bars[0].open_time, 1_765_584_000_000);
        assert_eq!(bars[0].high, "90100.5");
        assert_eq!(bars[0].volume, "1.25000000");
        assert_eq!(bars[0].trades, Some(42));
        assert_eq!(last, 1_765_585_800);
    }

    #[test]
    fn ohlc_errors_are_reported() {
        assert!(parse_ohlc(br#"{"error":["EQuery:Unknown asset pair"]}"#, I).is_err());
        assert!(parse_ohlc(br#"{"result":{}}"#, I).is_err());
        assert!(parse_ohlc(br#"{"error":[],"result":{"A":[],"B":[],"last":1}}"#, I).is_err());
        let off_grid = r#"{"error":[],"result":{"P":[[1765584001,"1","1","1","1","1","1",1],
                           [1765584900,"1","1","1","1","1","1",1]],"last":1}}"#;
        assert!(parse_ohlc(off_grid.as_bytes(), I).is_err());
        let numeric = r#"{"error":[],"result":{"P":[[1765584000,1.0,"1","1","1","1","1",1],
                          [1765584900,"1","1","1","1","1","1",1]],"last":1}}"#;
        assert!(
            parse_ohlc(numeric.as_bytes(), I).is_err(),
            "prices must be decimal text"
        );
    }

    #[test]
    fn csv_parses_and_gaps_are_not_filled() {
        let csv = "1765584000,100.0,101.0,99.5,100.5,12.5,30\r\n\
                   1765586700,100.5,100.9,100.1,100.2,3.1,4\n";
        let bars = parse_ohlcvt_csv(csv, I).unwrap();
        assert_eq!(bars.len(), 2);
        let b = crate::source::validate(bars, I, i64::MAX / 2);
        assert_eq!(b.accepted.len(), 2);
        assert_eq!(b.gaps.len(), 1);
        assert_eq!(b.gaps[0].missing, 2);
    }

    #[test]
    fn csv_reports_line_number() {
        let e = parse_ohlcvt_csv("1765584000,1,1,1,1,1,1\n1765584900,1,1,1\n", I).unwrap_err();
        assert!(e.to_string().contains("line 2"), "{e}");
        assert!(parse_ohlcvt_csv("1765584000,1,1,1,1,1e3,1\n", I).is_err());
        assert!(parse_ohlcvt_csv("1765584001,1,1,1,1,1,1\n", I).is_err());
    }

    #[test]
    fn asset_pairs_resolution() {
        let ap = br#"{"error":[],"result":{
            "XXBTZUSD":{"altname":"XBTUSD","wsname":"XBT/USD","base":"XXBT","quote":"ZUSD"},
            "SOLUSD":{"altname":"SOLUSD","wsname":"SOL/USD","base":"SOL","quote":"ZUSD"}}}"#;
        assert_eq!(
            resolve_pair(ap, "XBTUSD").unwrap().as_deref(),
            Some("XXBTZUSD")
        );
        assert_eq!(resolve_pair(ap, "HYPEUSD").unwrap(), None);
        assert_eq!(usd_altname("BTC"), Some("XBTUSD"));
        assert_eq!(usd_altname("DOGE"), None);
    }

    #[test]
    fn urls() {
        assert_eq!(
            ohlc_url("XBTUSD", 15, Some(5)),
            "https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=15&since=5"
        );
    }
}
