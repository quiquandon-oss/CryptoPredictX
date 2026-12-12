//! Wasm boundary for `cpx-core`.
//!
//! ABI (no wasm-bindgen, no JS glue):
//! 1. Host calls `cpx_alloc(len)` and writes UTF-8 JSON into the returned pointer.
//! 2. Host calls `cpx_forecast(ptr, len)` or `cpx_validate(ptr, len)`.
//!    The function returns a pointer to an 8-byte header followed by the
//!    UTF-8 JSON result. Header = little-endian u32 length + u32 capacity.
//! 3. Host reads the result, then calls `cpx_free_result(ptr)`.
//!
//! The module does no I/O. The Edge Function wrapper owns database and
//! network access.

use cpx_core::candle::{validate_batch, Candle};
use cpx_core::forecast::{run, ForecastRequest};
use cpx_core::EpochMs;
use serde::{Deserialize, Serialize};

#[derive(Deserialize)]
struct ValidateRequest {
    candles: Vec<Candle>,
    interval_ms: EpochMs,
    now: EpochMs,
}

#[derive(Serialize)]
struct ErrorBody<'a> {
    status: &'a str,
    error: String,
}

/// Pure JSON handlers. Also used by native tests.
pub fn forecast_json(input: &[u8]) -> String {
    match serde_json::from_slice::<ForecastRequest>(input) {
        Ok(req) => serde_json::to_string(&run(&req)).unwrap_or_else(err),
        Err(e) => err(e),
    }
}

pub fn validate_json(input: &[u8]) -> String {
    match serde_json::from_slice::<ValidateRequest>(input) {
        Ok(r) => serde_json::to_string(&validate_batch(&r.candles, r.interval_ms, r.now))
            .unwrap_or_else(err),
        Err(e) => err(e),
    }
}

fn err(e: serde_json::Error) -> String {
    serde_json::to_string(&ErrorBody {
        status: "ERROR",
        error: e.to_string(),
    })
    .unwrap_or_else(|_| r#"{"status":"ERROR"}"#.to_string())
}

#[cfg(target_arch = "wasm32")]
mod abi {
    use std::alloc::{alloc, dealloc, Layout};

    #[no_mangle]
    pub extern "C" fn cpx_alloc(len: usize) -> *mut u8 {
        if len == 0 {
            return core::ptr::null_mut();
        }
        let layout = Layout::from_size_align(len, 1).expect("layout");
        // SAFETY: layout has non-zero size.
        unsafe { alloc(layout) }
    }

    #[no_mangle]
    /// # Safety
    /// `ptr` must come from `cpx_alloc(len)` and must not be used after this call.
    pub unsafe extern "C" fn cpx_free(ptr: *mut u8, len: usize) {
        if !ptr.is_null() && len > 0 {
            dealloc(ptr, Layout::from_size_align(len, 1).expect("layout"));
        }
    }

    fn into_result(s: String) -> *mut u8 {
        let body = s.into_bytes();
        let total = 8 + body.len();
        let layout = Layout::from_size_align(total, 4).expect("layout");
        // SAFETY: total >= 8, the buffer is written in bounds only.
        unsafe {
            let p = alloc(layout);
            if p.is_null() {
                return p;
            }
            p.cast::<u32>().write_unaligned((body.len() as u32).to_le());
            p.add(4)
                .cast::<u32>()
                .write_unaligned((total as u32).to_le());
            core::ptr::copy_nonoverlapping(body.as_ptr(), p.add(8), body.len());
            p
        }
    }

    #[no_mangle]
    /// # Safety
    /// `ptr` must come from a `cpx_forecast` or `cpx_validate` call.
    pub unsafe extern "C" fn cpx_free_result(ptr: *mut u8) {
        if ptr.is_null() {
            return;
        }
        let total = u32::from_le(ptr.add(4).cast::<u32>().read_unaligned()) as usize;
        dealloc(ptr, Layout::from_size_align(total, 4).expect("layout"));
    }

    /// # Safety
    /// `ptr..ptr+len` must be a readable buffer written by the host.
    unsafe fn input<'a>(ptr: *const u8, len: usize) -> &'a [u8] {
        if ptr.is_null() {
            &[]
        } else {
            core::slice::from_raw_parts(ptr, len)
        }
    }

    #[no_mangle]
    /// # Safety
    /// See `input`.
    pub unsafe extern "C" fn cpx_forecast(ptr: *const u8, len: usize) -> *mut u8 {
        into_result(super::forecast_json(input(ptr, len)))
    }

    #[no_mangle]
    /// # Safety
    /// See `input`.
    pub unsafe extern "C" fn cpx_validate(ptr: *const u8, len: usize) -> *mut u8 {
        into_result(super::validate_json(input(ptr, len)))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bad_json_returns_error_body() {
        let out = forecast_json(b"{not json");
        assert!(out.contains(r#""status":"ERROR""#), "{out}");
        let out = validate_json(b"[]");
        assert!(out.contains(r#""status":"ERROR""#), "{out}");
    }

    #[test]
    fn validate_round_trip() {
        let req = r#"{"interval_ms":900000,"now":2700000,"candles":[
            {"open_time":0,"open":1,"high":2,"low":0.5,"close":1.5,"volume":3},
            {"open_time":1800000,"open":1,"high":2,"low":0.5,"close":1.5,"volume":3}]}"#;
        let v: serde_json::Value = serde_json::from_str(&validate_json(req.as_bytes())).unwrap();
        assert_eq!(v["accepted"].as_array().unwrap().len(), 2);
        assert_eq!(v["gaps"][0]["missing"], 1);
    }
}
