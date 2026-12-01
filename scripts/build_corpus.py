"""Build the committed puzzle corpus.

Usage (from the repo root, no environment setup needed):
    python scripts/build_corpus.py [--sizes 4-15] [--count 20] [--big-count 5]
                                   [--out data/puzzles]

Difficulty is driven by shading density, not grid size, so for every size the
shading probability p is swept (0.40-0.85) round-robin and puzzles are
bucketed by their measured difficulty. A summary.json records what exists.
"""

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kakurasu.corpus import puzzle_to_dict  # noqa: E402
from kakurasu.generator import GenerationFailed, generate  # noqa: E402

P_SWEEP = [0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85]
P_SWEEP_BIG = [0.90, 0.85, 0.80, 0.75, 0.70, 0.65]  # n >= 13: uniqueness rate collapses at low p
MAX_ATTEMPTS = 60
MAX_ROUNDS = 12
BIG_FROM = 13


def parse_sizes(text: str) -> list[int]:
    if "-" in text:
        lo, hi = text.split("-")
        return list(range(int(lo), int(hi) + 1))
    return [int(x) for x in text.split(",")]


def build_size(n: int, count: int, budget_s: float) -> list:
    puzzles, seen = [], set()
    sweep = P_SWEEP_BIG if n >= BIG_FROM else P_SWEEP
    t_end = time.perf_counter() + budget_s
    for rnd in range(MAX_ROUNDS):
        for pi, p in enumerate(sweep):
            if len(puzzles) >= count or time.perf_counter() > t_end:
                return puzzles
            seed = n * 1_000_000 + rnd * 10_000 + pi * 100
            try:
                pz = generate(n, seed, p=p, max_attempts=MAX_ATTEMPTS)
            except GenerationFailed:
                continue
            key = (pz.rows, pz.cols)
            if key in seen:
                continue
            seen.add(key)
            puzzles.append(pz)
    return puzzles


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", default="4-15")
    ap.add_argument("--count", type=int, default=20, help="puzzles per size up to 12")
    ap.add_argument("--big-count", type=int, default=5, help="puzzles per size above 12")
    ap.add_argument("--budget", type=float, default=300.0, help="seconds per size")
    ap.add_argument("--out", default="data/puzzles")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    t_all = time.perf_counter()
    for n in parse_sizes(args.sizes):
        t0 = time.perf_counter()
        puzzles = build_size(n, args.count if n <= 12 else args.big_count, args.budget)
        puzzles.sort(key=lambda z: (z.p, z.seed_used))
        with open(out / f"n{n:02d}.json", "w", encoding="utf-8") as f:
            json.dump([puzzle_to_dict(z) for z in puzzles], f, separators=(",", ":"))
        summary_line = {}
        for z in puzzles:
            summary_line[z.difficulty] = summary_line.get(z.difficulty, 0) + 1
        print(f"{n}x{n}: {len(puzzles)} puzzles {dict(sorted(summary_line.items()))} "
              f"({time.perf_counter() - t0:.1f}s)", flush=True)
    write_summary(out)
    print(f"total {time.perf_counter() - t_all:.1f}s")


def write_summary(out: Path) -> None:
    """Summarise every n*.json on disk, so partial rebuilds stay consistent."""
    summary: dict = {}
    for path in sorted(out.glob("n[0-9][0-9].json")):
        n = int(path.stem[1:])
        diff: dict = {}
        for d in json.load(open(path, encoding="utf-8")):
            e = diff.setdefault(d["difficulty"], {"count": 0, "p_values": set()})
            e["count"] += 1
            e["p_values"].add(d["p"])
        summary[str(n)] = {
            "total": sum(e["count"] for e in diff.values()),
            "difficulty": {k: {"count": v["count"], "p_values": sorted(v["p_values"])}
                           for k, v in sorted(diff.items())},
        }
    with open(out / "summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
