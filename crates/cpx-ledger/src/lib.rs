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
pub mod report;

use cpx_core::EpochMs;
use cpx_ingest::SourceCandle;
use std::collections::BTreeMap;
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
        Ok(Self {
            open_time,
            open: f[2].into(),
            high: f[3].into(),
            low: f[4].into(),
            close: f[5].into(),
            volume: f[6].into(),
            trades: f[7].into(),
            first_seen_utc: f[8].into(),
        })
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
        let Ok(entries) = fs::read_dir(&self.dir) else {
            return Ok(out);
        };
        let mut files: Vec<PathBuf> = entries
            .filter_map(|e| e.ok().map(|e| e.path()))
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

    /// Append rows (ascending) to their month files. Creates files with a header.
    pub fn append(&self, rows: &[Row]) -> Result<(), String> {
        fs::create_dir_all(&self.dir).map_err(|e| e.to_string())?;
        for r in rows {
            let p = self.month_file(r.open_time);
            let new_file = !p.exists();
            let mut f = fs::OpenOptions::new()
                .create(true)
                .append(true)
                .open(&p)
                .map_err(|e| format!("{}: {e}", p.display()))?;
            if new_file {
                writeln!(f, "{HEADER}").map_err(|e| e.to_string())?;
            }
            writeln!(f, "{}", r.to_csv()).map_err(|e| e.to_string())?;
        }
        Ok(())
    }
}

/// Append one JSON event line to `<root>/events/<YYYY-MM>.jsonl`.
pub fn log_event(root: &Path, now: EpochMs, event: serde_json::Value) -> Result<(), String> {
    let dir = root.join("events");
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let (y, mo, _) = civil(now);
    let p = dir.join(format!("{y:04}-{mo:02}.jsonl"));
    let mut f = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(&p)
        .map_err(|e| format!("{}: {e}", p.display()))?;
    writeln!(f, "{event}").map_err(|e| e.to_string())
}

/// Read every JSON line of every `*.jsonl` file in `dir` (sorted). Missing dir: empty.
pub fn read_jsonl(dir: &Path) -> Result<Vec<serde_json::Value>, String> {
    let mut out = Vec::new();
    let Ok(entries) = fs::read_dir(dir) else {
        return Ok(out);
    };
    let mut files: Vec<PathBuf> = entries
        .filter_map(|e| e.ok().map(|e| e.path()))
        .filter(|p| p.extension().is_some_and(|x| x == "jsonl"))
        .collect();
    files.sort();
    for p in files {
        let text = fs::read_to_string(&p).map_err(|e| format!("{}: {e}", p.display()))?;
        for l in text.lines().filter(|l| !l.is_empty()) {
            out.push(serde_json::from_str(l).map_err(|e| format!("{}: {e}", p.display()))?);
        }
    }
    Ok(out)
}

/// Append JSON lines to `<dir>/<YYYY-MM of month_of>.jsonl`.
pub fn append_jsonl(
    dir: &Path,
    month_of: EpochMs,
    lines: &[serde_json::Value],
) -> Result<(), String> {
    if lines.is_empty() {
        return Ok(());
    }
    fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    let (y, mo, _) = civil(month_of);
    let p = dir.join(format!("{y:04}-{mo:02}.jsonl"));
    let mut f = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(&p)
        .map_err(|e| format!("{}: {e}", p.display()))?;
    for l in lines {
        writeln!(f, "{l}").map_err(|e| e.to_string())?;
    }
    Ok(())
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
        l.append(&[Row::from_candle(&sc(T0 + 2 * I, "1"), T0 + 4 * I)])
            .unwrap();
        let text = fs::read_to_string(l.dir.join("2027-01.csv")).unwrap();
        assert_eq!(text.matches(HEADER).count(), 1);
        assert_eq!(l.load().unwrap().len(), 3);
        fs::remove_dir_all(&root).unwrap();
    }

    #[test]
    fn load_fails_closed_on_duplicate_or_wrong_file() {
        let root = tmp("bad");
        let l = Ledger::new(&root, "s", "BTC");
        let r = Row::from_candle(&sc(T0, "105"), T0 + I);
        l.append(&[r.clone(), r.clone()]).unwrap();
        assert!(l.load().unwrap_err().contains("duplicate"));
        fs::remove_dir_all(&root).unwrap();

        let root = tmp("wrong");
        let l = Ledger::new(&root, "s", "BTC");
        fs::create_dir_all(&l.dir).unwrap();
        fs::write(
            l.dir.join("2027-01.csv"),
            format!("{HEADER}\n{}\n", r.to_csv()),
        )
        .unwrap();
        assert!(l.load().unwrap_err().contains("wrong month"));
        fs::remove_dir_all(&root).unwrap();
    }
}
