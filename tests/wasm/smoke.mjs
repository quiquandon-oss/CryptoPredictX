// Wasm smoke test. Loads the release module in a V8 host (Node) and calls
// the same ABI that the Supabase Edge Function wrapper uses.
// Usage: node tests/wasm/smoke.mjs <path-to-cpx_wasm.wasm>
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";

const path = process.argv[2];
const { instance } = await WebAssembly.instantiate(readFileSync(path), {});
const x = instance.exports;

function call(fn, obj) {
  const input = new TextEncoder().encode(JSON.stringify(obj));
  const ptr = x.cpx_alloc(input.length);
  new Uint8Array(x.memory.buffer, ptr, input.length).set(input);
  const res = x[fn](ptr, input.length);
  x.cpx_free(ptr, input.length);
  const len = new DataView(x.memory.buffer).getUint32(res, true);
  const out = new TextDecoder().decode(new Uint8Array(x.memory.buffer, res + 8, len));
  x.cpx_free_result(res);
  return JSON.parse(out);
}

const I = 900000;
const L = 17;
const model = {
  model_version: "baseline-uniform", feature_set: "fs-1",
  mean: Array(6).fill(0), scale: Array(6).fill(1),
  weights: [Array(6).fill(0), Array(6).fill(0), Array(6).fill(0)], bias: [0, 0, 0],
};
const req = (now) => ({
  asset: "BTC", horizon: "1h", now, last_candle_open_time: 100 * I, interval_ms: I,
  max_staleness_ms: 2 * I,
  window: { close: Array(L).fill(100), high: Array(L).fill(101), low: Array(L).fill(99) },
  model,
});

const ok = call("cpx_forecast", req(101 * I));
assert.equal(ok.status, "FORECAST");
assert.ok(Math.abs(ok.p_up - 1 / 3) < 1e-12);
assert.equal(call("cpx_forecast", req(110 * I)).status, "NO_PREDICTION");
assert.equal(call("cpx_forecast", { bad: true }).status, "ERROR");

const v = call("cpx_validate", {
  interval_ms: I, now: 3 * I,
  candles: [
    { open_time: 0, open: 1, high: 2, low: 0.5, close: 1.5, volume: 3 },
    { open_time: 2 * I, open: 1, high: 2, low: 0.5, close: 1.5, volume: 3 },
  ],
});
assert.equal(v.accepted.length, 2);
assert.equal(v.gaps[0].missing, 1);

// Rough CPU check: 1,000 forecasts. The Edge Function CPU limit is 2 s per request.
const t0 = performance.now();
for (let i = 0; i < 1000; i++) call("cpx_forecast", req(101 * I));
const ms = performance.now() - t0;
console.log(`wasm smoke: PASS; size=${readFileSync(path).length} bytes; 1000 forecasts in ${ms.toFixed(1)} ms`);
