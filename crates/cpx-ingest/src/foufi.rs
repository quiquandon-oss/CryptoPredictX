//! Offline Foufi YouTube Atom/RSS parser, French normalization, and Storage B types (QUI-74 / QUI-73a).
//!
//! Pure library module: zero network access, zero secrets, zero filesystem writes, zero workflow
//! or ledger integration. Returns two strictly separated record types per entry:
//! - [`FoufiPublicRecord`]: IDs, timestamps, monotonic-safe `first_seen_utc`, version, SHA-256
//!   hashes, and derived feature flags only. Cannot carry title, description, or raw feed text.
//! - [`FoufiPrivateRecord`]: title and media description text (intended for private storage only).
//!
//! Error-handling policy note: currently fails closed on the **whole feed** if any entry or tag
//! is malformed. Per-entry rejection with a `source_health` event vs whole-feed failure remains
//! an open design decision for `QUI-75`.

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

/// Storage B private record (restricted to private `CryptoPredictX-foufi-private`).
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

/// Maximum element nesting depth accepted by the Atom XML parser.
const MAX_XML_DEPTH: usize = 32;

/// Strict, bounded, stack-validated Atom XML parser extracting ONLY the approved Foufi fields.
///
/// Validates:
/// - optional single leading `<?xml ...?>` declaration;
/// - balanced comments `<!-- ... -->` (rejects unclosed comments or `--` inside comments);
/// - matching nested opening/closing tags and bounded depth (`MAX_XML_DEPTH`);
/// - well-formed quoted attributes with no duplicates on an element;
/// - single root element named `feed` with no stray non-whitespace text before or after it;
/// - rejects bare `<`, CDATA/DOCTYPE (`<!` other than `<!--`), and unknown/malformed entities.
///
/// Unapproved tags (e.g. `media:statistics`, `media:starRating`, `author`) are validated for
/// well-formedness and otherwise ignored.
fn parse_atom_entries(xml: &str) -> Result<Vec<RawAtomEntry>, IngestError> {
    let mut pos = 0usize;
    skip_xml_ws(xml, &mut pos);

    // Optional single XML declaration at the start of the document.
    if xml[pos..].starts_with("<?xml") {
        let after = xml.as_bytes().get(pos + 5).copied();
        if matches!(after, Some(b' ') | Some(b'\t') | Some(b'\n') | Some(b'\r')) {
            let end_rel = xml[pos + 5..]
                .find("?>")
                .ok_or_else(|| IngestError::Parse("unclosed XML declaration".into()))?;
            pos = pos + 5 + end_rel + 2;
        }
    }

    let mut stack: Vec<String> = Vec::new();
    let mut saw_root = false;
    let mut entries: Vec<RawAtomEntry> = Vec::new();
    let mut current_entry: Option<EntryBuilder> = None;
    let mut active_field: Option<(&'static str, usize, String)> = None;

    while pos < xml.len() {
        let rest = &xml[pos..];
        if rest.starts_with("<!--") {
            let body_start = pos + 4;
            let end_rel = xml[body_start..]
                .find("-->")
                .ok_or_else(|| IngestError::Parse("unclosed XML comment".into()))?;
            if xml[body_start..body_start + end_rel].contains("--") {
                return Err(IngestError::Parse("invalid '--' inside XML comment".into()));
            }
            pos = body_start + end_rel + 3;
            continue;
        }
        if rest.starts_with("<!") || rest.starts_with("<?") {
            return Err(IngestError::Parse(
                "unsupported XML construct (CDATA, DOCTYPE, or PI)".into(),
            ));
        }
        if rest.starts_with("</") {
            let close_start = pos + 2;
            let gt_rel = xml[close_start..]
                .find('>')
                .ok_or_else(|| IngestError::Parse("unclosed closing tag".into()))?;
            let raw_name = &xml[close_start..close_start + gt_rel];
            let name = raw_name.trim_end_matches([' ', '\t', '\n', '\r']);
            if !is_valid_xml_name(name) {
                return Err(IngestError::Parse("invalid closing tag name".into()));
            }
            let expected = stack
                .pop()
                .ok_or_else(|| IngestError::Parse("unexpected closing tag".into()))?;
            if expected != name {
                return Err(IngestError::Parse("mismatched closing tag".into()));
            }
            let depth_after = stack.len();
            if let Some((field, field_depth, text)) = active_field.as_ref() {
                if depth_after < *field_depth {
                    let val = text.clone();
                    let field_name = *field;
                    active_field = None;
                    if let Some(ref mut eb) = current_entry {
                        eb.set(field_name, val);
                    }
                }
            }
            if depth_after == 1 && name == "entry" {
                let eb = current_entry
                    .take()
                    .ok_or_else(|| IngestError::Parse("internal entry state error".into()))?;
                entries.push(eb.finish()?);
            }
            pos = close_start + gt_rel + 1;
            continue;
        }
        if rest.starts_with('<') {
            if stack.is_empty() && saw_root {
                return Err(IngestError::Parse(
                    "multiple root elements in Atom feed".into(),
                ));
            }
            let (name, self_closing, next_pos) = parse_open_tag(xml, pos)?;
            if stack.is_empty() {
                if name != "feed" {
                    return Err(IngestError::Parse(
                        "Atom feed root element must be <feed>".into(),
                    ));
                }
                saw_root = true;
            }
            if stack.len() + 1 > MAX_XML_DEPTH {
                return Err(IngestError::Parse("XML nesting depth exceeded".into()));
            }
            let new_depth = stack.len() + 1;
            if self_closing {
                if new_depth == 2 && name == "entry" {
                    return Err(IngestError::Parse("empty self-closing <entry/>".into()));
                }
                if let Some(ref mut eb) = current_entry {
                    if let Some(field_name) = approved_entry_field(name) {
                        eb.set(field_name, String::new());
                    }
                }
            } else {
                stack.push(name.to_string());
                if new_depth == 2 && name == "entry" {
                    current_entry = Some(EntryBuilder::default());
                } else if current_entry.is_some() && active_field.is_none() {
                    if let Some(field_name) = approved_entry_field(name) {
                        active_field = Some((field_name, new_depth, String::new()));
                    }
                }
            }
            pos = next_pos;
            continue;
        }

        // Character data until next '<'.
        let next_lt = rest.find('<').map(|rel| pos + rel).unwrap_or(xml.len());
        let raw_text = &xml[pos..next_lt];
        if raw_text.contains('>') {
            return Err(IngestError::Parse(
                "unexpected '>' in character data".into(),
            ));
        }
        if stack.is_empty() {
            if !raw_text.chars().all(|c| c.is_ascii_whitespace()) {
                return Err(IngestError::Parse(
                    "stray text outside Atom <feed> root element".into(),
                ));
            }
        } else {
            let unescaped = xml_unescape_strict(raw_text)?;
            if let Some((_, _, ref mut buf)) = active_field {
                buf.push_str(&unescaped);
            }
        }
        pos = next_lt;
    }

    if !saw_root {
        return Err(IngestError::Parse(
            "Atom feed missing <feed> root element".into(),
        ));
    }
    if !stack.is_empty() {
        return Err(IngestError::Parse(
            "unclosed XML element in Atom feed".into(),
        ));
    }
    Ok(entries)
}

#[derive(Default)]
struct EntryBuilder {
    video_id: Option<String>,
    published: Option<String>,
    updated: Option<String>,
    title: Option<String>,
    description: Option<String>,
}

impl EntryBuilder {
    fn set(&mut self, field: &'static str, value: String) {
        match field {
            "yt:videoId" => self.video_id = Some(value),
            "published" => self.published = Some(value),
            "updated" => self.updated = Some(value),
            "title" => self.title = Some(value),
            "media:description" => self.description = Some(value),
            _ => {}
        }
    }

    fn finish(self) -> Result<RawAtomEntry, IngestError> {
        let video_id = self
            .video_id
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty())
            .ok_or_else(|| IngestError::Parse("Atom entry missing yt:videoId".into()))?;
        let published_raw = self
            .published
            .ok_or_else(|| IngestError::Parse("Atom entry missing published timestamp".into()))?;
        let published_utc = normalize_rfc3339_to_utc(&published_raw)?;
        let updated_raw = self
            .updated
            .ok_or_else(|| IngestError::Parse("Atom entry missing updated timestamp".into()))?;
        let updated_utc = normalize_rfc3339_to_utc(&updated_raw)?;
        let title = self
            .title
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty())
            .ok_or_else(|| IngestError::Parse("Atom entry missing title".into()))?;
        let description = self
            .description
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
}

fn approved_entry_field(name: &str) -> Option<&'static str> {
    match name {
        "yt:videoId" => Some("yt:videoId"),
        "published" => Some("published"),
        "updated" => Some("updated"),
        "title" => Some("title"),
        "media:description" => Some("media:description"),
        _ => None,
    }
}

fn skip_xml_ws(xml: &str, pos: &mut usize) {
    let bytes = xml.as_bytes();
    while *pos < bytes.len() && matches!(bytes[*pos], b' ' | b'\t' | b'\n' | b'\r') {
        *pos += 1;
    }
}

fn is_valid_xml_name(name: &str) -> bool {
    let mut chars = name.chars();
    let Some(first) = chars.next() else {
        return false;
    };
    if !(first.is_ascii_alphabetic() || first == '_') {
        return false;
    }
    chars.all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '-' | '.' | ':'))
}

/// Parse an opening or self-closing tag starting at `<` (`xml[start..]` starts with `<`).
fn parse_open_tag(xml: &str, start: usize) -> Result<(&str, bool, usize), IngestError> {
    let bytes = xml.as_bytes();
    let mut pos = start + 1;
    let name_start = pos;
    while pos < bytes.len() && !matches!(bytes[pos], b' ' | b'\t' | b'\n' | b'\r' | b'>' | b'/') {
        pos += 1;
    }
    let name = &xml[name_start..pos];
    if !is_valid_xml_name(name) {
        return Err(IngestError::Parse("invalid XML element name".into()));
    }
    let mut seen_attrs: Vec<&str> = Vec::new();
    loop {
        skip_xml_ws(xml, &mut pos);
        if pos >= bytes.len() {
            return Err(IngestError::Parse("unclosed XML opening tag".into()));
        }
        if bytes[pos] == b'>' {
            return Ok((name, false, pos + 1));
        }
        if bytes[pos] == b'/' {
            if bytes.get(pos + 1) == Some(&b'>') {
                return Ok((name, true, pos + 2));
            }
            return Err(IngestError::Parse("malformed self-closing XML tag".into()));
        }
        let attr_start = pos;
        while pos < bytes.len()
            && !matches!(
                bytes[pos],
                b'=' | b' ' | b'\t' | b'\n' | b'\r' | b'>' | b'/'
            )
        {
            pos += 1;
        }
        let attr_name = &xml[attr_start..pos];
        if !is_valid_xml_name(attr_name) {
            return Err(IngestError::Parse("invalid XML attribute name".into()));
        }
        if seen_attrs.contains(&attr_name) {
            return Err(IngestError::Parse("duplicate XML attribute".into()));
        }
        seen_attrs.push(attr_name);
        skip_xml_ws(xml, &mut pos);
        if bytes.get(pos) != Some(&b'=') {
            return Err(IngestError::Parse(
                "expected '=' after XML attribute".into(),
            ));
        }
        pos += 1;
        skip_xml_ws(xml, &mut pos);
        let quote = match bytes.get(pos).copied() {
            Some(q @ (b'"' | b'\'')) => q,
            _ => {
                return Err(IngestError::Parse(
                    "expected quoted XML attribute value".into(),
                ))
            }
        };
        pos += 1;
        let val_start = pos;
        while pos < bytes.len() && bytes[pos] != quote {
            pos += 1;
        }
        if pos >= bytes.len() {
            return Err(IngestError::Parse("unclosed XML attribute quote".into()));
        }
        let val = &xml[val_start..pos];
        if val.contains('<') {
            return Err(IngestError::Parse("unescaped '<' in XML attribute".into()));
        }
        xml_unescape_strict(val)?;
        pos += 1;
    }
}

/// Unescape the 5 standard XML named entities and fail closed on unknown/malformed entities.
fn xml_unescape_strict(s: &str) -> Result<String, IngestError> {
    if !s.contains('&') {
        return Ok(s.to_string());
    }
    let mut out = String::with_capacity(s.len());
    let mut rest = s;
    while let Some(amp) = rest.find('&') {
        out.push_str(&rest[..amp]);
        let after = &rest[amp + 1..];
        let semi = after
            .find(';')
            .ok_or_else(|| IngestError::Parse("unterminated XML entity".into()))?;
        let entity = &after[..semi];
        match entity {
            "lt" => out.push('<'),
            "gt" => out.push('>'),
            "quot" => out.push('"'),
            "apos" => out.push('\''),
            "amp" => out.push('&'),
            _ => {
                return Err(IngestError::Parse(
                    "unsupported or unknown XML entity".into(),
                ))
            }
        }
        rest = &after[semi + 1..];
    }
    out.push_str(rest);
    Ok(out)
}

/// Normalize a whole-second ASCII RFC 3339 timestamp (`...Z`, `...+HH:MM`, `...-HH:MM`) to
/// `YYYY-MM-DDTHH:MM:SSZ`.
///
/// Contract: fractional seconds (e.g. `.123Z`) and non-ASCII bytes are explicitly rejected
/// (fail-closed, never panics). The live Foufi Atom feed uses whole-second `+00:00` timestamps.
fn normalize_rfc3339_to_utc(raw: &str) -> Result<String, IngestError> {
    let s = raw.trim();
    if !s.is_ascii() || s.len() < 20 {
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
    Err(IngestError::Parse(
        "unsupported RFC3339 suffix or fractional seconds".into(),
    ))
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

    #[test]
    fn rfc3339_multibyte_and_fractional_seconds_fail_closed_without_panic() {
        let cfg = FoufiConfig::default();
        let empty = ExistingVersions::new();
        let bad_timestamps = [
            "2026-12-20T12:00:0é+00:00", // multi-byte char crossing byte index 19
            "2026-12-20T12:00:é0+00:00", // multi-byte char at byte 18
            "",
            "2026-12-20",
            "2026-12-20T12:00:00é",
            "2026-12-20T12:00:00.123Z", // fractional seconds explicitly rejected
            "2026-12-20T12:00:00.5+00:00", // fractional seconds explicitly rejected
            "2026-12-20T12:00:00+00:0é",
        ];
        for ts in bad_timestamps {
            let xml = format!(
                "<feed><entry><yt:videoId>X</yt:videoId><published>{ts}</published><updated>2026-12-20T12:00:00Z</updated><title>T</title></entry></feed>"
            );
            let res = std::panic::catch_unwind(|| {
                parse_foufi_feed(
                    xml.as_bytes(),
                    &cfg,
                    "2026-12-20T12:00:00Z",
                    "2026-12-20T12:00:01Z",
                    0.0,
                    &empty,
                )
            });
            assert!(res.is_ok(), "parser panicked on timestamp {ts:?}");
            assert!(res.unwrap().is_err(), "expected Err for timestamp {ts:?}");
        }
    }

    #[test]
    fn malformed_nested_xml_and_invalid_roots_fail_closed() {
        let cfg = FoufiConfig::default();
        let empty = ExistingVersions::new();
        let valid_entry = "<entry><yt:videoId>V1</yt:videoId><published>2026-12-20T12:00:00Z</published><updated>2026-12-20T12:00:00Z</updated><title>Titre</title></entry>";
        let bad_feeds = [
            // Mismatched nested tag inside media:group (Claude repro).
            "<feed><entry><yt:videoId>V1</yt:videoId><published>2026-12-20T12:00:00Z</published><updated>2026-12-20T12:00:00Z</updated><title>T</title><media:group><media:description>d</media:title></media:group></entry></feed>".to_string(),
            // Unclosed nested tag.
            "<feed><entry><yt:videoId>V1</yt:videoId><published>2026-12-20T12:00:00Z</published><updated>2026-12-20T12:00:00Z</updated><title>T</title><media:group><media:description>d</entry></feed>".to_string(),
            // Unclosed <entry>.
            "<feed><entry><yt:videoId>V1</yt:videoId><published>2026-12-20T12:00:00Z</published><updated>2026-12-20T12:00:00Z</updated><title>T</title></feed>".to_string(),
            // Valid entry followed by unclosed element.
            format!("<feed>{valid_entry}<entry><yt:videoId>V2</yt:videoId></feed>"),
            // Truncated feed.
            format!("<feed>{valid_entry}"),
            // Invalid root element.
            "<rss><channel/></rss>".to_string(),
            // Stray text after root element.
            format!("<feed>{valid_entry}</feed>trailing"),
            // Second root element.
            "<feed></feed><feed></feed>".to_string(),
            // Duplicate attribute on element.
            "<feed a=\"1\" a=\"2\"></feed>".to_string(),
            // Unclosed comment.
            "<feed><!-- oops".to_string(),
            // Unknown entity.
            "<feed><entry><yt:videoId>V1</yt:videoId><published>2026-12-20T12:00:00Z</published><updated>2026-12-20T12:00:00Z</updated><title>T &#39;</title></entry></feed>".to_string(),
        ];
        for (i, xml) in bad_feeds.iter().enumerate() {
            let res = std::panic::catch_unwind(|| {
                parse_foufi_feed(
                    xml.as_bytes(),
                    &cfg,
                    "2026-12-20T12:00:00Z",
                    "2026-12-20T12:00:01Z",
                    0.0,
                    &empty,
                )
            });
            assert!(res.is_ok(), "parser panicked on bad_feeds[{i}]");
            assert!(
                res.unwrap().is_err(),
                "expected Err on bad_feeds[{i}]: {xml}"
            );
        }
    }

    #[test]
    fn updated_only_change_creates_no_new_version() {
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
        // Only atom:updated changes on SYNTH000002; title, description, published_utc unchanged.
        let updated_only_xml =
            SYNTHETIC_FIXTURE.replace("2026-12-20T10:30:00+00:00", "2026-12-21T06:00:00+00:00");
        assert_ne!(updated_only_xml, SYNTHETIC_FIXTURE);
        let second = parse_foufi_feed(
            updated_only_xml.as_bytes(),
            &cfg,
            "2026-12-21T06:05:00Z",
            "2026-12-21T06:05:01Z",
            0.5,
            &existing,
        )
        .unwrap();
        assert!(
            second.is_empty(),
            "atom:updated-only change must not create a new content version"
        );
    }
}
