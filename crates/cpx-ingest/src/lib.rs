//! Public market-data adapters for CryptoPredict X (QUI-35).
//!
//! Rules for this crate:
//! - Parse and request-building functions are pure. They take the current
//!   time from the caller. Tests use recorded fixtures, not the network.
//! - Network access goes only through [`transport::Transport`].
//! - No database access. The runner (QUI-43) stores the results.
//! - No API keys are required for the currently enabled public market-data adapters.
//! - Never fill a missing interval. A missing interval is a gap.

#![forbid(unsafe_code)]

pub mod context;
pub mod defillama;
pub mod error;
pub mod foufi;
pub mod hyperliquid;
pub mod kraken;
pub mod macro_data;
pub mod macro_snapshot;
pub mod source;
pub mod transport;
pub mod treasury;
pub mod universe;

pub use error::IngestError;
pub use source::{SourceBatch, SourceCandle};
