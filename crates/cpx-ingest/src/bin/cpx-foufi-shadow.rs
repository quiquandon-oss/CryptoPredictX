//! Offline CLI wrapper around the reviewed `QUI-74` Foufi Atom parser (`cpx_ingest::foufi`).
//!
//! Zero network calls, zero secrets, zero production ledger writes.
//! Reads an XML file from `--input`, splits entries into strictly separated Storage B outputs:
//! - `--public-out <dir>/foufi/<YYYY-MM>.jsonl`: `FoufiPublicRecord` only (no title/description/XML).
//! - `--private-out <dir>/foufi/<YYYY-MM>.jsonl`: `FoufiPrivateRecord` only (private repo target).
//!
//! Video IDs listed in `<private-out>/foufi/blocked_ids.txt` (one per line, written by
//! `scripts/foufi_purge.py` at a takedown) are skipped: nothing is stored for them again.
//!
//! Stdout and stderr NEVER include feed text, titles, descriptions, or raw parser errors.

use cpx_ingest::foufi::{
    parse_foufi_feed, ExistingVersions, FoufiConfig, FoufiPrivateRecord, FoufiPublicRecord,
};
use cpx_ingest::macro_snapshot::iso_utc_from_unix;
use std::collections::{BTreeMap, BTreeSet};
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::{Instant, SystemTime, UNIX_EPOCH};

struct Args {
    input: PathBuf,
    public_out: PathBuf,
    private_out: PathBuf,
    existing_public: Option<PathBuf>,
    wall_start_utc: Option<String>,
    wall_after_utc: Option<String>,
    elapsed_secs: Option<f64>,
}

fn parse_args() -> Result<Args, &'static str> {
    let mut input = None;
    let mut public_out = None;
    let mut private_out = None;
    let mut existing_public = None;
    let mut wall_start_utc = None;
    let mut wall_after_utc = None;
    let mut elapsed_secs = None;

    let mut it = std::env::args().skip(1);
    while let Some(flag) = it.next() {
        let val = it.next().ok_or("missing_flag_value")?;
        match flag.as_str() {
            "--input" => input = Some(PathBuf::from(val)),
            "--public-out" => public_out = Some(PathBuf::from(val)),
            "--private-out" => private_out = Some(PathBuf::from(val)),
            "--existing-public" => existing_public = Some(PathBuf::from(val)),
            "--wall-start-utc" => wall_start_utc = Some(val),
            "--wall-after-utc" => wall_after_utc = Some(val),
            "--elapsed-secs" => {
                elapsed_secs = Some(val.parse::<f64>().map_err(|_| "invalid_elapsed_secs")?);
            }
            _ => return Err("unknown_flag"),
        }
    }

    Ok(Args {
        input: input.ok_or("missing_input")?,
        public_out: public_out.ok_or("missing_public_out")?,
        private_out: private_out.ok_or("missing_private_out")?,
        existing_public,
        wall_start_utc,
        wall_after_utc,
        elapsed_secs,
    })
}

fn load_existing_versions(dir: &Path) -> Result<ExistingVersions, &'static str> {
    let mut existing = ExistingVersions::new();
    let foufi_dir = dir.join("foufi");
    if !foufi_dir.exists() {
        return Ok(existing);
    }
    let rd = fs::read_dir(&foufi_dir).map_err(|_| "existing_dir_unreadable")?;
    for entry in rd {
        let path = entry.map_err(|_| "existing_dir_entry_error")?.path();
        if path.extension().and_then(|e| e.to_str()) != Some("jsonl") {
            continue;
        }
        let content = fs::read_to_string(&path).map_err(|_| "existing_file_unreadable")?;
        for line in content.lines() {
            let trimmed = line.trim();
            if trimmed.is_empty() {
                continue;
            }
            let rec: FoufiPublicRecord =
                serde_json::from_str(trimmed).map_err(|_| "existing_record_invalid")?;
            let key = (rec.video_id, rec.content_sha256);
            let slot = existing.entry(key).or_insert(0);
            if rec.version > *slot {
                *slot = rec.version;
            }
        }
    }
    Ok(existing)
}

fn month_key(iso_utc: &str) -> Result<&str, &'static str> {
    if iso_utc.len() < 7 || !iso_utc.is_ascii() {
        return Err("invalid_month_key");
    }
    Ok(&iso_utc[..7])
}

fn append_jsonl_lines(path: &Path, lines: &[String]) -> Result<(), &'static str> {
    if lines.is_empty() {
        return Ok(());
    }
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|_| "output_dir_create_failed")?;
    }
    let mut file = OpenOptions::new()
        .create(true)
        .append(true)
        .open(path)
        .map_err(|_| "output_file_open_failed")?;
    for line in lines {
        writeln!(file, "{line}").map_err(|_| "output_file_write_failed")?;
    }
    Ok(())
}

fn load_private_keys(path: &Path) -> Result<BTreeSet<(String, String)>, &'static str> {
    let mut keys = BTreeSet::new();
    if !path.exists() {
        return Ok(keys);
    }
    let content = fs::read_to_string(path).map_err(|_| "private_existing_unreadable")?;
    for line in content.lines() {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let rec: FoufiPrivateRecord =
            serde_json::from_str(trimmed).map_err(|_| "private_existing_invalid")?;
        keys.insert((rec.video_id, rec.content_sha256));
    }
    Ok(keys)
}

/// Video IDs removed by a takedown. No file means none; an invalid line is an error.
fn load_blocked_ids(private_out: &Path) -> Result<BTreeSet<String>, &'static str> {
    let path = private_out.join("foufi").join("blocked_ids.txt");
    if !path.exists() {
        return Ok(BTreeSet::new());
    }
    let content = fs::read_to_string(path).map_err(|_| "blocked_ids_unreadable")?;
    content
        .lines()
        .map(|line| {
            let valid = !line.is_empty()
                && line
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-');
            valid.then(|| line.to_string()).ok_or("blocked_ids_invalid")
        })
        .collect()
}

fn run() -> Result<usize, &'static str> {
    let args = parse_args()?;
    let xml_bytes = fs::read(&args.input).map_err(|_| "input_read_failed")?;

    let mono_start = Instant::now();
    let now_unix = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| "clock_before_epoch")?
        .as_secs();
    let now_iso = iso_utc_from_unix(now_unix);
    let wall_start = args.wall_start_utc.as_deref().unwrap_or(&now_iso);
    let wall_after = args.wall_after_utc.as_deref().unwrap_or(&now_iso);
    let elapsed = args
        .elapsed_secs
        .unwrap_or_else(|| mono_start.elapsed().as_secs_f64());

    let existing = match args.existing_public.as_deref() {
        Some(dir) => load_existing_versions(dir)?,
        None => ExistingVersions::new(),
    };

    let cfg = FoufiConfig::default();
    let blocked = load_blocked_ids(&args.private_out)?;
    let mut entries =
        parse_foufi_feed(&xml_bytes, &cfg, wall_start, wall_after, elapsed, &existing)
            .map_err(|_| "foufi_parse_failed")?;
    entries.retain(|entry| !blocked.contains(&entry.public.video_id));

    if entries.is_empty() {
        return Ok(0);
    }

    let mut pub_by_month: BTreeMap<String, Vec<String>> = BTreeMap::new();
    let mut priv_by_month: BTreeMap<String, Vec<String>> = BTreeMap::new();

    for entry in &entries {
        let ym = month_key(&entry.public.published_utc)?.to_string();
        let pub_line =
            serde_json::to_string(&entry.public).map_err(|_| "public_serialize_failed")?;
        let priv_line =
            serde_json::to_string(&entry.private).map_err(|_| "private_serialize_failed")?;
        pub_by_month.entry(ym.clone()).or_default().push(pub_line);
        priv_by_month.entry(ym).or_default().push(priv_line);
    }

    for (ym, lines) in pub_by_month {
        let path = args.public_out.join("foufi").join(format!("{ym}.jsonl"));
        append_jsonl_lines(&path, &lines)?;
    }

    for (ym, lines) in priv_by_month {
        let path = args.private_out.join("foufi").join(format!("{ym}.jsonl"));
        let existing_priv = load_private_keys(&path)?;
        let mut to_append = Vec::new();
        for line in lines {
            let rec: FoufiPrivateRecord =
                serde_json::from_str(&line).map_err(|_| "private_serialize_failed")?;
            if existing_priv.contains(&(rec.video_id, rec.content_sha256)) {
                continue;
            }
            to_append.push(line);
        }
        append_jsonl_lines(&path, &to_append)?;
    }

    Ok(entries.len())
}

fn main() {
    match run() {
        Ok(new_count) => {
            println!("foufi_shadow: status=ok entries_new={new_count}");
        }
        Err(reason) => {
            eprintln!("foufi_shadow: status=error reason={reason}");
            std::process::exit(1);
        }
    }
}
