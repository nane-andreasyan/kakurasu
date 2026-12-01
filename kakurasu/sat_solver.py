"""SAT solver for Kakurasu: CNF construction, a CDCL solve, forced-cell probing.

The solver is a black box: PySAT's CDCL decisions and backjumps are not
observable. The trace therefore supports exactly two honest phases and claims
nothing about the solver's internal search path:

1. the CNF being built, one clue at a time (``encode_line``);
2. forced-cell probing: after a model is found, each cell is re-solved on one
   persistent solver under the assumption of the opposite value; UNSAT means
   the cell is forced (``probe``).

Variables: cell (r, c), 1-indexed, is variable ``(r-1)*n + c``. Auxiliary BDD
variables come after n*n and are threaded through ``encode_equality``.

Trace event kinds and their payload keys (one kind, one shape):

======================  ====================================================
``encode_line``         line, index, clue, nodes, clauses_added,
                        total_clauses          (line is "row" or "col")
``encode_done``         n_vars, n_clauses
``solve_result``        satisfiable, backend, conflicts, decisions,
                        propagations
``probe``               row, col, value, forced
                        (value is the model's value; the assumption tested
                        was its opposite)
``done``                solved, timed_out, cells_forced
======================  ====================================================

Every run ends with exactly one ``done``. On an unsatisfiable board there is
no ``probe`` event. If ``timeout_s`` expires, the deadline is checked between
probes only (the initial solve is not interruptible on every backend), so a
timed-out run has fewer than n*n ``probe`` events and ``timed_out`` is True;
the solution is still returned.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from pysat.solvers import Cadical153, Glucose42, Minisat22

from kakurasu.bdd import CNF, encode_equality
from kakurasu.board import Board
from kakurasu.trace import Trace, TraceRecorder

_BACKENDS = (("Cadical153", Cadical153), ("Glucose42", Glucose42),
             ("Minisat22", Minisat22))


@dataclass
class SatResult:
    solution: list[list[int]] | None
    metrics: dict
    trace: Trace
    timed_out: bool


def _var(n: int, r: int, c: int) -> int:
    return (r - 1) * n + c


def build_cnf(board: Board, recorder: TraceRecorder) -> tuple[CNF, list[dict]]:
    """One ``encode_equality`` per row and per column; returns the CNF and a
    per-clue record list ``{line, clue, nodes, clauses_added, total_clauses}``."""
    n = board.n
    weights = list(range(1, n + 1))
    cnf = CNF(clauses=[], n_vars=n * n)
    next_var = n * n + 1
    records: list[dict] = []
    emit = recorder.emit
    tracing = recorder.enabled

    lines = [("row", i, [_var(n, i, c) for c in range(1, n + 1)], board.rows[i - 1])
             for i in range(1, n + 1)]
    lines += [("col", j, [_var(n, r, j) for r in range(1, n + 1)], board.cols[j - 1])
              for j in range(1, n + 1)]

    for kind, idx, lits, clue in lines:
        clauses, next_var, nodes = encode_equality(lits, weights, clue, next_var)
        cnf.clauses.extend(clauses)
        records.append({"line": kind, "clue": clue, "nodes": nodes,
                        "clauses_added": len(clauses),
                        "total_clauses": len(cnf.clauses)})
        if tracing:
            emit("encode_line",
                 {"line": kind, "index": idx, "clue": clue, "nodes": nodes,
                  "clauses_added": len(clauses),
                  "total_clauses": len(cnf.clauses)},
                 f"The {kind} {idx} clue {clue} says the shaded cells' positions "
                 f"must add up to exactly {clue}. Encoding that sum as a decision "
                 f"diagram of {nodes} nodes adds {len(clauses)} clauses "
                 f"({len(cnf.clauses)} so far).")
    cnf.n_vars = next_var - 1
    return cnf, records


def _make_solver(clauses):
    last = None
    for name, cls in _BACKENDS:
        try:
            return name, cls(bootstrap_with=clauses)
        except Exception as exc:  # backend missing or failed to load
            last = exc
    raise RuntimeError(f"no SAT backend available: {last}")


def _metrics(*, encode_ms=0.0, solve_ms=0.0, probe_ms=0.0, start, conflicts=0,
             decisions=0, propagations=0, n_vars=0, n_clauses=0, forced=0,
             backend=""):
    return {
        "encode_ms": encode_ms,
        "solve_ms": solve_ms,
        "probe_ms": probe_ms,
        "runtime_ms": (time.perf_counter() - start) * 1000.0,
        "conflicts": conflicts,
        "decisions": decisions,
        "propagations": propagations,
        "n_vars": n_vars,
        "n_clauses": n_clauses,
        "cells_forced_by_probing": forced,
        "backend": backend,
    }


def solve(board: Board, recorder: TraceRecorder, probe: bool = True,
          timeout_s: float | None = None) -> SatResult:
    start = time.perf_counter()
    n = board.n
    emit = recorder.emit
    tracing = recorder.enabled
    deadline = None if timeout_s is None else start + timeout_s

    cnf, _ = build_cnf(board, recorder)
    encode_ms = (time.perf_counter() - start) * 1000.0
    n_clauses = len(cnf.clauses)
    if tracing:
        emit("encode_done", {"n_vars": cnf.n_vars, "n_clauses": n_clauses},
             f"All {2 * n} clues are encoded: {cnf.n_vars} variables and "
             f"{n_clauses} clauses. Any assignment satisfying every clause is a "
             f"valid solution.")

    backend, solver = _make_solver(cnf.clauses)
    try:
        t0 = time.perf_counter()
        sat = solver.solve()
        solve_ms = (time.perf_counter() - t0) * 1000.0
        # Snapshot NOW: stats accumulate on this persistent solver, so reading
        # them after probing would fold the n*n probe calls into the numbers.
        stats = solver.accum_stats()
        conflicts = stats.get("conflicts", 0)
        decisions = stats.get("decisions", 0)
        propagations = stats.get("propagations", 0)
        if tracing:
            emit("solve_result",
                 {"satisfiable": bool(sat), "backend": backend,
                  "conflicts": conflicts, "decisions": decisions,
                  "propagations": propagations},
                 (f"The {backend} solver found a satisfying assignment" if sat
                  else f"The {backend} solver proved the clauses contradictory")
                 + f" after {conflicts} conflicts and {decisions} decisions; "
                 "its internal search path is not observable.")

        common = dict(start=start, encode_ms=encode_ms, solve_ms=solve_ms,
                      conflicts=conflicts, decisions=decisions,
                      propagations=propagations, n_vars=cnf.n_vars,
                      n_clauses=n_clauses, backend=backend)
        if not sat:
            if tracing:
                emit("done", {"solved": False, "timed_out": False,
                              "cells_forced": 0},
                     "No arrangement of shaded cells satisfies every clue, so "
                     "the puzzle has no solution.")
            return SatResult(None, _metrics(**common), recorder.finish(), False)

        model = solver.get_model()
        value = {abs(l): l > 0 for l in model}
        solution = [[1 if value.get(_var(n, r, c), False) else 0
                     for c in range(1, n + 1)] for r in range(1, n + 1)]

        forced = 0
        probe_ms = 0.0
        timed_out = False
        if probe:
            t1 = time.perf_counter()
            for r in range(1, n + 1):
                if timed_out:
                    break
                for c in range(1, n + 1):
                    if deadline is not None and time.perf_counter() >= deadline:
                        timed_out = True
                        break
                    v = _var(n, r, c)
                    shaded = solution[r - 1][c - 1] == 1
                    assumption = -v if shaded else v
                    is_forced = not solver.solve(assumptions=[assumption])
                    if is_forced:
                        forced += 1
                    if tracing:
                        emit("probe",
                             {"row": r, "col": c, "value": int(shaded),
                              "forced": is_forced},
                             f"Cell ({r},{c}) is "
                             f"{'shaded' if shaded else 'blank'} in the model. "
                             f"Assuming it {'blank' if shaded else 'shaded'} "
                             + ("leaves no solution, so this cell is forced."
                                if is_forced else
                                "still has a solution, so this cell is free "
                                "and the puzzle is not unique."))
            probe_ms = (time.perf_counter() - t1) * 1000.0
        if tracing:
            emit("done", {"solved": True, "timed_out": timed_out,
                          "cells_forced": forced},
                 f"{forced} of {n * n} cells were proven forced by probing"
                 + (" before the time limit." if timed_out else "."))
        return SatResult(solution,
                         _metrics(**common, probe_ms=probe_ms, forced=forced),
                         recorder.finish(), timed_out)
    finally:
        solver.delete()


def count_solutions(board: Board, limit: int = 2) -> int:
    """Number of solutions, capped at ``limit``: after each model a clause
    negating its cell assignment blocks it, then the solver is re-run."""
    n = board.n
    cnf, _ = build_cnf(board, TraceRecorder(enabled=False))
    _, solver = _make_solver(cnf.clauses)
    count = 0
    try:
        while count < limit and solver.solve():
            count += 1
            model = solver.get_model()
            block = [-l for l in model if abs(l) <= n * n]
            solver.add_clause(block)
    finally:
        solver.delete()
    return count
