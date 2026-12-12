// Supabase Edge Function wrapper for the Rust/Wasm core.
// STATUS: proof-of-concept skeleton. NOT DEPLOYED. No Supabase project exists.
//
// Design (docs/supabase/README.md, section "Wasm runtime PoC"):
// - Supabase Cron + pg_net calls this function with a shared secret header.
// - This wrapper owns all I/O (database via supabase-js, Kraken via fetch).
// - The Wasm module (cpx_wasm.wasm, built in GitLab CI) does pure computation.
// - The Edge Function CPU limit (2 s per request, Free plan) applies to this
//   wrapper plus the Wasm calls. The Node smoke test measures ~0.04 ms per forecast.

const wasmBytes = await Deno.readFile(new URL("./cpx_wasm.wasm", import.meta.url));
const { instance } = await WebAssembly.instantiate(wasmBytes, {});
const x = instance.exports as Record<string, any>;

/** Call a cpx_* export with a JSON value and return the parsed JSON result. */
export function callWasm(fn: "cpx_forecast" | "cpx_validate", value: unknown): any {
  const input = new TextEncoder().encode(JSON.stringify(value));
  const ptr = x.cpx_alloc(input.length);
  new Uint8Array(x.memory.buffer, ptr, input.length).set(input);
  const res = x[fn](ptr, input.length);
  x.cpx_free(ptr, input.length);
  const len = new DataView(x.memory.buffer).getUint32(res, true);
  const out = new TextDecoder().decode(new Uint8Array(x.memory.buffer, res + 8, len));
  x.cpx_free_result(res);
  return JSON.parse(out);
}

Deno.serve(async (req: Request) => {
  // Shared secret set with `supabase secrets set CPX_CRON_SECRET=...`. Never logged.
  const secret = Deno.env.get("CPX_CRON_SECRET");
  if (!secret || req.headers.get("x-cpx-cron-secret") !== secret) {
    return new Response("forbidden", { status: 403 });
  }
  if (req.method !== "POST") {
    return new Response("method not allowed", { status: 405 });
  }
  // PoC step 1: compute only, on a request body supplied by the caller.
  // PoC step 2 (WP06, after a project is authorised): read candles and the
  // promoted model with supabase-js, write the ledger with an idempotency key.
  const body = await req.json();
  const result = callWasm("cpx_forecast", body);
  return new Response(JSON.stringify(result), {
    headers: { "content-type": "application/json" },
  });
});
