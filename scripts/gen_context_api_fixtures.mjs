// Usage: node scripts/gen_context_api_fixtures.mjs <path to a Worker cpx-context-api.js> <pulseworker-v1|pulseworker-v2> crates/cpx-ingest/tests/fixtures/context_api
// Runs the real Worker handler with mocked upstreams; no network, no real token or key.
// Generates context-api-v1 fixtures by running the real Worker handlers with mocked upstreams.
import { writeFileSync, mkdirSync } from "node:fs";
const [, , modPath, worker, outDir] = process.argv;
const { handleCryptoPredictContextApi } = await import(modPath);
const TOKEN = "t".repeat(40);
const env = { CPX_READ_TOKEN_V1: TOKEN, CPX_READ_TOKEN_V2: TOKEN, FRED_API_KEY: "fred-key-not-real" };
const now = Date.parse("2026-12-20T06:00:00.000Z");
const upstream = {
  "api.stlouisfed.org": { observations: [{ realtime_start: "2026-12-20", realtime_end: "2026-12-20", date: "2026-12-18", value: "4.17" }, { realtime_start: "2026-12-20", realtime_end: "2026-12-20", date: "2026-12-19", value: "." }] },
  "/api/v3/global": { data: { active_cryptocurrencies: 1, market_cap_percentage: { btc: 57.1 }, updated_at: 1797746400 } },
  "/api/v3/coins/markets": [{ id: "bitcoin", symbol: "btc", current_price: 101234.5, last_updated: "2026-12-20T05:59:00.000Z" }],
  "/market_chart": { prices: [[1797742800000, 101000.1]], market_caps: [[1797742800000, 2.0e12]], total_volumes: [[1797742800000, 3.1e10]] },
};
globalThis.fetch = async (url) => {
  const u = String(url);
  const key = Object.keys(upstream).find((k) => u.includes(k));
  return new Response(JSON.stringify(upstream[key]), { status: 200, headers: { "content-type": "application/json" } });
};
const cases = worker === "pulseworker-v1"
  ? { health: "/v1/context/health", fred_dgs10: "/v1/context/fred/series/DGS10/observations?observation_start=2026-12-01&observation_end=2026-12-19",
      coingecko_global: "/v1/context/coingecko/global", coingecko_markets: "/v1/context/coingecko/markets?ids=bitcoin&vs_currency=usd",
      coingecko_market_chart: "/v1/context/coingecko/coins/bitcoin/market-chart?vs_currency=usd&days=1", bad_series: "/v1/context/fred/series/DGS2/observations?observation_start=2026-12-01&observation_end=2026-12-19" }
  : { health: "/v1/context/health", fred_dgs2: "/v1/context/fred/series/DGS2/observations?observation_start=2026-12-01&observation_end=2026-12-19",
      coingecko_markets_forbidden: "/v1/context/coingecko/markets?ids=bitcoin&vs_currency=usd" };
mkdirSync(outDir, { recursive: true });
const tag = worker === "pulseworker-v1" ? "v1" : "v2";
for (const [name, path] of Object.entries(cases)) {
  const res = await handleCryptoPredictContextApi(new Request("https://worker.example" + path, { headers: { Authorization: "Bearer " + TOKEN } }), env, worker, now);
  const body = await res.json();
  if (body.request_id) body.request_id = "fixture-request-id";
  writeFileSync(`${outDir}/${tag}_${name}.json`, JSON.stringify({ status: res.status, body }, null, 1) + "\n");
}
const unauth = await handleCryptoPredictContextApi(new Request("https://worker.example/v1/context/health"), env, worker, now);
writeFileSync(`${outDir}/${tag}_unauthorized.json`, JSON.stringify({ status: unauth.status, body: await unauth.json() }, null, 1) + "\n");
