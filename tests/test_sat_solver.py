import itertools

from kakurasu import corpus
from kakurasu.board import Board, compute_clues, validate
from kakurasu.sat_solver import build_cnf, count_solutions, solve
from kakurasu.trace import TraceRecorder

G4 = [[1, 0, 0, 1], [0, 1, 1, 0], [1, 1, 0, 0], [0, 0, 1, 1]]


def _grids(n):
    for bits in itertools.product((0, 1), repeat=n * n):
        yield [list(bits[i * n:(i + 1) * n]) for i in range(n)]


def _find_ambiguous():
    """Brute-force the smallest size with a board having >= 2 solutions."""
    for n in range(2, 4):
        solutions = {}
        for g in _grids(n):
            b = compute_clues(g)
            solutions.setdefault((b.rows, b.cols), []).append(g)
        for (rows, cols), gs in sorted(solutions.items()):
            if len(gs) >= 2:
                return Board(n=n, rows=rows, cols=cols), gs
    raise AssertionError("no ambiguous board up to n=3")


def test_solves_a_known_instance():
    b = compute_clues(G4)
    r = solve(b, TraceRecorder(enabled=False))
    assert validate(b, r.solution).solved


def test_statistics_are_snapshotted_before_probing():
    b = compute_clues(G4)
    with_probe = solve(b, TraceRecorder(enabled=False), probe=True)
    without = solve(b, TraceRecorder(enabled=False), probe=False)
    assert with_probe.metrics["conflicts"] == without.metrics["conflicts"]
    assert with_probe.metrics["decisions"] == without.metrics["decisions"]


def test_probing_finds_every_cell_forced_on_a_unique_puzzle():
    b = compute_clues(G4)
    r = solve(b, TraceRecorder(enabled=False), probe=True)
    assert r.metrics["cells_forced_by_probing"] == b.n * b.n


def test_unsatisfiable_clues_return_none():
    b = Board(n=4, rows=(11, 0, 0, 0), cols=(0, 0, 0, 0))
    assert solve(b, TraceRecorder(enabled=False)).solution is None


def test_count_solutions_distinguishes_unique_from_ambiguous():
    unique = compute_clues(G4)
    assert count_solutions(unique, limit=2) == 1
    assert count_solutions(Board(n=4, rows=(0, 0, 0, 0), cols=(0, 0, 0, 0)), limit=2) == 1
    # Unsatisfiable: rows (1,1) force column 1 shaded in both rows, giving
    # column clues (3, 0), not (1, 1).
    assert count_solutions(Board(n=2, rows=(1, 1), cols=(1, 1)), limit=2) == 0
    ambiguous, gs = _find_ambiguous()
    assert count_solutions(ambiguous, limit=2) == 2
    assert count_solutions(ambiguous, limit=10) == len(gs)


def test_trace_has_one_encode_event_per_clue_plus_probes():
    b = compute_clues([[1, 0], [0, 1]])
    r = solve(b, TraceRecorder(enabled=True), probe=True)
    kinds = [e.kind for e in r.trace.events]
    assert kinds.count("encode_line") == 2 * b.n
    assert kinds.count("probe") == b.n * b.n
    assert "encode_done" in kinds and kinds[-1] == "done"


def test_metrics_keys_present_on_every_path():
    keys = {"encode_ms", "solve_ms", "probe_ms", "runtime_ms", "conflicts",
            "decisions", "propagations", "n_vars", "n_clauses",
            "cells_forced_by_probing", "backend", "probe_complete",
            "to_solution_ms"}
    unsat = solve(Board(n=4, rows=(11, 0, 0, 0), cols=(0, 0, 0, 0)),
                  TraceRecorder(enabled=False))
    b = compute_clues(G4)
    for r in (unsat, solve(b, TraceRecorder(enabled=False), probe=False),
              solve(b, TraceRecorder(enabled=True))):
        assert set(r.metrics) == keys
    assert unsat.metrics["backend"] in {"Cadical153", "Glucose42", "Minisat22"}


def test_unsat_trace_ends_with_done_and_has_no_probes():
    r = solve(Board(n=4, rows=(11, 0, 0, 0), cols=(0, 0, 0, 0)),
              TraceRecorder(enabled=True))
    kinds = [e.kind for e in r.trace.events]
    assert kinds[-1] == "done" and "probe" not in kinds
    assert r.trace.events[-1].payload["solved"] is False


def test_each_event_kind_has_one_payload_shape():
    shapes = {}
    boards = [compute_clues(G4), Board(n=4, rows=(11, 0, 0, 0), cols=(0, 0, 0, 0))]
    for b in boards:
        for e in solve(b, TraceRecorder(enabled=True)).trace.events:
            shapes.setdefault(e.kind, set()).add(tuple(sorted(e.payload)))
    assert all(len(s) == 1 for s in shapes.values())


def test_build_cnf_records_and_no_variable_collisions():
    b = compute_clues(G4)
    cnf, records = build_cnf(b, TraceRecorder(enabled=False))
    assert len(records) == 2 * b.n
    assert records[-1]["total_clauses"] == len(cnf.clauses)
    assert max(abs(l) for c in cnf.clauses for l in c) <= cnf.n_vars


def test_a_spent_budget_stops_before_the_uninterruptible_solve():
    """With no time left after encoding, the solver is never started.

    The solve cannot be interrupted (PySAT exposes interrupt() only on
    Glucose and MiniSat; CaDiCaL, the preferred backend, refuses limited
    solving), so the moment after encoding is the last one at which the
    deadline can still prevent an overshoot rather than just report it.
    """
    b = compute_clues(G4)
    r = solve(b, TraceRecorder(enabled=True), probe=True, timeout_s=0.0)
    assert r.timed_out
    assert r.solution is None
    assert r.metrics["probe_complete"] is False
    assert r.metrics["solve_ms"] == 0.0
    assert [e.kind for e in r.trace.events][-1] == "done"


def test_timeout_during_probing_keeps_the_solution():
    """A budget that expires mid-probe still yields the grid.

    Sized with wide margins rather than a fake clock: at 15x15 encoding plus
    the solve is ~210 ms and probing a further ~1960 ms, so a 1 s budget lands
    inside probing with roughly 5x headroom below and 2x above.
    """
    p = corpus.load_all()[15][0]
    b = Board(p.n, p.rows, p.cols)
    r = solve(b, TraceRecorder(enabled=False), probe=True, timeout_s=1.0)
    assert r.solution is not None, "the grid was found before the deadline"
    assert validate(b, r.solution).solved
    assert r.timed_out
    assert r.metrics["probe_complete"] is False
    assert r.metrics["cells_forced_by_probing"] < b.n * b.n


def test_probe_off_still_reports_a_blown_budget():
    """`probe=False` reads the clock too.

    The deadline used to be consulted only inside the probe loop, so a call
    with probing off could never report a timeout however long it ran.
    /api/puzzle/reveal is exactly such a call, which made its timeout_s a
    dead parameter.

    The budget is set to outlast encoding (~3 ms at 15x15) but not the solve
    (~205 ms), so the check being exercised is the one after the solve, not
    the bail-out before it.
    """
    p = corpus.load_all()[15][0]
    b = Board(p.n, p.rows, p.cols)
    r = solve(b, TraceRecorder(enabled=False), probe=False, timeout_s=0.05)
    assert r.solution is not None, "the solve runs to completion once started"
    assert r.timed_out
    assert r.metrics["probe_ms"] == 0.0
    assert r.metrics["probe_complete"] is True, "nothing was cut short"


def test_to_solution_ms_is_stamped_before_probing():
    """The only field that answers "did it answer inside its budget".

    `timed_out` is true for an overrun that still produced a grid, and
    `probe_complete` cannot tell a solve that overran from probing that was
    cut short: an overrun solve makes the very first probe abort, clearing
    the flag for a reason that has nothing to do with probing.
    """
    p = corpus.load_all()[12][0]
    b = Board(p.n, p.rows, p.cols)
    full = solve(b, TraceRecorder(enabled=False), probe=True, timeout_s=30)
    assert full.metrics["to_solution_ms"] < full.metrics["runtime_ms"], (
        "probing happens after the grid is in hand, so it must not be counted")

    # A budget too small for the uninterruptible solve: the grid arrives, but
    # late. Both flags report a timeout; only this field says it missed.
    tight = solve(b, TraceRecorder(enabled=False), probe=True, timeout_s=0.05)
    assert tight.solution is not None
    assert tight.timed_out
    assert tight.metrics["to_solution_ms"] > 50.0, "it overran and says so"


def test_no_grid_means_no_time_to_solution():
    b = compute_clues(G4)
    r = solve(b, TraceRecorder(enabled=False), probe=True, timeout_s=0.0)
    assert r.solution is None
    assert r.metrics["to_solution_ms"] is None


def test_an_expired_budget_is_always_reported_however_probing_ended():
    """The loop tests the deadline before each probe, so an overrun caused by
    the LAST probe had no next iteration to notice it, and the run reported a
    clean finish. One test on the way out closes that.

    Pinned as an invariant over a sweep rather than by hitting the final probe
    exactly: that window is a fraction of a millisecond wide and which probe
    the deadline lands on varies run to run. The invariant is the thing that
    must hold everywhere - if the work outlasted the budget, say so.
    """
    p = corpus.load_all()[12][0]
    b = Board(p.n, p.rows, p.cols)
    full = solve(b, TraceRecorder(enabled=False), probe=True, timeout_s=30).metrics
    span = full["to_solution_ms"] + full["probe_ms"]
    for frac in (0.5, 0.8, 0.9, 0.95, 0.99, 1.0, 1.02, 1.1):
        budget_ms = full["to_solution_ms"] + full["probe_ms"] * frac
        r = solve(b, TraceRecorder(enabled=False), probe=True,
                  timeout_s=budget_ms / 1000.0)
        elapsed = r.metrics["to_solution_ms"] + r.metrics["probe_ms"]
        # 0.5 ms of slack: the clock is read between probes, not continuously.
        if elapsed > budget_ms + 0.5:
            assert r.timed_out, (
                f"ran {elapsed:.1f} ms on a {budget_ms:.1f} ms budget "
                f"(probe_complete={r.metrics['probe_complete']}) "
                "but reported a clean finish")
    assert span > 0
