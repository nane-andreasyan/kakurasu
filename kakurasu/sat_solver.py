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
no ``probe`` event.

How ``timeout_s`` behaves, exactly, because it is not a hard limit:

* The deadline is **tested** after encoding, after the initial solve, and
  before each probe. It is never tested *during* any of those three, so a run
  overshoots by at most one of them.
* The initial ``solver.solve()`` is uninterruptible. PySAT exposes
  ``interrupt()`` only on Glucose and MiniSat; CaDiCaL, the preferred
  backend, raises NotImplementedError for limited solving. So a single solve
  that outruns the budget runs to completion, and the overshoot is reported
  rather than prevented.
* ``timed_out`` means "the budget expired at some point during this run". It
  is set even when probing is off, and even when the solution was found
  before the deadline. ``metrics["probe_complete"]`` is the separate
  question of whether all n*n cells were probed, so a caller can tell a run
  that never got its grid from one that got the grid and ran out of time
  proving it unique.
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
             backend="", probe_complete=True, to_solution_ms=None):
    """``probe_complete`` is False only when probing was cut short by the
    deadline. Probing is the dominant cost at the top of the range (90% of
    runtime at 15x15), so "found a grid" and "finished proving it unique"
    are different outcomes and must not collapse into one timed-out flag.

    ``to_solution_ms`` is the elapsed time at the moment the grid was in
    hand, or None if no grid was produced. It is the only field that answers
    "did this run get an answer inside its budget": ``timed_out`` says the
    budget expired somewhere, and ``probe_complete`` cannot tell a solve that
    overran from probing that was cut short, because an overrun solve makes
    the first probe abort immediately and so clears the flag too.
    """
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
        "probe_complete": probe_complete,
        "to_solution_ms": to_solution_ms,
    }


def solve(board: Board, recorder: TraceRecorder, probe: bool = True,
          timeout_s: float | None = None) -> SatResult:
    start = time.perf_counter()
    n = board.n
    emit = recorder.emit
    tracing = recorder.enabled
    deadline = None if timeout_s is None else start + timeout_s

    def expired() -> bool:
        return deadline is not None and time.perf_counter() >= deadline

    cnf, _ = build_cnf(board, recorder)
    encode_ms = (time.perf_counter() - start) * 1000.0
    n_clauses = len(cnf.clauses)
    if tracing:
        emit("encode_done", {"n_vars": cnf.n_vars, "n_clauses": n_clauses},
             f"All {2 * n} clues are encoded: {cnf.n_vars} variables and "
             f"{n_clauses} clauses. Any assignment satisfying every clause is a "
             f"valid solution.")

    # Encoding alone can outlast a short budget, and the solve that follows is
    # uninterruptible (see the module docstring), so this is the last moment
    # the deadline can still mean anything. Starting a solve we already know
    # we have no time for would guarantee the overshoot we are trying to bound.
    if expired():
        if tracing:
            emit("done", {"solved": False, "timed_out": True, "cells_forced": 0},
                 "The time limit ran out while the clues were still being "
                 "encoded, so the solver was never run.")
        return SatResult(None,
                         _metrics(start=start, encode_ms=encode_ms,
                                  n_vars=cnf.n_vars, n_clauses=n_clauses,
                                  probe_complete=False),
                         recorder.finish(), True)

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

        # The solve itself cannot be interrupted, so the budget is checked on
        # the way out instead. This runs whether or not probing is on: with
        # `probe=False` the loop below never executes, and reading the clock
        # only inside it meant a `probe=False` call could never report a
        # timeout at all. /api/puzzle/reveal is exactly such a call, so its
        # timeout_s was a dead parameter.
        timed_out = expired()

        common = dict(start=start, encode_ms=encode_ms, solve_ms=solve_ms,
                      conflicts=conflicts, decisions=decisions,
                      propagations=propagations, n_vars=cnf.n_vars,
                      n_clauses=n_clauses, backend=backend)
        if not sat:
            if tracing:
                emit("done", {"solved": False, "timed_out": timed_out,
                              "cells_forced": 0},
                     "No arrangement of shaded cells satisfies every clue, so "
                     "the puzzle has no solution."
                     + (" The time limit had already passed, but the answer is "
                        "complete and does not depend on it." if timed_out else ""))
            # An UNSAT answer is a proof, not a partial result: nothing was
            # left unprobed, so probing is vacuously complete.
            return SatResult(None, _metrics(**common), recorder.finish(),
                             timed_out)

        model = solver.get_model()
        value = {abs(l): l > 0 for l in model}
        solution = [[1 if value.get(_var(n, r, c), False) else 0
                     for c in range(1, n + 1)] for r in range(1, n + 1)]
        # Stamped here, with the grid in hand and before any probing. This is
        # what a caller must compare against its budget to ask "did it answer
        # in time"; runtime_ms includes probing, which backtracking has no
        # counterpart for.
        to_solution_ms = (time.perf_counter() - start) * 1000.0

        forced = 0
        probe_ms = 0.0
        probe_complete = True
        if probe:
            t1 = time.perf_counter()
            for r in range(1, n + 1):
                if not probe_complete:
                    break
                for c in range(1, n + 1):
                    if expired():
                        timed_out = True
                        probe_complete = False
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
            # The loop tests the deadline BEFORE each probe, so an overrun
            # caused by the last one has no next iteration to notice it. One
            # test on the way out closes that: probing finished, so
            # probe_complete stays True, but the budget is still blown and
            # saying otherwise would be a false clean bill of health.
            if expired():
                timed_out = True
        if tracing:
            emit("done", {"solved": True, "timed_out": timed_out,
                          "cells_forced": forced},
                 f"{forced} of {n * n} cells were proven forced by probing"
                 + (" before the time limit." if not probe_complete else "."))
        return SatResult(solution,
                         _metrics(**common, probe_ms=probe_ms, forced=forced,
                                  probe_complete=probe_complete,
                                  to_solution_ms=to_solution_ms),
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
