//! Offline Foufi YouTube Atom/RSS parser, French normalization, and Storage B types (QUI-74 / QUI-73a).
//!
//! Pure library module: zero network access, zero secrets, zero filesystem writes, zero workflow
//! or ledger integration. Returns two strictly separated record types per entry:
//! - [`FoufiPublicRecord`]: IDs, timestamps, monotonic-safe `first_seen_utc`, version, SHA-256
//!   hashes, and derived feature flags only. Cannot carry title, description, or raw feed text.
//! - [`FoufiPrivateRecord`]: title and media description text (intended for private storage only).

use crate::macro_snapshot::{iso_utc_from_unix, unix_from_iso_utc};
use crate::IngestError;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, HashMap};

/// Default red-circle-free urgency emoji set (Clarification A: `🔴` is excluded because it
/// appears on regular live-stream titles and would duplicate `is_live_stream`).
pub const DEFAULT_URGENCY_EMOJIS: &[&str] = &["🚨", "⚠️", "🔥", "🚀", "📉", "📈"];

/// Explicit uppercase-only regulator acronyms (Clarification A: avoids confusing the U.S.
/// regulator `"SEC"` with French `"sec"`, `"secteur"`, or `"seconde"`).
pub const DEFAULT_ALERT_CASE_SENSITIVE_ACRONYMS: &[&str] = &["SEC"];

/// Static, versioned keyword and normalization configuration for Foufi metadata features.
///
/// Any modification to this configuration changes [`config_sha256`] and requires a new model
/// version and shadow collection period (Foufi spec v2, Clarification B).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct FoufiConfig {
    pub schema: String,
    pub live_phrases: Vec<String>,
    pub btc_alt_tokens: Vec<String>,
    pub macro_rates_tokens: Vec<String>,
    pub alert_security_tokens: Vec<String>,
    pub alert_case_sensitive_acronyms: Vec<String>,
    pub urgency_emojis: Vec<String>,
}

impl Default for FoufiConfig {
    fn default() -> Self {
        let s = |items: &[&str]| items.iter().map(|v| (*v).to_string()).collect();
        Self {
            schema: "cpx-foufi-config/1".to_string(),
            live_phrases: s(&["live crypto", "en direct", "live"]),
            btc_alt_tokens: s(&["bitcoin", "btc", "ethereum", "eth", "altcoin", "altcoins"]),
            macro_rates_tokens: s(&[
                "fed",
                "bce",
                "taux",
                "inflation",
                "cpi",
                "dollar",
                "dxy",
                "recession",
                "marches",
                "bourse",
                "nasdaq",
                "sp500",
                "wall street",
            ]),
            alert_security_tokens: s(&[
                "alerte",
                "urgence",
                "urgent",
                "hack",
                "piratage",
                "arnaque",
                "scam",
                "regulation",
                "interdiction",
                "faillite",
                "crash",
                "effondrement",
                "liquidation",
            ]),
            alert_case_sensitive_acronyms: s(DEFAULT_ALERT_CASE_SENSITIVE_ACRONYMS),
            urgency_emojis: s(DEFAULT_URGENCY_EMOJIS),
        }
    }
}

/// Deterministic SHA-256 hex digest of the canonical JSON representation of [`FoufiConfig`].
pub fn config_sha256(cfg: &FoufiConfig) -> Result<String, IngestError> {
    let canonical = serde_json::to_vec(cfg)
        .map_err(|_| IngestError::Parse("failed to serialise FoufiConfig".into()))?;
    Ok(sha256_hex(&canonical))
}

/// Derived deterministic features for one Foufi video entry (no raw text).
/// Field order is fixed for stable golden serialization.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct FoufiFeatures {
    pub is_live_stream: bool,
    pub cat_btc_alt: bool,
    pub cat_macro_rates: bool,
    pub cat_alert_security: bool,
    pub cat_urgency_emoji: bool,
    pub description_token_count: usize,
}

/// Storage B public-safe record. Contains NO title, description, or raw feed text field.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct FoufiPublicRecord {
    pub video_id: String,
    pub published_utc: String,
    pub updated_utc: String,
    pub first_seen_utc: String,
    pub available_at_utc: String,
    pub late_arrival: bool,
    pub version: u32,
    pub title_sha256: String,
    pub description_sha256: String,
    pub content_sha256: String,
    pub config_sha256: String,
    pub features: FoufiFeatures,
}

/// Storage B private record (restricted to private `CryptoPredictX-research`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct FoufiPrivateRecord {
    pub video_id: String,
    pub version: u32,
    pub content_sha256: String,
    pub title: String,
    pub description: String,
}

/// Paired Storage B output for one versioned Atom entry.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FoufiParsedEntry {
    pub public: FoufiPublicRecord,
    pub private: FoufiPrivateRecord,
}

/// Raw approved fields parsed from an Atom `<entry>`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RawAtomEntry {
    pub video_id: String,
    pub published_utc: String,
    pub updated_utc: String,
    pub title: String,
    pub description: String,
}

/// Version state already persisted for a channel: `(video_id, content_sha256) -> version`.
pub type ExistingVersions = BTreeMap<(String, String), u32>;

/// Compute monotonic-safe `first_seen_utc` from explicit clock/fetch inputs.
///
/// Formula (Foufi spec v2, Amendment 1; matches `macro_snapshot`):
/// `max(wall_after, wall_start + ceil(monotonic_elapsed_secs) + 1s)`.
/// Never returns a timestamp earlier than `wall_start_utc`.
pub fn compute_first_seen_utc(
    wall_start_utc: &str,
    wall_after_utc: &str,
    monotonic_elapsed_secs: f64,
) -> Result<String, IngestError> {
    let start_unix = unix_from_iso_utc(wall_start_utc)
        .ok_or_else(|| IngestError::Mapping("invalid wall_start_utc timestamp".into()))?;
    let after_unix = unix_from_iso_utc(wall_after_utc)
        .ok_or_else(|| IngestError::Mapping("invalid wall_after_utc timestamp".into()))?;
    if !monotonic_elapsed_secs.is_finite() || monotonic_elapsed_secs < 0.0 {
        return Err(IngestError::Mapping(
            "invalid monotonic elapsed time".into(),
        ));
    }
    let floor_unix = start_unix
        .checked_add(monotonic_elapsed_secs.ceil() as u64)
        .and_then(|s| s.checked_add(1))
        .ok_or_else(|| IngestError::Mapping("timestamp overflow".into()))?;
    Ok(iso_utc_from_unix(after_unix.max(floor_unix)))
}

/// Parse approved fields from Atom/RSS XML bytes, apply French normalization and Storage B split,
/// deduplicate `(video_id, content_sha256)`, and assign deterministic per-`video_id` versions.
///
/// Does not perform any I/O, network call, or clock read.
pub fn parse_foufi_feed(
    xml_bytes: &[u8],
    cfg: &FoufiConfig,
    wall_start_utc: &str,
    wall_after_utc: &str,
    monotonic_elapsed_secs: f64,
    existing_versions: &ExistingVersions,
) -> Result<Vec<FoufiParsedEntry>, IngestError> {
    let text = std::str::from_utf8(xml_bytes)
        .map_err(|_| IngestError::Parse("Atom feed is not valid UTF-8".into()))?;
    let first_seen_utc =
        compute_first_seen_utc(wall_start_utc, wall_after_utc, monotonic_elapsed_secs)?;
    let first_seen_unix = unix_from_iso_utc(&first_seen_utc)
        .ok_or_else(|| IngestError::Mapping("invalid first_seen_utc".into()))?;
    let cfg_hash = config_sha256(cfg)?;
    let raw_entries = parse_atom_entries(text)?;

    let mut max_ver: HashMap<String, u32> = HashMap::new();
    let mut seen_keys: HashMap<(String, String), ()> = HashMap::new();
    for ((vid, csha), ver) in existing_versions {
        seen_keys.insert((vid.clone(), csha.clone()), ());
        let slot = max_ver.entry(vid.clone()).or_insert(0);
        if *ver > *slot {
            *slot = *ver;
        }
    }

    let mut out = Vec::new();
    for raw in raw_entries {
        let content_sha = content_sha256(&raw.title, &raw.description, &raw.published_utc)?;
        let key = (raw.video_id.clone(), content_sha.clone());
        if seen_keys.contains_key(&key) {
            continue;
        }
        seen_keys.insert(key, ());
        let version = {
            let slot = max_ver.entry(raw.video_id.clone()).or_insert(0);
            *slot += 1;
            *slot
        };
        let pub_unix = unix_from_iso_utc(&raw.published_utc)
            .ok_or_else(|| IngestError::Parse("invalid atom:published timestamp".into()))?;
        let available_at_utc = if pub_unix >= first_seen_unix {
            raw.published_utc.clone()
        } else {
            first_seen_utc.clone()
        };
        let late_arrival = first_seen_unix.saturating_sub(pub_unix) > 86_400;
        let features = extract_features(&raw.title, &raw.description, cfg);
        let public = FoufiPublicRecord {
            video_id: raw.video_id.clone(),
            published_utc: raw.published_utc,
            updated_utc: raw.updated_utc,
            first_seen_utc: first_seen_utc.clone(),
            available_at_utc,
            late_arrival,
            version,
            title_sha256: sha256_hex(raw.title.as_bytes()),
            description_sha256: sha256_hex(raw.description.as_bytes()),
            content_sha256: content_sha.clone(),
            config_sha256: cfg_hash.clone(),
            features,
        };
        let private = FoufiPrivateRecord {
            video_id: raw.video_id,
            version,
            content_sha256: content_sha,
            title: raw.title,
            description: raw.description,
        };
        out.push(FoufiParsedEntry { public, private });
    }

    out.sort_by(|a, b| {
        a.public
            .published_utc
            .cmp(&b.public.published_utc)
            .then_with(|| a.public.video_id.cmp(&b.public.video_id))
            .then_with(|| a.public.version.cmp(&b.public.version))
    });
    Ok(out)
}

/// Deterministic SHA-256 of canonical `{description, published_utc, title}`.
pub fn content_sha256(
    title: &str,
    description: &str,
    published_utc: &str,
) -> Result<String, IngestError> {
    let mut map = BTreeMap::new();
    map.insert("description", description);
    map.insert("published_utc", published_utc);
    map.insert("title", title);
    let bytes = serde_json::to_vec(&map)
        .map_err(|_| IngestError::Parse("failed to serialise content key".into()))?;
    Ok(sha256_hex(&bytes))
}

/// Strip French boilerplate (legal `"Avertissement"` lines, Foufiverse VIP link lines, and
/// hashtag-only lines) from a video description before computing feature token statistics.
pub fn strip_french_boilerplate(description: &str) -> String {
    let mut kept = Vec::new();
    for line in description.lines() {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let folded = fold_french(trimmed);
        if folded.starts_with("avertissement") || folded.contains("foufiverse") {
            continue;
        }
        if trimmed.split_whitespace().all(|tok| tok.starts_with('#')) {
            continue;
        }
        kept.push(trimmed);
    }
    kept.join("\n")
}

/// Lowercase and fold common French diacritics/ligatures to ASCII equivalents for token matching.
pub fn fold_french(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    for ch in input.chars() {
        for lc in ch.to_lowercase() {
            match lc {
                'à' | 'â' | 'ä' | 'á' | 'ã' | 'å' => out.push('a'),
                'ç' => out.push('c'),
                'é' | 'è' | 'ê' | 'ë' => out.push('e'),
                'î' | 'ï' | 'í' | 'ì' => out.push('i'),
                'ô' | 'ö' | 'ó' | 'ò' | 'õ' => out.push('o'),
                'ù' | 'û' | 'ü' | 'ú' => out.push('u'),
                'ÿ' | 'ý' => out.push('y'),
                'ñ' => out.push('n'),
                'œ' => out.push_str("oe"),
                'æ' => out.push_str("ae"),
                other => out.push(other),
            }
        }
    }
    out
}

/// Split text into ASCII alphanumeric word tokens (preserves original case when `fold` is false).
fn word_tokens(text: &str) -> Vec<&str> {
    text.split(|c: char| !c.is_alphanumeric())
        .filter(|t| !t.is_empty())
        .collect()
}

fn contains_token_or_phrase(folded_text: &str, folded_tokens: &[&str], needle: &str) -> bool {
    let folded_needle = fold_french(needle);
    if folded_needle.is_empty() {
        return false;
    }
    if !folded_needle.contains(' ') {
        return folded_tokens.contains(&folded_needle.as_str());
    }
    let needle_tokens: Vec<&str> = word_tokens(&folded_needle);
    if needle_tokens.is_empty() {
        return false;
    }
    // Match exact contiguous token sequence so boundaries stay strict.
    let hay_tokens = word_tokens(folded_text);
    hay_tokens
        .windows(needle_tokens.len())
        .any(|w| w == needle_tokens.as_slice())
}

/// Extract deterministic metadata features from raw title and description using `cfg`.
pub fn extract_features(title: &str, description: &str, cfg: &FoufiConfig) -> FoufiFeatures {
    let folded_title = fold_french(title);
    let title_tokens = word_tokens(&folded_title);
    let raw_title_tokens = word_tokens(title);
    let stripped_desc = strip_french_boilerplate(description);
    let desc_tokens = word_tokens(&stripped_desc);

    let is_live_stream = cfg
        .live_phrases
        .iter()
        .any(|p| contains_token_or_phrase(&folded_title, &title_tokens, p));
    let cat_btc_alt = cfg
        .btc_alt_tokens
        .iter()
        .any(|p| contains_token_or_phrase(&folded_title, &title_tokens, p));
    let cat_macro_rates = cfg
        .macro_rates_tokens
        .iter()
        .any(|p| contains_token_or_phrase(&folded_title, &title_tokens, p));
    let alert_word = cfg
        .alert_security_tokens
        .iter()
        .any(|p| contains_token_or_phrase(&folded_title, &title_tokens, p));
    let alert_acronym = cfg
        .alert_case_sensitive_acronyms
        .iter()
        .any(|acro| raw_title_tokens.contains(&acro.as_str()));
    let cat_urgency_emoji = cfg
        .urgency_emojis
        .iter()
        .any(|e| title.contains(e.as_str()));

    FoufiFeatures {
        is_live_stream,
        cat_btc_alt,
        cat_macro_rates,
        cat_alert_security: alert_word || alert_acronym,
        cat_urgency_emoji,
        description_token_count: desc_tokens.len(),
    }
}

/// Minimal strict Atom XML parser extracting ONLY the approved Foufi fields.
/// Unapproved tags (e.g. `media:statistics`, `media:starRating`, `author`) are ignored.
fn parse_atom_entries(xml: &str) -> Result<Vec<RawAtomEntry>, IngestError> {
    let trimmed = xml.trim();
    if !trimmed.contains("<feed") || !trimmed.contains("</feed>") {
        return Err(IngestError::Parse(
            "Atom feed missing <feed> root element".into(),
        ));
    }
    let mut entries = Vec::new();
    let mut cursor = 0usize;
    while let Some(rel_start) = find_tag_open(&trimmed[cursor..], "entry") {
        let start = cursor + rel_start;
        let open_end = trimmed[start..]
            .find('>')
            .ok_or_else(|| IngestError::Parse("unclosed <entry> opening tag".into()))?
            + start
            + 1;
        let rel_close = trimmed[open_end..]
            .find("</entry>")
            .ok_or_else(|| IngestError::Parse("unclosed <entry> element".into()))?;
        let close = open_end + rel_close;
        let body = &trimmed[open_end..close];
        entries.push(parse_single_entry(body)?);
        cursor = close + "</entry>".len();
    }
    Ok(entries)
}

fn parse_single_entry(body: &str) -> Result<RawAtomEntry, IngestError> {
    let video_id = extract_tag_text(body, "yt:videoId")
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .ok_or_else(|| IngestError::Parse("Atom entry missing yt:videoId".into()))?;
    let published_raw = extract_tag_text(body, "published")
        .ok_or_else(|| IngestError::Parse("Atom entry missing published timestamp".into()))?;
    let published_utc = normalize_rfc3339_to_utc(&published_raw)?;
    let updated_raw = extract_tag_text(body, "updated")
        .ok_or_else(|| IngestError::Parse("Atom entry missing updated timestamp".into()))?;
    let updated_utc = normalize_rfc3339_to_utc(&updated_raw)?;
    let title = extract_tag_text(body, "title")
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .ok_or_else(|| IngestError::Parse("Atom entry missing title".into()))?;
    let description = extract_tag_text(body, "media:description")
        .map(|s| s.trim().to_string())
        .unwrap_or_default();
    Ok(RawAtomEntry {
        video_id,
        published_utc,
        updated_utc,
        title,
        description,
    })
}

fn find_tag_open(xml: &str, tag: &str) -> Option<usize> {
    let needle = format!("<{tag}");
    let mut offset = 0usize;
    while let Some(pos) = xml[offset..].find(&needle) {
        let abs = offset + pos;
        let after = xml.as_bytes().get(abs + needle.len()).copied();
        if matches!(after, Some(b'>') | Some(b' ') | Some(b'\n') | Some(b'\t')) {
            return Some(abs);
        }
        offset = abs + needle.len();
    }
    None
}

fn extract_tag_text(xml: &str, tag: &str) -> Option<String> {
    let start = find_tag_open(xml, tag)?;
    let open_end = xml[start..].find('>')? + start + 1;
    let close_tag = format!("</{tag}>");
    let close = xml[open_end..].find(&close_tag)? + open_end;
    Some(xml_unescape(&xml[open_end..close]))
}

fn xml_unescape(s: &str) -> String {
    s.replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", "\"")
        .replace("&apos;", "'")
        .replace("&amp;", "&")
}

/// Normalize an RFC 3339 timestamp (`...Z`, `...+HH:MM`, `...-HH:MM`) to `YYYY-MM-DDTHH:MM:SSZ`.
fn normalize_rfc3339_to_utc(raw: &str) -> Result<String, IngestError> {
    let s = raw.trim();
    if s.len() < 20 {
        return Err(IngestError::Parse("invalid RFC3339 timestamp".into()));
    }
    let base = &s[..19];
    let rest = &s[19..];
    let base_z = format!("{base}Z");
    let base_unix = unix_from_iso_utc(&base_z)
        .ok_or_else(|| IngestError::Parse("invalid RFC3339 timestamp date/time".into()))?;
    if rest == "Z" {
        return Ok(base_z);
    }
    let bytes = rest.as_bytes();
    if bytes.len() == 6 && (bytes[0] == b'+' || bytes[0] == b'-') && bytes[3] == b':' {
        let hh: u64 = rest[1..3]
            .parse()
            .map_err(|_| IngestError::Parse("invalid RFC3339 offset hours".into()))?;
        let mm: u64 = rest[4..6]
            .parse()
            .map_err(|_| IngestError::Parse("invalid RFC3339 offset minutes".into()))?;
        if hh > 23 || mm > 59 {
            return Err(IngestError::Parse(
                "RFC3339 offset out of valid range".into(),
            ));
        }
        let delta = hh * 3_600 + mm * 60;
        let utc_unix = if bytes[0] == b'+' {
            base_unix.checked_sub(delta)
        } else {
            base_unix.checked_add(delta)
        }
        .ok_or_else(|| IngestError::Parse("RFC3339 offset overflow".into()))?;
        return Ok(iso_utc_from_unix(utc_unix));
    }
    Err(IngestError::Parse("unsupported RFC3339 suffix".into()))
}

fn sha256_hex(bytes: &[u8]) -> String {
    let digest = Sha256::digest(bytes);
    let mut hex = String::with_capacity(64);
    for b in digest {
        hex.push_str(&format!("{b:02x}"));
    }
    hex
}

#[cfg(test)]
mod tests {
    use super::*;

    const SYNTHETIC_FIXTURE: &str = include_str!("../tests/fixtures/foufi_atom_synthetic.xml");

    #[test]
    fn golden_synthetic_fixture_storage_b_split_and_no_text_leak() {
        let cfg = FoufiConfig::default();
        let existing = ExistingVersions::new();
        let entries = parse_foufi_feed(
            SYNTHETIC_FIXTURE.as_bytes(),
            &cfg,
            "2026-12-20T12:00:00Z",
            "2026-12-20T12:00:02Z",
            2.0,
            &existing,
        )
        .unwrap();
        // 5 raw entries in fixture, 1 is an exact duplicate of SYNTH000001 -> 4 unique entries.
        assert_eq!(entries.len(), 4);
        assert_eq!(entries[0].public.video_id, "SYNTH000001");
        assert_eq!(entries[1].public.video_id, "SYNTH000002");
        assert_eq!(entries[2].public.video_id, "SYNTH000003");
        assert_eq!(entries[3].public.video_id, "SYNTH000004");

        // Verify unapproved fields (views/rating) are not present anywhere, and Storage B public
        // JSON contains zero title/description text.
        for e in &entries {
            let pub_json = serde_json::to_string(&e.public).unwrap();
            assert!(!pub_json.contains(&e.private.title));
            if !e.private.description.is_empty() {
                assert!(!pub_json.contains("Avertissement"));
                assert!(!pub_json.contains("foufiverse"));
            }
            assert!(!pub_json.contains("views"));
            assert!(!pub_json.contains("starRating"));
            assert_eq!(e.public.title_sha256.len(), 64);
            assert_eq!(e.public.description_sha256.len(), 64);
            assert_eq!(e.public.content_sha256.len(), 64);
            assert_eq!(e.public.config_sha256.len(), 64);
        }

        // SYNTH000001: Bitcoin + macro + SEC acronym + urgency emoji; updated != published preserved.
        let s1 = &entries[0].public;
        assert_eq!(s1.published_utc, "2026-12-19T08:00:00Z");
        assert_eq!(s1.updated_utc, "2026-12-20T04:00:00Z");
        assert_eq!(s1.first_seen_utc, "2026-12-20T12:00:03Z");
        assert_eq!(s1.available_at_utc, "2026-12-20T12:00:03Z");
        assert!(s1.late_arrival);
        assert_eq!(s1.version, 1);
        assert!(!s1.features.is_live_stream);
        assert!(s1.features.cat_btc_alt);
        assert!(s1.features.cat_macro_rates);
        assert!(s1.features.cat_alert_security);
        assert!(s1.features.cat_urgency_emoji);
        assert_eq!(s1.features.description_token_count, 4);

        // SYNTH000002: red circle + Live Crypto -> live_stream=true, urgency_emoji=false!
        let s2 = &entries[1].public;
        assert!(s2.features.is_live_stream);
        assert!(!s2.features.cat_urgency_emoji);
        assert!(!s2.late_arrival);

        // SYNTH000003: "methode", "olive", "secteur", "sec", "seconde" must NOT false-trigger!
        let s3 = &entries[2].public;
        assert!(!s3.features.is_live_stream);
        assert!(!s3.features.cat_btc_alt);
        assert!(!s3.features.cat_macro_rates);
        assert!(!s3.features.cat_alert_security);
        assert!(!s3.features.cat_urgency_emoji);

        // SYNTH000004: French accents ("marchés", "récession", "piratage") normalized cleanly.
        let s4 = &entries[3].public;
        assert!(s4.features.cat_macro_rates);
        assert!(s4.features.cat_alert_security);
        assert_eq!(s4.features.description_token_count, 0);
    }

    #[test]
    fn clock_skew_never_precedes_fetch_start() {
        // Wall clock steps backwards by 1 hour during a 2.2s request.
        let stamp =
            compute_first_seen_utc("2026-12-20T12:00:00Z", "2026-12-20T11:00:00Z", 2.2).unwrap();
        // start + ceil(2.2) + 1 = 12:00:04Z
        assert_eq!(stamp, "2026-12-20T12:00:04Z");
        // Forward wall clock step is kept.
        let fwd =
            compute_first_seen_utc("2026-12-20T12:00:00Z", "2026-12-20T12:05:00Z", 2.2).unwrap();
        assert_eq!(fwd, "2026-12-20T12:05:00Z");
        assert!(compute_first_seen_utc("bad", "2026-12-20T12:00:00Z", 0.0).is_err());
        assert!(
            compute_first_seen_utc("2026-12-20T12:00:00Z", "2026-12-20T12:00:00Z", -1.0).is_err()
        );
    }

    #[test]
    fn edited_entry_creates_version_2_without_overwriting_existing() {
        let cfg = FoufiConfig::default();
        let first = parse_foufi_feed(
            SYNTHETIC_FIXTURE.as_bytes(),
            &cfg,
            "2026-12-20T12:00:00Z",
            "2026-12-20T12:00:01Z",
            0.5,
            &ExistingVersions::new(),
        )
        .unwrap();
        let mut existing = ExistingVersions::new();
        for e in &first {
            existing.insert(
                (e.public.video_id.clone(), e.public.content_sha256.clone()),
                e.public.version,
            );
        }
        // Edit SYNTH000002 title slightly.
        let edited_xml =
            SYNTHETIC_FIXTURE.replace("Live Crypto du soir", "Live Crypto du soir (mis à jour)");
        let second = parse_foufi_feed(
            edited_xml.as_bytes(),
            &cfg,
            "2026-12-20T13:00:00Z",
            "2026-12-20T13:00:01Z",
            0.5,
            &existing,
        )
        .unwrap();
        assert_eq!(second.len(), 1);
        assert_eq!(second[0].public.video_id, "SYNTH000002");
        assert_eq!(second[0].public.version, 2);
        assert_eq!(second[0].public.first_seen_utc, "2026-12-20T13:00:02Z");
    }

    #[test]
    fn malformed_xml_and_missing_timestamps_fail_closed() {
        let cfg = FoufiConfig::default();
        let empty = ExistingVersions::new();
        assert!(parse_foufi_feed(
            b"not xml",
            &cfg,
            "2026-12-20T12:00:00Z",
            "2026-12-20T12:00:01Z",
            0.0,
            &empty
        )
        .is_err());
        let no_pub = b"<feed><entry><yt:videoId>X</yt:videoId><updated>2026-12-20T12:00:00Z</updated><title>T</title></entry></feed>";
        assert!(parse_foufi_feed(
            no_pub,
            &cfg,
            "2026-12-20T12:00:00Z",
            "2026-12-20T12:00:01Z",
            0.0,
            &empty
        )
        .is_err());
        let bad_ts = b"<feed><entry><yt:videoId>X</yt:videoId><published>not-a-date</published><updated>2026-12-20T12:00:00Z</updated><title>T</title></entry></feed>";
        assert!(parse_foufi_feed(
            bad_ts,
            &cfg,
            "2026-12-20T12:00:00Z",
            "2026-12-20T12:00:01Z",
            0.0,
            &empty
        )
        .is_err());
    }

    #[test]
    fn config_sha256_changes_on_any_rule_edit() {
        let base = FoufiConfig::default();
        let h1 = config_sha256(&base).unwrap();
        let mut modified = base.clone();
        modified.macro_rates_tokens.push("stagflation".to_string());
        let h2 = config_sha256(&modified).unwrap();
        assert_eq!(h1.len(), 64);
        assert_ne!(h1, h2);
        // Deterministic across calls.
        assert_eq!(h1, config_sha256(&base).unwrap());
    }
}
