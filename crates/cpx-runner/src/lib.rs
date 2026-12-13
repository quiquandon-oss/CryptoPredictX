//! CryptoPredict X job runner (QUI-43).
//!
//! One `tick` does the work of the current slots and then stops:
//! 1. Ingest the current 15-minute slot for every Hyperliquid instrument.
//! 2. If the current hourly slot is inside the grace window, write one
//!    ledger row per asset and horizon. A forecast is never backdated.
//! 3. Record missed hourly slots as `skipped`. They are never computed late.
//! 4. Once per UTC day, archive the SoSoValue datasets forward.
//!
//! An external scheduler starts `tick`. GitLab CI is not the scheduler.
//! The runner has no AI API dependency. Secrets come only from the
//! environment and are never logged.

#![forbid(unsafe_code)]

// The remote plaintext database feature exists only for disposable CI
// service containers. Never permit a release binary to include that path.
#[cfg(all(feature = "plaintext-test-db", not(debug_assertions)))]
compile_error!(
    "plaintext-test-db is test-only and cannot be enabled in release builds"
);

pub mod archive;
pub mod forecast;
pub mod ingest;
pub mod pg;
pub mod plan;
pub mod store;
pub mod tick;

/// Code version stored in `job_runs.code_version`.
pub const CODE_VERSION: &str = concat!("cpx-runner/", env!("CARGO_PKG_VERSION"));
