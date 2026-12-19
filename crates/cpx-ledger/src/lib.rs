//! Append-only candle ledger stored as monthly CSV files in git.
//!
//! Layout: `<root>/candles/<source>/<asset>/15m/<YYYY-MM>.csv`.
//! Rules:
//! - Only closed, validated bars are written (`cpx_ingest::source::validate`).
//! - A stored row is never changed. If the provider later sends different
//!   values for a stored bar, the new values are recorded as a `revision`
//!   event and the stored row stays as it was.
//! - Gaps are recorded as events. They are never filled.

pub mod baseline;
pub mod records;
pub mod report;

use cpx_core::EpochMs;
use cpx_ingest::SourceCandle;
use std::collections::{BTreeMap, HashMap};
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};

pub const HEADER: &str =
    "open_time_utc,open_time_ms,open,high,low,close,volume,trades,first_seen_utc";

/// One stored row: the provider's decimal text, unchanged.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Row {
    pub open_time: EpochMs,
    pub open: String,
    pub high: String,
    pub low: String,
    pub close: String,
    pub volume: String,
    pub trades: String,
    pub first_seen_utc: String,
}

impl Row {
    pub fn from_candle(c: &SourceCandle, now: EpochMs) -> Self {
        Self {
            open_time: c.open_time,
            open: c.open.clone(),
            high: c.high.clone(),
            low: c.low.clone(),
            close: c.close.clone(),
            volume: c.volume.clone(),
            trades: c.trades.map(|t| t.to_string()).unwrap_or_default(),
            first_seen_utc: iso_utc(now),
        }
    }

    /// The market values only (not `first_seen_utc`).
    fn values(&self) -> [&str; 6] {
        [
            &self.open,
            &self.high,
            &self.low,
            &self.close,
            &self.volume,
            &self.trades,
        ]
    }

    pub fn to_csv(&self) -> String {
        format!(
            "{},{},{},{},{},{},{},{},{}",
            iso_utc(self.open_time),
            self.open_time,
            self.open,
            self.high,
            self.low,
            self.close,
            self.volume,
            self.trades,
            self.first_seen_utc
        )
    }

    pub fn from_csv(line: &str) -> Result<Self, String> {
        let f: Vec<&str> = line.split(',').collect();
        if f.len() != 9 {
            return Err(format!("expected 9 fields, got {}: {line:?}", f.len()));
        }
        let open_time = f[1]
            .parse::<EpochMs>()
            .map_err(|_| format!("bad open_time_ms: {line:?}"))?;
        if iso_utc(open_time) != f[0] {
            return Err(format!(
                "open_time_utc does not match open_time_ms: {line:?}"
            ));
        }
        let row = Self {
            open_time,
            open: f[2].into(),
            high: f[3].into(),
            low: f[4].into(),
            close: f[5].into(),
            volume: f[6].into(),
            trades: f[7].into(),
            first_seen_utc: f[8].into(),
        };
        row.validate()?;
        Ok(row)
    }

    /// Validate stored decimal text, OHLCV range and ingestion timestamp.
    pub fn validate(&self) -> Result<(), String> {
        if self.open_time < 0 {
            return Err("negative candle open_time".into());
        }
        let trades = if self.trades.is_empty() {
            None
        } else {
            let value = self
                .trades
                .parse::<i64>()
                .map_err(|_| "invalid trade count")?;
            if value < 0 {
                return Err("negative trade count".into());
            }
            Some(value)
        };
        let candle = SourceCandle::new(
            self.open_time,
            &self.open,
            &self.high,
            &self.low,
            &self.close,
            &self.volume,
            trades,
        )
        .map_err(|e| e.to_string())?;
        if let Some(issue) =
            cpx_core::candle::check(&candle.candle, cpx_core::INTERVAL_15M_MS, i64::MAX)
        {
            return Err(format!("invalid stored candle: {issue:?}"));
        }
        let first_seen_ms = parse_iso_utc(&self.first_seen_utc)?;
        if first_seen_ms < self.open_time.saturating_add(cpx_core::INTERVAL_15M_MS) {
            return Err("first_seen_utc cannot precede candle close".into());
        }
        Ok(())
    }
}

/// Result of merging a fetched batch into the stored rows.
#[derive(Debug, Default, PartialEq)]
pub struct Merge {
    /// New rows to append, ascending.
    pub append: Vec<Row>,
    /// Fetched bars whose values differ from the stored row.
    pub revisions: Vec<(Row, Row)>,
    /// Fetched bars equal to the stored row.
    pub unchanged: usize,
}

/// Merge `fetched` (closed, validated, ascending) into `stored`.
pub fn merge(stored: &BTreeMap<EpochMs, Row>, fetched: &[SourceCandle], now: EpochMs) -> Merge {
    let mut m = Merge::default();
    for c in fetched {
        let new = Row::from_candle(c, now);
        match stored.get(&c.open_time) {
            None => m.append.push(new),
            Some(old) if old.values() == new.values() => m.unchanged += 1,
            Some(old) => m.revisions.push((old.clone(), new)),
        }
    }
    m
}

/// Storage for one source, asset and interval.
pub struct Ledger {
    pub dir: PathBuf,
}

impl Ledger {
    pub fn new(root: &Path, source: &str, asset: &str) -> Self {
        Self {
            dir: root.join("candles").join(source).join(asset).join("15m"),
        }
    }

    fn month_file(&self, t: EpochMs) -> PathBuf {
        let (y, mo, _) = civil(t);
        self.dir.join(format!("{y:04}-{mo:02}.csv"))
    }

    /// Read every stored row. Fails on a malformed file: never guess.
    pub fn load(&self) -> Result<BTreeMap<EpochMs, Row>, String> {
        let mut out = BTreeMap::new();
        let entries = match fs::read_dir(&self.dir) {
            Ok(entries) => entries,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(out),
            Err(e) => return Err(format!("{}: {e}", self.dir.display())),
        };
        let mut files: Vec<PathBuf> = entries
            .map(|e| {
                e.map(|e| e.path())
                    .map_err(|e| format!("{}: {e}", self.dir.display()))
            })
            .collect::<Result<Vec<_>, _>>()?
            .into_iter()
            .filter(|p| p.extension().is_some_and(|x| x == "csv"))
            .collect();
        files.sort();
        for p in files {
            let text = fs::read_to_string(&p).map_err(|e| format!("{}: {e}", p.display()))?;
            let mut lines = text.lines();
            if lines.next() != Some(HEADER) {
                return Err(format!("{}: unexpected header", p.display()));
            }
            for l in lines.filter(|l| !l.is_empty()) {
                let r = Row::from_csv(l).map_err(|e| format!("{}: {e}", p.display()))?;
                if self.month_file(r.open_time) != p {
                    return Err(format!("{}: row in wrong month file: {l:?}", p.display()));
                }
                if out.insert(r.open_time, r).is_some() {
                    return Err(format!("{}: duplicate open_time: {l:?}", p.display()));
                }
            }
        }
        Ok(out)
    }

    /// Append rows idempotently. Existing rows are never overwritten; a
    /// conflicting value must be recorded as a revision event instead.
    pub fn append(&self, rows: &[Row]) -> Result<(), String> {
        if rows.is_empty() {
            return Ok(());
        }
        let stored = self.load()?;
        let mut candidates: BTreeMap<EpochMs, Row> = BTreeMap::new();
        for row in rows {
            row.validate()?;
            if let Some(old) = stored.get(&row.open_time) {
                if old.values() == row.values() {
                    continue;
                }
                return Err(format!(
                    "append conflict at {}: existing row is immutable; write a revision event",
                    iso_utc(row.open_time)
                ));
            }
            if let Some(old) = candidates.get(&row.open_time) {
                if old.values() != row.values() {
                    return Err(format!(
                        "conflicting duplicate in append batch at {}",
                        iso_utc(row.open_time)
                    ));
                }
                continue;
            }
            candidates.insert(row.open_time, row.clone());
        }

        let mut by_month: BTreeMap<PathBuf, Vec<Row>> = BTreeMap::new();
        for row in candidates.into_values() {
            by_month
                .entry(self.month_file(row.open_time))
                .or_default()
                .push(row);
        }
        for (path, month_rows) in by_month {
            let mut addition = String::new();
            if !path.exists() {
                addition.push_str(HEADER);
                addition.push('\n');
            }
            for row in month_rows {
                addition.push_str(&row.to_csv());
                addition.push('\n');
            }
            atomic_append_text(&path, addition.as_bytes())?;
        }
        Ok(())
    }
}

/// Append a sealed, idempotent JSON event line to the monthly event ledger.
pub fn log_event(root: &Path, now: EpochMs, event: serde_json::Value) -> Result<(), String> {
    let dir = root.join("events");
    let sealed = records::seal_event_value(event)?;
    append_jsonl_idempotent(&dir, now, &[sealed])?;
    Ok(())
}

/// Read every JSON line of every `*.jsonl` file in `dir` (sorted).
/// A missing directory is empty; permission and I/O errors fail closed.
/// Sealed records are checked for content-hash tampering on every read.
pub fn read_jsonl(dir: &Path) -> Result<Vec<serde_json::Value>, String> {
    let mut out = Vec::new();
    let entries = match fs::read_dir(dir) {
        Ok(entries) => entries,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(out),
        Err(e) => return Err(format!("{}: {e}", dir.display())),
    };
    let mut files: Vec<PathBuf> = entries
        .map(|e| {
            e.map(|e| e.path())
                .map_err(|e| format!("{}: {e}", dir.display()))
        })
        .collect::<Result<Vec<_>, _>>()?
        .into_iter()
        .filter(|p| p.extension().is_some_and(|x| x == "jsonl"))
        .collect();
    files.sort();
    for p in files {
        let text = fs::read_to_string(&p).map_err(|e| format!("{}: {e}", p.display()))?;
        for l in text.lines().filter(|l| !l.is_empty()) {
            let value: serde_json::Value =
                serde_json::from_str(l).map_err(|e| format!("{}: {e}", p.display()))?;
            records::validate_sealed_value(&value).map_err(|e| format!("{}: {e}", p.display()))?;
            out.push(value);
        }
    }
    Ok(out)
}

/// Append JSON lines atomically to `<dir>/<YYYY-MM of month_of>.jsonl`.
/// Use `append_jsonl_idempotent` for versioned records.
pub fn append_jsonl(
    dir: &Path,
    month_of: EpochMs,
    lines: &[serde_json::Value],
) -> Result<(), String> {
    if lines.is_empty() {
        return Ok(());
    }
    let (y, mo, _) = civil(month_of);
    let p = dir.join(format!("{y:04}-{mo:02}.jsonl"));
    let mut addition = String::new();
    for line in lines {
        addition.push_str(&serde_json::to_string(line).map_err(|e| e.to_string())?);
        addition.push('\n');
    }
    atomic_append_text(&p, addition.as_bytes())
}

/// Append sealed JSON records once. A duplicate record ID with the same hash
/// is a no-op; a duplicate ID with different content is a hard conflict.
pub fn append_jsonl_idempotent(
    dir: &Path,
    month_of: EpochMs,
    lines: &[serde_json::Value],
) -> Result<usize, String> {
    if lines.is_empty() {
        return Ok(0);
    }
    let mut seen: HashMap<String, String> = HashMap::new();
    for value in read_jsonl(dir)? {
        if let Some((id, hash)) = records::validate_sealed_value(&value)? {
            if let Some(previous) = seen.insert(id.clone(), hash.clone()) {
                if previous != hash {
                    return Err(format!("existing ledger record_id conflict: {id}"));
                }
            }
        }
    }

    let mut pending = Vec::new();
    for value in lines {
        let (id, hash) = records::validate_sealed_value(value)?
            .ok_or("idempotent append requires sealed records")?;
        if let Some(previous) = seen.get(&id) {
            if previous != &hash {
                return Err(format!("ledger record_id conflict: {id}"));
            }
            continue;
        }
        seen.insert(id, hash);
        pending.push(value);
    }
    if pending.is_empty() {
        return Ok(0);
    }
    let (y, mo, _) = civil(month_of);
    let p = dir.join(format!("{y:04}-{mo:02}.jsonl"));
    let mut addition = String::new();
    for value in &pending {
        addition.push_str(&serde_json::to_string(value).map_err(|e| e.to_string())?);
        addition.push('\n');
    }
    atomic_append_text(&p, addition.as_bytes())?;
    Ok(pending.len())
}

/// Append bytes by atomic replacement while preserving the previous file
/// contents byte-for-byte. A partial trailing line is treated as corruption.
fn atomic_append_text(path: &Path, addition: &[u8]) -> Result<(), String> {
    let parent = path.parent().ok_or("ledger path has no parent directory")?;
    fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    let existing = match fs::read(path) {
        Ok(bytes) => bytes,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Vec::new(),
        Err(e) => return Err(format!("{}: {e}", path.display())),
    };
    if !existing.is_empty() && existing.last() != Some(&b'\n') {
        return Err(format!(
            "{}: existing ledger file has a partial trailing line",
            path.display()
        ));
    }
    let name = path
        .file_name()
        .and_then(|n| n.to_str())
        .ok_or("invalid ledger filename")?;
    let temp = parent.join(format!(".{name}.tmp-{}", std::process::id()));
    let mut file = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&temp)
        .map_err(|e| format!("{}: {e}", temp.display()))?;
    let result = (|| {
        file.write_all(&existing).map_err(|e| e.to_string())?;
        file.write_all(addition).map_err(|e| e.to_string())?;
        file.sync_all().map_err(|e| e.to_string())?;
        drop(file);
        fs::rename(&temp, path).map_err(|e| e.to_string())?;
        if let Ok(dir) = fs::File::open(parent) {
            let _ = dir.sync_all();
        }
        Ok(())
    })();
    if result.is_err() {
        let _ = fs::remove_file(&temp);
    }
    result
}

/// UTC calendar date (year, month, day) for epoch milliseconds.
pub fn civil(t: EpochMs) -> (i64, u32, u32) {
    // Howard Hinnant's days-to-civil algorithm.
    let z = t.div_euclid(86_400_000) + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let m = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
    let y = yoe + era * 400 + i64::from(m <= 2);
    (y, m, d)
}

/// `YYYY-MM-DDTHH:MM:SSZ` for epoch milliseconds.
pub fn iso_utc(t: EpochMs) -> String {
    let (y, mo, d) = civil(t);
    let s = t.div_euclid(1000).rem_euclid(86_400);
    format!(
        "{y:04}-{mo:02}-{d:02}T{:02}:{:02}:{:02}Z",
        s / 3600,
        s / 60 % 60,
        s % 60
    )
}

/// Parse the canonical UTC timestamp used by the candle ledger.
pub fn parse_iso_utc(value: &str) -> Result<EpochMs, String> {
    let b = value.as_bytes();
    if b.len() != 20
        || b[4] != b'-'
        || b[7] != b'-'
        || b[10] != b'T'
        || b[13] != b':'
        || b[16] != b':'
        || b[19] != b'Z'
    {
        return Err("first_seen_utc must be YYYY-MM-DDTHH:MM:SSZ".into());
    }
    let parse = |range: std::ops::Range<usize>| -> Result<i64, String> {
        value[range]
            .parse::<i64>()
            .map_err(|_| "invalid UTC timestamp digits".into())
    };
    let year = parse(0..4)?;
    let month = parse(5..7)?;
    let day = parse(8..10)?;
    let hour = parse(11..13)?;
    let minute = parse(14..16)?;
    let second = parse(17..19)?;
    if !(1..=12).contains(&month)
        || !(0..=23).contains(&hour)
        || !(0..=59).contains(&minute)
        || !(0..=59).contains(&second)
    {
        return Err("UTC timestamp component is out of range".into());
    }
    let leap = year % 4 == 0 && (year % 100 != 0 || year % 400 == 0);
    let days_in_month = match month {
        2 if leap => 29,
        2 => 28,
        4 | 6 | 9 | 11 => 30,
        _ => 31,
    };
    if !(1..=days_in_month).contains(&day) {
        return Err("UTC timestamp day is invalid for its month".into());
    }
    let y = year - i64::from(month <= 2);
    let era = (if y >= 0 { y } else { y - 399 }).div_euclid(400);
    let year_of_era = y - era * 400;
    let month_prime = month + if month > 2 { -3 } else { 9 };
    let day_of_year = (153 * month_prime + 2).div_euclid(5) + day - 1;
    let day_of_era = year_of_era * 365 + year_of_era / 4 - year_of_era / 100 + day_of_year;
    let days_since_epoch = era * 146_097 + day_of_era - 719_468;
    Ok((days_since_epoch * 86_400 + hour * 3_600 + minute * 60 + second) * 1_000)
}

#[cfg(test)]
mod tests {
    use super::*;

    const I: EpochMs = cpx_core::INTERVAL_15M_MS;
    // 2026-12-31T23:45:00Z
    const T0: EpochMs = 1_798_760_700_000;

    fn sc(t: EpochMs, close: &str) -> SourceCandle {
        SourceCandle::new(t, "100", "110", "90", close, "5.5", Some(7)).unwrap()
    }

    fn tmp(name: &str) -> PathBuf {
        let p = std::env::temp_dir().join(format!("cpx-ledger-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&p);
        p
    }

    #[test]
    fn iso_and_civil() {
        assert_eq!(iso_utc(0), "1970-01-01T00:00:00Z");
        assert_eq!(iso_utc(T0), "2026-12-31T23:45:00Z");
        assert_eq!(iso_utc(T0 + I), "2027-01-01T00:00:00Z");
        assert_eq!(civil(951_782_400_000), (2000, 2, 29));
        assert_eq!(parse_iso_utc("2026-12-31T23:45:00Z").unwrap(), T0);
        assert_eq!(
            parse_iso_utc("2000-02-29T00:00:00Z").unwrap(),
            951_782_400_000
        );
        assert!(parse_iso_utc("2026-02-30T12:00:00Z").is_err());
    }

    #[test]
    fn csv_round_trip_and_rejects_mismatch() {
        let r = Row::from_candle(&sc(T0, "105"), T0 + 2 * I);
        assert_eq!(Row::from_csv(&r.to_csv()).unwrap(), r);
        let bad = r
            .to_csv()
            .replacen("2026-12-31T23:45", "2026-12-31T23:30", 1);
        assert!(Row::from_csv(&bad).is_err());
        assert!(Row::from_csv("a,b").is_err());
    }

    #[test]
    fn merge_appends_new_keeps_old_and_reports_revisions() {
        let mut stored = BTreeMap::new();
        stored.insert(T0, Row::from_candle(&sc(T0, "105"), T0 + I));
        stored.insert(T0 + I, Row::from_candle(&sc(T0 + I, "106"), T0 + 2 * I));
        let fetched = [sc(T0, "105"), sc(T0 + I, "999"), sc(T0 + 2 * I, "107")];
        let m = merge(&stored, &fetched, T0 + 4 * I);
        assert_eq!(m.unchanged, 1);
        assert_eq!(m.append.len(), 1);
        assert_eq!(m.append[0].open_time, T0 + 2 * I);
        assert_eq!(m.revisions.len(), 1);
        assert_eq!(m.revisions[0].0.close, "106");
        assert_eq!(m.revisions[0].1.close, "999");
    }

    #[test]
    fn append_splits_by_month_and_load_reads_back() {
        let root = tmp("month");
        let l = Ledger::new(&root, "hyperliquid-perp", "BTC");
        let rows: Vec<Row> = [T0, T0 + I]
            .iter()
            .map(|t| Row::from_candle(&sc(*t, "105"), T0 + 3 * I))
            .collect();
        l.append(&rows).unwrap();
        assert!(l.dir.join("2026-12.csv").exists());
        assert!(l.dir.join("2027-01.csv").exists());
        let back = l.load().unwrap();
        assert_eq!(back.len(), 2);
        assert_eq!(back[&T0], rows[0]);
        // A second append keeps one header per file.
        l.append(&[Row::from_candle(&sc(T0 + 2 * I, "101"), T0 + 4 * I)])
            .unwrap();
        let text = fs::read_to_string(l.dir.join("2027-01.csv")).unwrap();
        assert_eq!(text.matches(HEADER).count(), 1);
        assert_eq!(l.load().unwrap().len(), 3);
        fs::remove_dir_all(&root).unwrap();
    }

    #[test]
    fn append_is_idempotent_and_conflicts_are_rejected() {
        let root = tmp("append-idempotent");
        let l = Ledger::new(&root, "s", "BTC");
        let r = Row::from_candle(&sc(T0, "105"), T0 + I);
        l.append(&[r.clone(), r.clone()]).unwrap();
        l.append(std::slice::from_ref(&r)).unwrap();
        assert_eq!(l.load().unwrap().len(), 1);
        let conflict = Row::from_candle(&sc(T0, "106"), T0 + 2 * I);
        assert!(l.append(&[conflict]).unwrap_err().contains("immutable"));
        assert_eq!(l.load().unwrap().len(), 1);
        fs::remove_dir_all(&root).unwrap();
    }

    #[test]
    fn load_fails_closed_on_wrong_file() {
        let root = tmp("wrong");
        let l = Ledger::new(&root, "s", "BTC");
        let r = Row::from_candle(&sc(T0, "105"), T0 + I);
        fs::create_dir_all(&l.dir).unwrap();
        fs::write(
            l.dir.join("2027-01.csv"),
            format!("{HEADER}\n{}\n", r.to_csv()),
        )
        .unwrap();
        assert!(l.load().unwrap_err().contains("wrong month"));
        fs::remove_dir_all(&root).unwrap();
    }

    #[test]
    fn jsonl_append_is_idempotent_and_detects_conflicts() {
        let root = tmp("jsonl-idempotent");
        let event = records::seal_event_value(serde_json::json!({
            "type": "gap", "at": "2026-12-31T23:59:00Z"
        }))
        .unwrap();
        assert_eq!(
            append_jsonl_idempotent(&root, T0, std::slice::from_ref(&event)).unwrap(),
            1
        );
        assert_eq!(
            append_jsonl_idempotent(&root, T0, std::slice::from_ref(&event)).unwrap(),
            0
        );
        let mut conflict = serde_json::json!({
            "schema_version": records::RECORD_SCHEMA_VERSION,
            "record_id": event["record_id"],
            "type": "revision",
            "at": "2026-12-31T23:59:00Z"
        });
        conflict = records::seal_event_value(conflict).unwrap();
        assert!(append_jsonl_idempotent(&root, T0, &[conflict])
            .unwrap_err()
            .contains("conflict"));
        assert_eq!(read_jsonl(&root).unwrap().len(), 1);
        fs::remove_dir_all(&root).unwrap();
    }

    #[test]
    fn jsonl_read_detects_tampering_and_missing_directory_is_empty() {
        let root = tmp("jsonl-tamper");
        assert!(read_jsonl(&root).unwrap().is_empty());
        let event = records::seal_event_value(serde_json::json!({
            "type": "gap", "at": "2026-12-31T23:59:00Z"
        }))
        .unwrap();
        append_jsonl_idempotent(&root, T0, &[event]).unwrap();
        let path = root.join("2026-12.jsonl");
        let text = fs::read_to_string(&path)
            .unwrap()
            .replace("\"gap\"", "\"revision\"");
        fs::write(&path, text).unwrap();
        assert!(read_jsonl(&root)
            .unwrap_err()
            .contains("record_hash mismatch"));
        fs::remove_dir_all(&root).unwrap();
    }
}
