"""C2 benchmark runner (QUI-34 WP01, plan v2.3).

One fresh process per (models, workload). Measures cold start, warm latency,
peak RSS, CPU time and output validity. Synthetic data only. Sandbox only:
this is NOT a production-host measurement.

Usage: python run_model.py <models> <n_assets> <repeats>
  models: chronos3 | tfm3 | tfm25 | chronos3+tfm3 | chronos3+tfm25
"""
import json, os, resource, sys, time

T0 = time.perf_counter()
CPU0 = time.process_time()

import numpy as np
import torch

torch.set_num_threads(int(os.environ.get("BENCH_THREADS", "4")))

CONTEXT = 2048          # 15-min bars, about 21.3 days
PRED = 96               # 24h at 15-min bars; 1h = step 4, 4h = step 16
HORIZON_STEPS = {"1h": 4, "4h": 16, "24h": 96}
QL = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]


def series(n_assets):
    out = []
    for i in range(n_assets):
        rng = np.random.default_rng(1000 + i)
        r = rng.normal(0, 0.003 * (1 + i % 5 * 0.4), CONTEXT)
        out.append((100.0 * (i + 1) * np.exp(np.cumsum(r))).astype(np.float32))
    return out


def load(name):
    if name == "chronos3":
        from chronos import Chronos3Pipeline
        p = Chronos3Pipeline.from_pretrained("amazon/chronos-3", device_map="cpu",
                                             revision="82143e8cca0640097599f53020829e66423e1f20")
        def run(xs):
            q, _ = p.predict_quantiles(inputs=list(xs), prediction_length=PRED, quantile_levels=QL)
            return [t.squeeze(0).numpy() for t in q]          # (PRED, 9)
        return run
    if name == "tfm3":
        from timesfm import TimesFM3Forecaster
        m = TimesFM3Forecaster.from_pretrained(os.environ["TFM3_PATH"], device="cpu")
        def run(xs):
            outs = list(m.predict_batch(contexts=list(xs), horizon=PRED, return_quantiles=True))
            return [np.asarray(o.quantiles)[:PRED] for o in outs]
        return run
    if name == "tfm25":
        import timesfm
        m = timesfm.TimesFM_2p5_200M_torch.from_pretrained(
            "google/timesfm-2.5-200m-pytorch", revision="1d952420fba87f3c6dee4f240de0f1a0fbc790e3")
        m.compile(timesfm.ForecastConfig(max_context=CONTEXT, max_horizon=128, normalize_inputs=True,
                                         use_continuous_quantile_head=True, fix_quantile_crossing=True))
        def run(xs):
            _, q = m.forecast(horizon=PRED, inputs=list(xs))
            return [qq[:PRED, 1:10] for qq in q]                # drop mean column -> 9 quantiles
        return run
    raise SystemExit(f"unknown model {name}")


def valid(qs, n):
    if len(qs) != n:
        return False, f"got {len(qs)} outputs for {n} inputs"
    for q in qs:
        q = np.asarray(q, dtype=np.float64)
        if q.shape[0] < PRED or q.shape[-1] != 9:
            return False, f"shape {q.shape}"
        if not np.all(np.isfinite(q)):
            return False, "non-finite"
        if np.any(np.diff(q, axis=-1) < -1e-6):
            return False, "quantile crossing"
    return True, "ok"


def main():
    names, n, reps = sys.argv[1].split("+"), int(sys.argv[2]), int(sys.argv[3])
    xs = series(n)
    t_imp = time.perf_counter() - T0
    runners, load_s = {}, {}
    for nm in names:
        t = time.perf_counter(); runners[nm] = load(nm); load_s[nm] = round(time.perf_counter() - t, 3)
    res = {"models": names, "n_assets": n, "context": CONTEXT, "pred_len": PRED,
           "horizon_steps": HORIZON_STEPS, "threads": torch.get_num_threads(),
           "import_s": round(t_imp, 3), "load_s": load_s, "runs": []}
    for k in range(reps + 1):                                   # run 0 = first (cold) call
        row = {}
        tc = time.perf_counter()
        for nm in names:
            t = time.perf_counter(); qs = runners[nm](xs); dt = time.perf_counter() - t
            ok, why = valid(qs, n)
            row[nm] = {"s": round(dt, 3), "valid": ok, "why": why}
        row["cycle_s"] = round(time.perf_counter() - tc, 3)
        res["runs"].append(row)
    warm = [r["cycle_s"] for r in res["runs"][1:]]
    res["cold_start_s"] = round(t_imp + sum(load_s.values()) + res["runs"][0]["cycle_s"], 3)
    res["warm_cycle_s"] = {"median": round(float(np.median(warm)), 3), "min": min(warm), "max": max(warm)} if warm else None
    ru = resource.getrusage(resource.RUSAGE_SELF)
    res["peak_rss_mb"] = round(ru.ru_maxrss / 1024, 1)
    res["cpu_s_total"] = round(time.process_time() - CPU0, 2)
    res["wall_s_total"] = round(time.perf_counter() - T0, 2)
    res["all_valid"] = all(r[nm]["valid"] for r in res["runs"] for nm in names)
    print(json.dumps(res))


if __name__ == "__main__":
    main()
