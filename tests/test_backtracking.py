from kakurasu.backtracking import Options, SolveResult, solve
from kakurasu.board import Board, compute_clues, validate
from kakurasu.trace import TraceRecorder

OFF = Options(forward_check=False, propagate=False, white_first=False, fewest_first=False)

METRIC_KEYS = {
    "nodes_explored", "backtracks", "cells_forced_by_propagation",
    "patterns_pruned", "patterns_remaining_after_presearch", "runtime_ms",
    "solved_by_propagation_alone", "percent_determined_presearch",
}


def test_baseline_solves_a_known_four_by_four():
    grid = [[1,0,0,1],[0,1,1,0],[1,1,0,0],[0,0,1,1]]
    b = compute_clues(grid)
    r = solve(b, OFF, TraceRecorder(enabled=False))
    assert validate(b, r.solution).solved


def test_unsatisfiable_clues_return_none_not_an_exception():
    # Review Focus 1
    b = Board(n=4, rows=(11, 0, 0, 0), cols=(0, 0, 0, 0))   # 11 > max_clue(4)=10
    r = solve(b, OFF, TraceRecorder(enabled=False))
    assert r.solution is None and not r.timed_out
    assert METRIC_KEYS <= set(r.metrics)


def test_metrics_are_populated_on_success():
    b = compute_clues([[1,0],[0,1]])
    r = solve(b, OFF, TraceRecorder(enabled=False))
    assert r.metrics["nodes_explored"] > 0 and r.metrics["runtime_ms"] >= 0
    assert set(r.metrics) == METRIC_KEYS
    assert r.metrics["solved_by_propagation_alone"] is False
    assert r.metrics["cells_forced_by_propagation"] == 0


def test_timeout_returns_partial_result_with_metrics_and_no_solution():
    # Review Focus 4: the baseline on 9x9 will not finish in 50 ms
    b = compute_clues([[(i * 7 + j) % 2 for j in range(9)] for i in range(9)])
    r = solve(b, OFF, TraceRecorder(enabled=False), timeout_s=0.05)
    assert r.timed_out and r.solution is None
    assert set(r.metrics) == METRIC_KEYS and r.metrics["runtime_ms"] > 0


def test_trace_records_assignments_backtracks_and_solution():
    b = compute_clues([[1,0],[0,1]])
    r = solve(b, OFF, TraceRecorder(enabled=True))
    kinds = {e.kind for e in r.trace.events}
    assert {"init", "assign", "solved"} <= kinds
    assert all(e.explain for e in r.trace.events)


def test_trace_records_conflict_and_backtrack_events():
    b = compute_clues([[1,0,0,1],[0,1,1,0],[1,1,0,0],[0,0,1,1]])
    r = solve(b, OFF, TraceRecorder(enabled=True))
    kinds = {e.kind for e in r.trace.events}
    assert {"select_cell", "conflict", "backtrack"} <= kinds


def test_exhausted_event_on_unsatisfiable_board():
    b = Board(n=4, rows=(11, 0, 0, 0), cols=(0, 0, 0, 0))
    r = solve(b, OFF, TraceRecorder(enabled=True))
    assert r.trace.events[-1].kind == "exhausted"


def test_baseline_does_not_prune_before_row_ends():
    # Row 1 clue 0 forces all-white, but the baseline only tests a row when
    # complete, so it must still try shading cell (1,1) first.
    b = compute_clues([[0,0],[1,1]])
    r = solve(b, OFF, TraceRecorder(enabled=True))
    first = [e for e in r.trace.events if e.kind == "assign"][0]
    assert first.payload["value"] == 1


def test_baseline_node_count_on_four_by_four_is_stable():
    b = compute_clues([[1,0,0,1],[0,1,1,0],[1,1,0,0],[0,0,1,1]])
    r1 = solve(b, OFF, TraceRecorder(enabled=False))
    r2 = solve(b, OFF, TraceRecorder(enabled=False))
    assert r1.metrics["nodes_explored"] == r2.metrics["nodes_explored"]
    print("NODES", r1.metrics["nodes_explored"], r1.metrics["backtracks"])


def test_baseline_solves_every_random_instance_up_to_five():
    import random
    rng = random.Random(7)
    for n in (2, 3, 4, 5):
        for _ in range(15):
            grid = [[rng.randint(0, 1) for _ in range(n)] for _ in range(n)]
            b = compute_clues(grid)
            r = solve(b, OFF, TraceRecorder(enabled=False))
            assert validate(b, r.solution).solved
