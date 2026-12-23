// Usage: node scripts/gen_context_api_fixtures.mjs <path to a Worker cpx-context-api.js> <pulseworker-v1|pulseworker-v2> crates/cpx-ingest/tests/fixtures/context_api
// Runs the real Worker handler with mocked upstreams; no network, no real token or key.
// Generates context-api-v1 fixtures for permitted non-FRED routes only.
//
// Historical note (QUI-69 / QUI-71): FRED is DROPPED by owner policy.
// The already committed `v1_fred_dgs10.json`, `v2_fred_dgs2.json`, and `v1_bad_series.json`
// fixtures under `crates/cpx-ingest/tests/fixtures/context_api/` are retained as a read-only
// historical record only. Do not regenerate them or add FRED paths back here.
import { writeFileSync, mkdirSync } from "node:fs";

function assertNonFred(target, label) {
  const lower = String(target).toLowerCase();
  if (lower.includes("/fred/") || lower.includes("stlouisfed.org")) {
    throw new Error(`Refusing dropped FRED ${label}: ${target}`);
  }
}

const [, , modPath, worker, outDir] = process.argv;
if (!modPath || (worker !== "pulseworker-v1" && worker !== "pulseworker-v2") || !outDir) {
  throw new Error(
    "Usage: node scripts/gen_context_api_fixtures.mjs <handler-module> <pulseworker-v1|pulseworker-v2> <out-dir>",
  );
}
const { handleCryptoPredictContextApi } = await import(modPath);
const TOKEN = "t".repeat(40);
const env = { CPX_READ_TOKEN_V1: TOKEN, CPX_READ_TOKEN_V2: TOKEN };
const now = Date.parse("2026-12-20T06:00:00.000Z");
const upstream = {
  "/api/v3/global": { data: { active_cryptocurrencies: 1, market_cap_percentage: { btc: 57.1 }, updated_at: 1797746400 } },
  "/api/v3/coins/markets": [{ id: "bitcoin", symbol: "btc", current_price: 101234.5, last_updated: "2026-12-20T05:59:00.000Z" }],
  "/market_chart": { prices: [[1797742800000, 101000.1]], market_caps: [[1797742800000, 2.0e12]], total_volumes: [[1797742800000, 3.1e10]] },
};
globalThis.fetch = async (url) => {
  const u = String(url);
  assertNonFred(u, "upstream URL");
  const key = Object.keys(upstream).find((k) => u.includes(k));
  if (!key) {
    throw new Error(`No mock upstream configured for ${u}`);
  }
  return new Response(JSON.stringify(upstream[key]), { status: 200, headers: { "content-type": "application/json" } });
};
const cases = worker === "pulseworker-v1"
  ? {
      health: "/v1/context/health",
      coingecko_global: "/v1/context/coingecko/global",
      coingecko_markets: "/v1/context/coingecko/markets?ids=bitcoin&vs_currency=usd",
      coingecko_market_chart: "/v1/context/coingecko/coins/bitcoin/market-chart?vs_currency=usd&days=1",
    }
  : {
      health: "/v1/context/health",
      coingecko_markets_forbidden: "/v1/context/coingecko/markets?ids=bitcoin&vs_currency=usd",
    };
mkdirSync(outDir, { recursive: true });
const tag = worker === "pulseworker-v1" ? "v1" : "v2";
for (const [name, path] of Object.entries(cases)) {
  assertNonFred(path, `route ${name}`);
  const res = await handleCryptoPredictContextApi(
    new Request("https://worker.example" + path, { headers: { Authorization: "Bearer " + TOKEN } }),
    env,
    worker,
    now,
  );
  const body = await res.json();
  if (body.request_id) body.request_id = "fixture-request-id";
  writeFileSync(`${outDir}/${tag}_${name}.json`, JSON.stringify({ status: res.status, body }, null, 1) + "\n");
}
const unauth = await handleCryptoPredictContextApi(new Request("https://worker.example/v1/context/health"), env, worker, now);
writeFileSync(`${outDir}/${tag}_unauthorized.json`, JSON.stringify({ status: unauth.status, body: await unauth.json() }, null, 1) + "\n");
