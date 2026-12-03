"""Benchmark harness: backtracking ablation + SAT over the committed corpus.

Usage (from the repo root, no environment setup needed):
    python bench/bench.py [--sizes 4-12] [--instances 15] [--timeout 5]
                          [--configs all|default|sat] [--repeats 1]
                          [--out results/raw.csv]

One CSV row per (solver, configuration, puzzle). Rows are appended and flushed
as they complete, so an interrupted run keeps its work. Solvers run with
tracing OFF (building event dicts inside the search loop would contaminate the
timings). Instances are the first `--instances` puzzles of each corpus size,
so a run is reproducible; `seed_used` identifies each one.

Skip rule: a configuration that times out on every instance at size k is not
run at k+1 and above; one `skipped=True` row per skipped (config, size) is
recorded instead.

Duplicate configurations: propagation implies the filtering forward_check
provides, so (forward_check=False, propagate=True) behaves exactly like
(True, True). All 16 are still run (so the claim is checkable from the data),
and the four redundant ones carry `duplicate_of` naming their twin.
"""

import argparse
import csv
import itertools
import sys
import uuid
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kakurasu import backtracking, sat_solver  # noqa: E402
from kakurasu.board import Board, validate  # noqa: E402
from kakurasu.corpus import load  # noqa: E402
from kakurasu.trace import TraceRecorder  # noqa: E402

TOGGLES = ("forward_check", "propagate", "white_first", "fewest_first")
FIELDS = [
    "run_id", "timeout_s", "solver", "size", "instance", "seed_used", "difficulty",
    *TOGGLES, "duplicate_of",
    "solved", "solved_in_budget", "timed_out", "probe_complete", "skipped",
    "repeats", "runtime_ms", "to_solution_ms",
    "nodes", "backtracks", "cells_forced", "patterns_pruned", "presearch_ms",
    "setup_ms", "solved_by_propagation_alone",
    "conflicts", "decisions", "propagations", "n_vars", "n_clauses",
    "encode_ms", "solve_ms", "probe_ms", "backend",
]


def _flag(b: bool) -> str:
    return "1" if b else "0"


def _key(opts: dict) -> str:
    return "/".join(str(opts[t]) for t in TOGGLES)


def backtracking_configs(which: str) -> list[dict]:
    if which == "sat":
        return []
    combos = [dict(zip(TOGGLES, v)) for v in itertools.product((True, False), repeat=4)]
    if which == "default":
        return [dict.fromkeys(TOGGLES, True)]
    combos.reverse()  # all-on first, all-off last
    return combos


def duplicate_of(opts: dict) -> str:
    if not opts["forward_check"] and opts["propagate"]:
        return _key({**opts, "forward_check": True})
    return ""


def _run_once(solver: str, opts: dict | None, puzzle, timeout: float) -> dict:
    board = Board(puzzle.n, puzzle.rows, puzzle.cols)
    rec = TraceRecorder(enabled=False)
    if solver == "backtracking":
        res = backtracking.solve(board, backtracking.Options(**opts), rec, timeout_s=timeout)
    else:
        res = sat_solver.solve(board, rec, timeout_s=timeout)
    return {"result": res, "m": res.metrics,
            "solved": res.solution is not None and validate(board, res.solution).solved}


def _row(solver, opts, puzzle, idx, timeout, repeats, run_id) -> dict:
    """One CSV row per (solver, config, instance), from ONE of the repeats.

    The row reports the median-runtime run in full — its flags and its
    counters, not just its time. Taking ``statistics.median`` of the runtimes
    while reading every other field off ``runs[0]`` produced a row that
    described no single measurement: runtimes of 4.9, 5.0 and 5.1 s against a
    5 s budget gave the median 5.0 s beside run 0's `timed_out` and run 0's
    node counts. With an even number of repeats the lower of the two middle
    runs is taken, because a real measurement is worth more here than the
    average of two.
    """
    runs = [_run_once(solver, opts, puzzle, timeout) for _ in range(repeats)]
    chosen = sorted(runs, key=lambda r: r["m"]["runtime_ms"])[(len(runs) - 1) // 2]
    m = chosen["m"]
    to_sol = (m["to_solution_ms"] if "to_solution_ms" in m
              else (m["runtime_ms"] if chosen["solved"] else None))
    row = {f: "" for f in FIELDS}
    row.update(
        run_id=run_id, timeout_s=timeout, solver=solver, size=puzzle.n, instance=idx, seed_used=puzzle.seed_used,
        difficulty=puzzle.difficulty, skipped=False, repeats=repeats,
        solved=chosen["solved"], timed_out=chosen["result"].timed_out,
        # Backtracking has no probing phase, so it is vacuously complete.
        probe_complete=m.get("probe_complete", True),
        runtime_ms=round(m["runtime_ms"], 4),
        # Time with an answer in hand. Backtracking returns the moment it has
        # one, so its whole runtime is that time; SAT then probes for
        # uniqueness, which backtracking never does, so its probing is
        # excluded here exactly as it is in the app's metrics table.
        to_solution_ms=round(to_sol, 4) if to_sol is not None else "",
        # The only honest answer to "did it answer inside the budget". Neither
        # flag can say: `timed_out` is true for an overrun that still produced
        # a grid, and `probe_complete` goes false either way, because a solve
        # that overran makes the first probe abort immediately.
        solved_in_budget=bool(chosen["solved"] and to_sol is not None
                              and to_sol <= timeout * 1000.0),
    )
    if opts:
        row.update(opts, duplicate_of=duplicate_of(opts))
    if solver == "backtracking":
        # `conflicts` is shared with the SAT rows on purpose: both count a
        # choice that turned out to be wrong, and the metrics table shows them
        # against each other as a share of the choices each solver made. Note
        # it is NOT `backtracks`, which increments after every value tried.
        row.update(nodes=m["nodes_explored"], backtracks=m["backtracks"],
                   conflicts=m["conflicts"],
                   cells_forced=m["cells_forced_by_propagation"],
                   patterns_pruned=m["patterns_pruned"],
                   presearch_ms=round(m["presearch_ms"], 4),
                   setup_ms=round(m["setup_ms"], 4),
                   solved_by_propagation_alone=m["solved_by_propagation_alone"])
    else:
        row.update(conflicts=m["conflicts"], decisions=m["decisions"],
                   propagations=m["propagations"], n_vars=m["n_vars"],
                   n_clauses=m["n_clauses"], encode_ms=round(m["encode_ms"], 4),
                   solve_ms=round(m["solve_ms"], 4), probe_ms=round(m["probe_ms"], 4),
                   backend=m["backend"])
    return row


def run_bench(sizes, instances, out, timeout=5, configs="all", repeats=1,
              progress=None) -> None:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    plan = [("backtracking", o) for o in backtracking_configs(configs)]
    if configs in ("all", "default", "sat"):
        plan.append(("sat", None))
    else:
        raise ValueError(f"unknown configs {configs!r}")
    corpus = {n: load(n)[:instances] for n in sizes}

    # Warm up each configuration once, untimed and unrecorded: a first call is
    # measurably slower and would put a bump at the left edge of the curve.
    warm = next(iter(corpus.values()), [])
    for solver, opts in plan:
        if warm:
            _run_once(solver, opts, warm[0], timeout)

    # one id per invocation; plots.py uses it to name the culprit when a file
    # holds the same measurement twice
    run_id = time.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
    new_file = not out.exists() or out.stat().st_size == 0
    skip_from: dict[tuple, int] = {}
    with out.open("a", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        if new_file:
            w.writeheader()
        for n in sizes:
            for solver, opts in plan:
                ck = (solver, _key(opts) if opts else "")
                if ck in skip_from:
                    row = {x: "" for x in FIELDS}
                    row.update(run_id=run_id, timeout_s=timeout, solver=solver, size=n, skipped=True,
                               solved="", timed_out="",
                               **(dict(opts, duplicate_of=duplicate_of(opts)) if opts else {}))
                    w.writerow(row)
                    f.flush()
                    continue
                timed = []
                for i, puzzle in enumerate(corpus[n]):
                    row = _row(solver, opts, puzzle, i, timeout, repeats, run_id)
                    w.writerow(row)
                    f.flush()
                    timed.append(row["timed_out"])
                if timed and all(timed):
                    skip_from[ck] = n
                if progress:
                    progress(n, solver, opts, timed)


def parse_sizes(text: str) -> list[int]:
    if "-" in text:
        lo, hi = text.split("-")
        return list(range(int(lo), int(hi) + 1))
    return [int(x) for x in text.split(",")]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sizes", default="4-12")
    ap.add_argument("--instances", type=int, default=15)
    ap.add_argument("--timeout", type=float, default=5)
    ap.add_argument("--configs", default="all", choices=["all", "default", "sat"])
    ap.add_argument("--repeats", type=int, default=1,
                    help="solve each instance this many times; report the "
                         "median-runtime run (its flags and counters too)")
    ap.add_argument("--out", default="results/raw.csv")
    a = ap.parse_args()
    t0 = time.perf_counter()

    def progress(n, solver, opts, timed):
        label = solver if not opts else "".join(_flag(opts[t]) for t in TOGGLES)
        print(f"n={n:<2} {solver:<12} {label:<5} timeouts {sum(timed)}/{len(timed)}",
              flush=True)

    run_bench(parse_sizes(a.sizes), a.instances, a.out, a.timeout, a.configs,
              a.repeats, progress)
    print(f"done in {time.perf_counter() - t0:.1f}s -> {a.out}")


if __name__ == "__main__":
    main()
