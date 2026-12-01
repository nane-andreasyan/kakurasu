import itertools

from kakurasu.backtracking import Options, SolveResult, solve
from kakurasu.board import Board, compute_clues, validate
from kakurasu.trace import TraceRecorder

OFF = Options(forward_check=False, propagate=False, white_first=False, fewest_first=False)
ALL_ON = Options()   # all four default True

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


def test_empty_domain_is_reported_unsatisfiable_without_searching():
    # Clue 79 > max_clue(12) = 78: no pattern exists, so no search should run
    # (and a large board must not fall into an unbounded search/timeout).
    b = Board(n=12, rows=(79,) + (0,) * 11, cols=(0,) * 12)  # max_clue(12)=78
    r = solve(b, OFF, TraceRecorder(enabled=True), timeout_s=5)
    assert r.solution is None and not r.timed_out
    assert r.metrics["nodes_explored"] == 0 and set(r.metrics) == METRIC_KEYS
    last = r.trace.events[-1]
    assert last.kind == "exhausted"
    assert "Row 1" in last.explain and "79" in last.explain and "78" in last.explain


def test_zero_clues_solve_to_an_all_white_line():
    grid = [[0, 0, 0, 0], [0, 1, 0, 1], [0, 0, 0, 0], [0, 1, 1, 0]]
    b = compute_clues(grid)
    assert b.rows[0] == 0 and b.rows[2] == 0 and b.cols[0] == 0
    r = solve(b, OFF, TraceRecorder(enabled=False))
    assert validate(b, r.solution).solved
    assert r.solution[0] == [0, 0, 0, 0] and r.solution[2] == [0, 0, 0, 0]
    assert all(row[0] == 0 for row in r.solution)


def test_all_zero_board_has_only_the_empty_solution():
    b = Board(n=4, rows=(0,) * 4, cols=(0,) * 4)
    r = solve(b, OFF, TraceRecorder(enabled=False))
    assert r.solution == [[0] * 4 for _ in range(4)]


def test_disabled_recorder_builds_no_trace_events():
    b = compute_clues([[1,0,0,1],[0,1,1,0],[1,1,0,0],[0,0,1,1]])
    rec = TraceRecorder(enabled=False)
    r = solve(b, OFF, rec)
    # Guarded emit sites: nothing is emitted at all when tracing is off.
    assert rec._total == 0 and r.trace.events == []


def test_node_counts_unchanged_by_trace_setting():
    b = compute_clues([[1,0,0,1],[0,1,1,0],[1,1,0,0],[0,0,1,1]])
    on = solve(b, OFF, TraceRecorder(enabled=True)).metrics
    off = solve(b, OFF, TraceRecorder(enabled=False)).metrics
    assert (on["nodes_explored"], on["backtracks"]) == (off["nodes_explored"], off["backtracks"]) == (82, 66)


# --- Task 5: the four heuristics -------------------------------------------


def test_every_configuration_finds_a_valid_solution():
    # The most dangerous bug in this codebase is a heuristic that prunes the answer.
    grid = [[1,0,0,1,0],[0,1,1,0,1],[1,1,0,0,0],[0,0,1,1,1],[1,0,1,0,0]]
    b = compute_clues(grid)
    for fc, pr, wf, ff in itertools.product([False, True], repeat=4):
        r = solve(b, Options(fc, pr, wf, ff), TraceRecorder(enabled=False))
        assert r.solution is not None, (fc, pr, wf, ff)
        assert validate(b, r.solution).solved, (fc, pr, wf, ff)


def test_propagate_implies_filtering_so_forward_check_is_a_noop():
    b = compute_clues([[1,0,0,1],[0,1,1,0],[1,1,0,0],[0,0,1,1]])
    a = solve(b, Options(forward_check=False, propagate=True), TraceRecorder(enabled=False))
    c = solve(b, Options(forward_check=True,  propagate=True), TraceRecorder(enabled=False))
    assert a.metrics["nodes_explored"] == c.metrics["nodes_explored"]


def test_optimizations_explore_far_fewer_nodes_than_baseline():
    grid = [[1,0,0,1,0,1],[0,1,1,0,1,0],[1,1,0,0,0,1],
            [0,0,1,1,1,0],[1,0,1,0,0,1],[0,1,0,1,1,0]]
    b = compute_clues(grid)
    base = solve(b, OFF, TraceRecorder(enabled=False), timeout_s=10)
    opt = solve(b, ALL_ON, TraceRecorder(enabled=False))
    assert opt.metrics["nodes_explored"] < base.metrics["nodes_explored"]


def test_presearch_propagation_metrics_are_recorded():
    b = compute_clues([[1,0,0,1],[0,1,1,0],[1,1,0,0],[0,0,1,1]])
    r = solve(b, ALL_ON, TraceRecorder(enabled=False))
    m = r.metrics
    assert 0 <= m["percent_determined_presearch"] <= 100
    assert isinstance(m["solved_by_propagation_alone"], bool)
    assert m["patterns_remaining_after_presearch"] > 0


def test_white_first_controls_the_value_order():
    b = compute_clues([[1,0,0,1],[0,1,1,0],[1,1,0,0],[0,0,1,1]])
    white = Options(forward_check=False, propagate=False, white_first=True, fewest_first=False)
    shaded = Options(forward_check=False, propagate=False, white_first=False, fewest_first=False)
    first_white = solve(b, white, TraceRecorder(enabled=True)).trace.events
    first_shaded = solve(b, shaded, TraceRecorder(enabled=True)).trace.events
    assert [e for e in first_white if e.kind == "assign"][0].payload["value"] == 0
    assert [e for e in first_shaded if e.kind == "assign"][0].payload["value"] == 1


def test_fewest_first_branches_on_the_most_constrained_line():
    # Row 4's clue 2 and column 1's clue 0 each admit exactly one pattern;
    # every other line admits two. Row-major order would start at (1,1).
    b = compute_clues([[0,1,0,1],[0,0,1,1],[0,1,1,0],[0,1,0,0]])
    on = Options(forward_check=False, propagate=False, white_first=False, fewest_first=True)
    off = Options(forward_check=False, propagate=False, white_first=False, fewest_first=False)
    pick_on = [e for e in solve(b, on, TraceRecorder(enabled=True)).trace.events
               if e.kind == "select_cell"][0]
    pick_off = [e for e in solve(b, off, TraceRecorder(enabled=True)).trace.events
                if e.kind == "select_cell"][0]
    assert (pick_off.payload["row"], pick_off.payload["col"]) == (1, 1)
    assert (pick_on.payload["row"], pick_on.payload["col"]) != (1, 1)


def test_forward_check_prunes_patterns_and_traces_the_pruning():
    b = compute_clues([[1,0,0,1],[0,1,1,0],[1,1,0,0],[0,0,1,1]])
    fc = Options(forward_check=True, propagate=False, white_first=False, fewest_first=False)
    r = solve(b, fc, TraceRecorder(enabled=True))
    assert validate(b, r.solution).solved
    assert r.metrics["patterns_pruned"] > 0
    prunes = [e for e in r.trace.events if e.kind == "prune"]
    assert prunes and all("removed" in e.payload for e in prunes)
    assert all(e.explain for e in prunes)
    base = solve(b, OFF, TraceRecorder(enabled=False))
    assert r.metrics["nodes_explored"] < base.metrics["nodes_explored"]


def test_propagation_forces_cells_and_traces_them():
    b = compute_clues([[1,0,0,1],[0,1,1,0],[1,1,0,0],[0,0,1,1]])
    r = solve(b, ALL_ON, TraceRecorder(enabled=True))
    assert validate(b, r.solution).solved
    assert r.metrics["cells_forced_by_propagation"] > 0
    assert r.metrics["percent_determined_presearch"] > 0
    forced = [e for e in r.trace.events if e.kind == "forced"]
    assert forced and all("count" in e.payload and e.explain for e in forced)


def test_propagation_alone_solves_an_all_white_board():
    b = Board(n=4, rows=(0,) * 4, cols=(0,) * 4)
    r = solve(b, ALL_ON, TraceRecorder(enabled=False))
    assert r.solution == [[0] * 4 for _ in range(4)]
    assert r.metrics["solved_by_propagation_alone"] is True
    assert r.metrics["percent_determined_presearch"] == 100.0
    assert r.metrics["nodes_explored"] == 0


def test_every_configuration_solves_every_random_instance():
    # Undo must restore filtered domains exactly; a trail bug shows up here as
    # a lost solution on some instance under some configuration.
    import random
    rng = random.Random(11)
    configs = [Options(*flags) for flags in itertools.product([False, True], repeat=4)]
    for n in (2, 3, 4, 5):
        for _ in range(6):
            grid = [[rng.randint(0, 1) for _ in range(n)] for _ in range(n)]
            b = compute_clues(grid)
            for opts in configs:
                r = solve(b, opts, TraceRecorder(enabled=False))
                assert r.solution is not None, (n, grid, opts)
                assert validate(b, r.solution).solved, (n, grid, opts)


def test_every_configuration_agrees_an_unsatisfiable_board_has_no_solution():
    # Rows (1, 1) force [[1,0],[1,0]], whose column sums are (3, 0), not (1, 0).
    # Every line's pattern domain is non-empty, so this cannot short-circuit.
    b = Board(n=2, rows=(1, 1), cols=(1, 0))
    for flags in itertools.product([False, True], repeat=4):
        r = solve(b, Options(*flags), TraceRecorder(enabled=False))
        assert r.solution is None and not r.timed_out, flags
        assert set(r.metrics) == METRIC_KEYS, flags


def test_metrics_keys_are_complete_under_every_configuration():
    b = compute_clues([[1,0,0,1],[0,1,1,0],[1,1,0,0],[0,0,1,1]])
    for flags in itertools.product([False, True], repeat=4):
        r = solve(b, Options(*flags), TraceRecorder(enabled=False))
        assert set(r.metrics) == METRIC_KEYS, flags


def test_disabled_recorder_builds_no_trace_events_under_every_configuration():
    b = compute_clues([[1,0,0,1],[0,1,1,0],[1,1,0,0],[0,0,1,1]])
    for flags in itertools.product([False, True], repeat=4):
        rec = TraceRecorder(enabled=False)
        r = solve(b, Options(*flags), rec)
        assert rec._total == 0 and r.trace.events == [], flags
