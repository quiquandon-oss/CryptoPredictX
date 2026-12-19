//! Hyperliquid public Info API (`POST /info`). No API key.
//!
//! Contract used (verified live on 13 Dec 2026, see QUI-34 comment 69868985):
//! - `{"type":"meta"}` -> `{"universe":[{"name":"BTC", "isDelisted"?: bool, ...}]}`.
//!   The perpetual `coin` for `candleSnapshot` is the universe `name`.
//! - `{"type":"spotMeta"}` -> `{"tokens":[{"name","index","tokenId",..}],
//!   "universe":[{"name":"@107","tokens":[base_index, quote_index],..}]}`.
//!   The spot `coin` for `candleSnapshot` is the pair `name` (for example `@107`).
//!   Token references are `index` values, not array positions.
//! - `{"type":"candleSnapshot","req":{"coin","interval","startTime","endTime"}}`
//!   -> `[{"t","T","s","i","o","h","l","c","v","n"}]`. Prices are decimal
//!   text. At most 5,000 bars per response. The newest bar can still be forming.

use crate::source::SourceCandle;
use crate::transport::Transport;
use crate::IngestError;
use cpx_core::EpochMs;
use serde::Deserialize;
use serde_json::{json, Value};

pub const INFO_URL: &str = "https://api.hyperliquid.xyz/info";
/// Maximum bars returned by one `candleSnapshot` call.
pub const MAX_CANDLES_PER_CALL: i64 = 5000;
pub const INTERVAL_15M: &str = "15m";

/// Database `source` value for each market type.
pub const SOURCE_PERP: &str = "hyperliquid_perp";
pub const SOURCE_SPOT: &str = "hyperliquid_spot";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Market {
    Perp,
    Spot,
}

/// One resolved instrument. `coin` is the value to send to `candleSnapshot`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Instrument {
    pub asset: String,
    pub market: Market,
    pub coin: String,
    /// Spot only: base and quote token names and the base token id.
    pub base: Option<String>,
    pub quote: Option<String>,
    pub base_token_id: Option<String>,
}

impl Instrument {
    pub fn source(&self) -> &'static str {
        match self.market {
            Market::Perp => SOURCE_PERP,
            Market::Spot => SOURCE_SPOT,
        }
    }
}

#[derive(Deserialize)]
struct PerpAsset {
    name: String,
    #[serde(default, rename = "isDelisted")]
    is_delisted: bool,
}

#[derive(Deserialize)]
struct Meta {
    universe: Vec<PerpAsset>,
}

#[derive(Deserialize)]
struct SpotToken {
    name: String,
    index: u32,
    #[serde(rename = "tokenId")]
    token_id: String,
}

#[derive(Deserialize)]
struct SpotPair {
    name: String,
    tokens: [u32; 2],
}

#[derive(Deserialize)]
struct SpotMeta {
    tokens: Vec<SpotToken>,
    universe: Vec<SpotPair>,
}

fn parse<T: for<'de> Deserialize<'de>>(what: &str, body: &[u8]) -> Result<T, IngestError> {
    serde_json::from_slice(body).map_err(|e| IngestError::Parse(format!("{what}: {e}")))
}

/// Resolve the perpetual for each asset. Fails closed: each asset must match
/// exactly one listed (not delisted) universe entry.
pub fn resolve_perps(meta_body: &[u8], assets: &[&str]) -> Result<Vec<Instrument>, IngestError> {
    let meta: Meta = parse("meta", meta_body)?;
    assets
        .iter()
        .map(|a| {
            let hits: Vec<&PerpAsset> = meta
                .universe
                .iter()
                .filter(|p| p.name == *a && !p.is_delisted)
                .collect();
            match hits.len() {
                1 => Ok(Instrument {
                    asset: a.to_string(),
                    market: Market::Perp,
                    coin: hits[0].name.clone(),
                    base: None,
                    quote: None,
                    base_token_id: None,
                }),
                0 => Err(IngestError::Mapping(format!("{a}: no listed perpetual"))),
                n => Err(IngestError::Mapping(format!("{a}: {n} perpetuals match"))),
            }
        })
        .collect()
}

/// Resolve one spot pair by exact base and quote token names. Fails closed if
/// a token name is missing or ambiguous, or if the pair is not exactly one.
/// A ticker is never used as a pair name: the pair comes from metadata.
pub fn resolve_spot(
    spot_body: &[u8],
    asset: &str,
    base: &str,
    quote: &str,
) -> Result<Instrument, IngestError> {
    let m: SpotMeta = parse("spotMeta", spot_body)?;
    let one = |name: &str| -> Result<&SpotToken, IngestError> {
        let hits: Vec<&SpotToken> = m.tokens.iter().filter(|t| t.name == name).collect();
        match hits.len() {
            1 => Ok(hits[0]),
            0 => Err(IngestError::Mapping(format!(
                "spot token {name}: not found"
            ))),
            n => Err(IngestError::Mapping(format!(
                "spot token {name}: {n} tokens match"
            ))),
        }
    };
    let b = one(base)?;
    let q = one(quote)?;
    let pairs: Vec<&SpotPair> = m
        .universe
        .iter()
        .filter(|p| p.tokens == [b.index, q.index])
        .collect();
    match pairs.len() {
        1 => Ok(Instrument {
            asset: asset.to_string(),
            market: Market::Spot,
            coin: pairs[0].name.clone(),
            base: Some(base.to_string()),
            quote: Some(quote.to_string()),
            base_token_id: Some(b.token_id.clone()),
        }),
        0 => Err(IngestError::Mapping(format!(
            "{base}/{quote}: no spot pair"
        ))),
        n => Err(IngestError::Mapping(format!(
            "{base}/{quote}: {n} spot pairs match"
        ))),
    }
}

/// The instruments that CryptoPredict X ingests from Hyperliquid:
/// the perpetual for each of the five assets, plus HYPE/USDC spot.
///
/// BTC, ETH and SOL spot on Hyperliquid are wrapped tokens (UBTC, UETH, USOL)
/// and LINK has no spot pair (`LINK0` is a different token). They are not
/// mapped: a wrapped token is not the same asset.
pub fn resolve_universe(
    meta_body: &[u8],
    spot_body: &[u8],
    assets: &[&str],
) -> Result<Vec<Instrument>, IngestError> {
    let mut out = resolve_perps(meta_body, assets)?;
    if assets.contains(&"HYPE") {
        out.push(resolve_spot(spot_body, "HYPE", "HYPE", "USDC")?);
    }
    Ok(out)
}

pub fn meta_request() -> Value {
    json!({"type": "meta"})
}

pub fn spot_meta_request() -> Value {
    json!({"type": "spotMeta"})
}

pub fn candle_request(coin: &str, interval: &str, start: EpochMs, end: EpochMs) -> Value {
    json!({"type": "candleSnapshot",
           "req": {"coin": coin, "interval": interval, "startTime": start, "endTime": end}})
}

/// Split `[from, to)` into request windows of at most `MAX_CANDLES_PER_CALL`
/// bars. `from` is aligned down to the interval grid.
pub fn request_windows(
    from: EpochMs,
    to: EpochMs,
    interval_ms: EpochMs,
) -> Vec<(EpochMs, EpochMs)> {
    let mut out = Vec::new();
    if interval_ms <= 0 || to <= from {
        return out;
    }
    let span = MAX_CANDLES_PER_CALL * interval_ms;
    let mut s = from - from.rem_euclid(interval_ms);
    while s < to {
        let e = (s + span).min(to);
        out.push((s, e - 1));
        s = e;
    }
    out
}

#[derive(Deserialize)]
struct RawCandle {
    t: EpochMs,
    #[serde(rename = "T")]
    close_t: EpochMs,
    s: String,
    i: String,
    o: String,
    h: String,
    l: String,
    c: String,
    v: String,
    n: Option<i64>,
}

/// Parse a `candleSnapshot` response. Every bar must belong to `coin`, use
/// `interval`, and span exactly one interval. Validation of closure and
/// values is done later by [`crate::source::validate`].
pub fn parse_candles(
    body: &[u8],
    coin: &str,
    interval: &str,
    interval_ms: EpochMs,
) -> Result<Vec<SourceCandle>, IngestError> {
    let raw: Vec<RawCandle> = parse("candleSnapshot", body)?;
    if raw.len() as i64 > MAX_CANDLES_PER_CALL {
        return Err(IngestError::Parse(format!(
            "{} bars exceed the cap",
            raw.len()
        )));
    }
    raw.into_iter()
        .map(|r| {
            if r.s != coin || r.i != interval {
                return Err(IngestError::Parse(format!(
                    "bar for {}/{} in a {coin}/{interval} response",
                    r.s, r.i
                )));
            }
            if r.close_t != r.t + interval_ms - 1 {
                return Err(IngestError::Parse(format!(
                    "bar {}: T is not t + interval - 1",
                    r.t
                )));
            }
            SourceCandle::new(r.t, &r.o, &r.h, &r.l, &r.c, &r.v, r.n)
        })
        .collect()
}

pub fn fetch_universe<T: Transport>(
    t: &T,
    assets: &[&str],
) -> Result<Vec<Instrument>, IngestError> {
    let meta = t.post_json(INFO_URL, &meta_request())?;
    let spot = t.post_json(INFO_URL, &spot_meta_request())?;
    resolve_universe(&meta, &spot, assets)
}

/// Fetch 15-minute bars for `coin` with `open_time` in `[from, to)`.
/// The result can contain the still-forming bar; validate before storing.
pub fn fetch_candles_15m<T: Transport>(
    t: &T,
    coin: &str,
    from: EpochMs,
    to: EpochMs,
) -> Result<Vec<SourceCandle>, IngestError> {
    let i = cpx_core::INTERVAL_15M_MS;
    let mut out = Vec::new();
    for (s, e) in request_windows(from, to, i) {
        let body = t.post_json(INFO_URL, &candle_request(coin, INTERVAL_15M, s, e))?;
        out.extend(
            parse_candles(&body, coin, INTERVAL_15M, i)?
                .into_iter()
                .filter(|c| c.open_time >= from && c.open_time < to),
        );
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use cpx_core::INTERVAL_15M_MS as I;

    const META: &[u8] = include_bytes!("../tests/fixtures/hyperliquid_meta.json");
    const SPOT: &[u8] = include_bytes!("../tests/fixtures/hyperliquid_spot_meta.json");

    #[test]
    fn resolves_all_five_perps_from_real_metadata() {
        let p = resolve_perps(META, &crate::universe::ASSETS).unwrap();
        let coins: Vec<&str> = p.iter().map(|i| i.coin.as_str()).collect();
        assert_eq!(coins, ["BTC", "LINK", "ETH", "SOL", "HYPE"]);
        assert!(p.iter().all(|i| i.source() == SOURCE_PERP));
        // A real delisted entry in the same response is refused.
        assert!(matches!(
            resolve_perps(META, &["MATIC"]),
            Err(IngestError::Mapping(_))
        ));
    }

    #[test]
    fn resolves_hype_spot_to_at107() {
        let s = resolve_spot(SPOT, "HYPE", "HYPE", "USDC").unwrap();
        assert_eq!(s.coin, "@107");
        assert_eq!(
            s.base_token_id.as_deref(),
            Some("0x0d01dc56dcaaca66ad901c959b4011ec")
        );
        assert_eq!(s.source(), SOURCE_SPOT);
    }

    #[test]
    fn universe_has_five_perps_and_hype_spot_only() {
        let u = resolve_universe(META, SPOT, &crate::universe::ASSETS).unwrap();
        assert_eq!(u.len(), 6);
        assert_eq!(u.iter().filter(|i| i.market == Market::Spot).count(), 1);
    }

    #[test]
    fn link_has_no_spot_pair_and_link0_is_not_link() {
        assert!(matches!(
            resolve_spot(SPOT, "LINK", "LINK", "USDC"),
            Err(IngestError::Mapping(_))
        ));
    }

    #[test]
    fn fails_closed_on_missing_delisted_or_ambiguous() {
        let meta = br#"{"universe":[{"name":"BTC"},{"name":"ETH","isDelisted":true},
                         {"name":"SOL"},{"name":"SOL"}]}"#;
        assert!(resolve_perps(meta, &["BTC"]).is_ok());
        assert!(matches!(
            resolve_perps(meta, &["ETH"]),
            Err(IngestError::Mapping(_))
        ));
        assert!(matches!(
            resolve_perps(meta, &["SOL"]),
            Err(IngestError::Mapping(_))
        ));
        assert!(matches!(
            resolve_perps(meta, &["HYPE"]),
            Err(IngestError::Mapping(_))
        ));
        let spot = br#"{"tokens":[{"name":"USDC","index":0,"tokenId":"0x0"},
                                   {"name":"HYPE","index":7,"tokenId":"0x7"},
                                   {"name":"HYPE","index":9,"tokenId":"0x9"}],
                        "universe":[{"name":"@1","tokens":[7,0]}]}"#;
        assert!(matches!(
            resolve_spot(spot, "HYPE", "HYPE", "USDC"),
            Err(IngestError::Mapping(_))
        ));
    }

    #[test]
    fn token_references_use_index_not_position() {
        let spot = br#"{"tokens":[{"name":"HYPE","index":150,"tokenId":"0xh"},
                                   {"name":"USDC","index":0,"tokenId":"0xu"}],
                        "universe":[{"name":"@9","tokens":[0,150]},
                                    {"name":"@107","tokens":[150,0]}]}"#;
        assert_eq!(
            resolve_spot(spot, "HYPE", "HYPE", "USDC").unwrap().coin,
            "@107"
        );
    }

    #[test]
    fn windows_respect_the_5000_bar_cap() {
        assert!(request_windows(0, 0, I).is_empty());
        let w = request_windows(7, 12_001 * I, I);
        assert_eq!(w.len(), 3);
        assert_eq!(w[0], (0, 5000 * I - 1));
        assert_eq!(w[2], (10_000 * I, 12_001 * I - 1));
        for (s, e) in &w {
            assert!((e - s + 1) / I <= MAX_CANDLES_PER_CALL);
        }
    }

    fn fixture(name: &str) -> (Vec<u8>, EpochMs) {
        let path = format!("{}/tests/fixtures/{name}", env!("CARGO_MANIFEST_DIR"));
        let v: Value = serde_json::from_slice(&std::fs::read(path).unwrap()).unwrap();
        let now = v["_recorded_at_ms"].as_i64().unwrap();
        (serde_json::to_vec(&v["candles"]).unwrap(), now)
    }

    #[test]
    fn real_snapshot_drops_the_forming_bar() {
        for (file, coin) in [
            ("hyperliquid_candles_HYPE_15m.json", "HYPE"),
            ("hyperliquid_candles_at107_15m.json", "@107"),
        ] {
            let (body, now) = fixture(file);
            let bars = parse_candles(&body, coin, INTERVAL_15M, I).unwrap();
            assert_eq!(bars.len(), 6);
            let last = bars.last().unwrap().open_time;
            assert!(last + I > now, "fixture must contain the forming bar");
            let b = crate::source::validate(bars, I, now);
            assert_eq!(b.not_closed, 1, "{file}");
            assert_eq!(b.accepted.len(), 5, "{file}");
            assert!(b.accepted.iter().all(|c| c.open_time + I <= now));
            assert!(b.issues.is_empty() && b.gaps.is_empty(), "{file}: {b:?}");
        }
    }

    #[test]
    fn rejects_wrong_coin_interval_or_span() {
        let (body, _) = fixture("hyperliquid_candles_HYPE_15m.json");
        assert!(parse_candles(&body, "BTC", INTERVAL_15M, I).is_err());
        assert!(parse_candles(&body, "HYPE", "1h", I).is_err());
        assert!(parse_candles(&body, "HYPE", INTERVAL_15M, 2 * I).is_err());
        assert!(parse_candles(b"{\"error\":1}", "HYPE", INTERVAL_15M, I).is_err());
    }

    struct Fake;
    impl Transport for Fake {
        fn post_json(&self, _url: &str, body: &Value) -> Result<Vec<u8>, IngestError> {
            match body["type"].as_str() {
                Some("meta") => Ok(META.to_vec()),
                Some("spotMeta") => Ok(SPOT.to_vec()),
                Some("candleSnapshot") => {
                    let s = body["req"]["startTime"].as_i64().unwrap();
                    let bars: Vec<Value> = (0..3)
                        .map(|k| {
                            let t = s + k * I;
                            json!({"t": t, "T": t + I - 1, "s": body["req"]["coin"], "i": "15m",
                                   "o": "1.0", "h": "1.2", "l": "0.9", "c": "1.1", "v": "5", "n": 2})
                        })
                        .collect();
                    Ok(serde_json::to_vec(&bars).unwrap())
                }
                _ => Err(IngestError::Http { status: 400 }),
            }
        }
        fn get(&self, _url: &str) -> Result<Vec<u8>, IngestError> {
            Err(IngestError::Http { status: 404 })
        }
    }

    #[test]
    fn fetch_paths_use_transport_and_filter_range() {
        assert_eq!(fetch_universe(&Fake, &["HYPE"]).unwrap().len(), 2);
        let c = fetch_candles_15m(&Fake, "HYPE", 10 * I, 12 * I).unwrap();
        assert_eq!(
            c.iter().map(|c| c.open_time).collect::<Vec<_>>(),
            [10 * I, 11 * I]
        );
    }
}
