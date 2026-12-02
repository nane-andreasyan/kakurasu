"""Build the committed puzzle corpus.

Usage (from the repo root, no environment setup needed):
    python scripts/build_corpus.py [--sizes 4-15] [--count 20] [--big-count 5]
                                   [--out data/puzzles]

Difficulty is driven by shading density, not grid size, so for every size the
shading probability p is swept round-robin and puzzles are bucketed by their
measured difficulty. The sweep's range depends on n -- see P_SWEEP_SMALL
below. A summary.json records what exists.
"""

import argparse
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kakurasu.corpus import puzzle_to_dict  # noqa: E402
from kakurasu.generator import GenerationFailed, generate  # noqa: E402

# Three regimes, because what is *reachable* changes with n.
#
# n <= 10: anything is reachable, so sweep the whole range. Difficulty lives
#   in the MIDDLE densities -- measured at 8x8, p=0.85 gives 30 easy puzzles
#   out of 30 while p=0.35 gives 24 medium out of 30; at 10x10, p=0.50 gives
#   30 hard out of 30. The old 0.40-0.85 sweep sat on the easy side of that,
#   which is why every 4x4-7x7 puzzle used to come out easy and the solver
#   explored 0 nodes on all of them. The span matters as much as the mean:
#   centring on 0.5 would give 10x10 no easy puzzles at all.
# 11 <= n <= 12: balanced generation has failed by here (p=0.5 produced no
#   uniquely-solvable grid in 200 tries at 11x11), so stay on the dense end.
# n >= 13: only the far end still works.
P_SWEEP_SMALL = [0.20, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.70, 0.80]
P_SWEEP = [0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85]
P_SWEEP_BIG = [0.90, 0.85, 0.80, 0.75, 0.70, 0.65]  # n >= 13: uniqueness rate collapses at low p
MAX_ATTEMPTS = 60
MAX_ROUNDS = 12
SMALL_TO = 10
BIG_FROM = 13
# Every one of the 2^16 grids was enumerated and classified: all 64,382
# uniquely solvable 4x4 boards are 'easy'. Propagation always finishes a 4x4,
# so there is nothing for the difficulty top-up to find at or below this size.
NO_HARD_ABOVE_EASY = 4


def parse_sizes(text: str) -> list[int]:
    if "-" in text:
        lo, hi = text.split("-")
        return list(range(int(lo), int(hi) + 1))
    return [int(x) for x in text.split(",")]


def build_size(n: int, count: int, budget_s: float) -> list:
    puzzles, seen = [], set()
    sweep = (P_SWEEP_SMALL if n <= SMALL_TO
             else P_SWEEP_BIG if n >= BIG_FROM else P_SWEEP)
    t_end = time.perf_counter() + budget_s
    for rnd in range(MAX_ROUNDS):
        for pi, p in enumerate(sweep):
            if len(puzzles) >= count or time.perf_counter() > t_end:
                return _top_up_rare(n, puzzles, seen, sweep, count, t_end)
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
    return _top_up_rare(n, puzzles, seen, sweep, count, t_end)


def _top_up_rare(n, puzzles, seen, sweep, count, t_end) -> list:
    """Swap surplus easies for any difficulty the round-robin missed.

    Taking the first `count` puzzles found biases the set towards whatever is
    common, and below 7x7 that is overwhelmingly 'easy': sampling 4000 grids
    per size found medium in 0.23% of 5x5 and 2.3% of 6x6. Those exist and are
    worth having, so spend any leftover budget hunting for the missing kinds
    and displace an easy puzzle for each one found.

    4x4 is a special case with nothing to find: all 64,382 uniquely solvable
    4x4 boards are easy -- that is exhaustive, every one of the 2^16 grids was
    enumerated and classified. Propagation always finishes a 4x4, so the
    difficulty selector there is honestly empty and the API says so.
    """
    have = {d for d in (z.difficulty for z in puzzles)}
    missing = [d for d in ("medium", "hard") if d not in have]
    if not missing or len(puzzles) < count or n <= NO_HARD_ABOVE_EASY:
        # n == 4 exits here having spent nothing: there is provably no 4x4
        # worth hunting for, so the search would burn the whole budget to
        # confirm it. Above 4x4 the hunt is slow but not futile, and the
        # budget is the only sensible bound on a rare-event search.
        return puzzles
    rng = random.Random(n * 7919)
    while missing and time.perf_counter() < t_end:
        p = rng.choice(sweep)
        try:
            pz = generate(n, rng.randrange(2**31), p=p, max_attempts=MAX_ATTEMPTS)
        except GenerationFailed:
            continue
        if pz.difficulty not in missing or (pz.rows, pz.cols) in seen:
            continue
        spare = next((i for i, z in enumerate(puzzles) if z.difficulty == "easy"), None)
        if spare is None:
            break
        seen.add((pz.rows, pz.cols))
        puzzles[spare] = pz
        missing.remove(pz.difficulty)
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
