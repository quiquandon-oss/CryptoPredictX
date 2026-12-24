"""How often does a useless source get a weight? Made-up data only; no network.

Each world has a random Bitcoin price and N sources that have nothing to do with it. The daily assessment is
repeated on 30 consecutive days with the real rules of models/source_weights.py. With `gaps`, sources also miss
origins: in turn none, 30% at random, weekends, all but one a day, and 10 of every 14 days.

Usage: python scripts/source_weights_noise_check.py [worlds] [sources] [gaps]
"""
import math
import random
import sys
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from models import source_weights as sw  # noqa: E402

DAYS = 30
PER_DAY = sw.DAY // sw.STEP
KEEP = (lambda i, u: True, lambda i, u: u > 0.3, lambda i, u: i // PER_DAY % 7 < 5, lambda i, u: i % PER_DAY == 0, lambda i, u: i // PER_DAY % 14 < 4)


def world(job):
    seed, sources, lead, gaps = job
    rng, missing = random.Random(seed), random.Random(-1 - seed)
    n = (sw.HISTORY_DAYS + DAYS) * PER_DAY
    move = [rng.gauss(0, 1) * (1.8 if rng.random() < 0.1 else 0.8) for _ in range(n + PER_DAY)]     # fat tails
    y = {i * sw.STEP: max(-4.0, min(4.0, sum(move[i:i + PER_DAY]) / 2)) for i in range(n)}
    zs = []
    for s in range(sources):
        # From fast (0) to very slow (0.98) sources, in turn. With lead, the first one really helps.
        keep, x, z = (0.0, 0.6, 0.9, 0.98)[s % 4], rng.gauss(0, 1), {}
        for i in range(n):
            x = keep * x + math.sqrt(1 - keep * keep) * rng.gauss(0, 1)
            if not gaps or KEEP[s % len(KEEP)](i, missing.random()):
                z[i * sw.STEP] = max(-3.0, min(3.0, x + (lead * y[i * sw.STEP] if s == 0 else 0)))
        zs.append(z)
    hits = []
    for day in range(DAYS):
        a, b = day * sw.DAY, (day + sw.HISTORY_DAYS) * sw.DAY
        rows = {s: sw.walk({t: v for t, v in z.items() if a <= t < b}, y) for s, z in enumerate(zs)}
        p = {s: sw.skill_test(r)[1] for s, r in rows.items() if len(r) >= sw.MIN_TEST}
        hits.append(sw.survivors(p))
    return hits


def main(worlds=80, sources=32, gaps=""):
    with Pool(4) as pool:
        noise = pool.map(world, [(i, sources, 0.0, gaps) for i in range(worlds)])
        for lead in (0.15, 0.3):
            real = pool.map(world, [(10_000 + i, sources, lead, gaps) for i in range(worlds // 4)])
            print(f"a source with true correlation about {lead / math.sqrt(1 + lead * lead):.2f} passes on {sum(0 in d for w in real for d in w) / len(real) / DAYS:.0%} of days")
    print(f"{worlds} worlds, {sources} useless sources, {DAYS} daily assessments{', with missing origins' if gaps else ''}")
    print(f"any useless source passes on a given day: {sum(bool(d) for w in noise for d in w) / worlds / DAYS:.1%}")
    print(f"any useless source passes at least once in {DAYS} days: {sum(any(w) for w in noise) / worlds:.1%}")
    print(f"one useless source has a weight on a given day: {sum(len(d) for w in noise for d in w) / worlds / DAYS / sources:.2%}")


if __name__ == "__main__":
    main(*map(int, sys.argv[1:3]), *sys.argv[3:4])
