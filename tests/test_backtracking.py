import itertools

from kakurasu.backtracking import Options, SolveResult, solve
from kakurasu.board import Board, compute_clues, validate
from kakurasu.trace import TraceRecorder

OFF = Options(forward_check=False, propagate=False, white_first=False, fewest_first=False)
ALL_ON = Options()   # all four default True


def _only(events, kind):
    """The single event of this kind, asserting there is exactly one."""
    matches = [e for e in events if e.kind == kind]
    assert len(matches) == 1, f"expected one {kind} event, got {len(matches)}"
    return matches[0]

METRIC_KEYS = {
    "nodes_explored", "backtracks", "cells_forced_by_propagation",
    "patterns_pruned", "patterns_remaining_after_presearch", "runtime_ms",
    "solved_by_propagation_alone", "percent_determined_presearch",
    "conflicts", "presearch_ms", "setup_ms",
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
    # On the 4x4 both configurations explore 0 nodes (pre-search propagation
    # settles every cell), so 0 == 0 would pass however far apart they drifted.
    # The 6x6 branches under every one of these four pairs, so the comparison
    # has something to compare.
    grid = [[1,0,0,1,0,1],[0,1,1,0,1,0],[1,1,0,0,0,1],
            [0,0,1,1,1,0],[1,0,1,0,0,1],[0,1,0,1,1,0]]
    b = compute_clues(grid)
    for wf, ff in itertools.product([False, True], repeat=2):
        a = solve(b, Options(False, True, wf, ff), TraceRecorder(enabled=False)).metrics
        c = solve(b, Options(True,  True, wf, ff), TraceRecorder(enabled=False)).metrics
        assert a["nodes_explored"] > 0, (wf, ff)   # the comparison is not vacuous
        assert a["nodes_explored"] == c["nodes_explored"], (wf, ff)
        assert a["backtracks"] == c["backtracks"], (wf, ff)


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


def test_presearch_summary_explain_matches_what_propagation_actually_did():
    # These strings render verbatim in the app's explanation panel, so each of
    # the three outcomes has to be stated truthfully — in particular neither of
    # the two no-search outcomes may promise a search that never runs.
    settled = Board(n=4, rows=(0,) * 4, cols=(0,) * 4)
    partial = compute_clues([[0,0,1,0],[0,0,1,1],[1,1,0,0],[1,1,1,1]])
    clash = Board(n=2, rows=(1, 1), cols=(1, 0))  # rows force column sums (3, 0)

    r = solve(settled, ALL_ON, TraceRecorder(enabled=True))
    e = _only(r.trace.events, "presearch_summary")
    assert e.payload["count"] == 16 and r.metrics["nodes_explored"] == 0
    assert "settled all 16 cells" in e.explain
    assert "no search runs at all" in e.explain
    assert "need a search" not in e.explain

    r = solve(partial, ALL_ON, TraceRecorder(enabled=True))
    e = _only(r.trace.events, "presearch_summary")
    k = e.payload["count"]
    assert 0 < k < 16 and r.metrics["nodes_explored"] > 0
    assert f"settled {k} of the 16 cells" in e.explain
    assert f"the remaining {16 - k} need a search" in e.explain

    r = solve(clash, ALL_ON, TraceRecorder(enabled=True))
    e = _only(r.trace.events, "presearch_summary")
    assert r.solution is None and e.payload["contradiction"] is True
    assert "ran into a contradiction" in e.explain
    assert "no search is needed" in e.explain
    assert "need a search" not in e.explain
    assert _only(r.trace.events, "presearch_conflict").explain


def test_each_trace_event_kind_has_exactly_one_payload_shape():
    # Task 12 dispatches on `kind` and indexes the payload directly, so one
    # kind arriving with two different key sets is a runtime error there.
    boards = [
        compute_clues([[1,0,0,1],[0,1,1,0],[1,1,0,0],[0,0,1,1]]),
        compute_clues([[0,0,1,0],[0,0,1,1],[1,1,0,0],[1,1,1,1]]),
        Board(n=4, rows=(0,) * 4, cols=(0,) * 4),            # solved pre-search
        Board(n=2, rows=(1, 1), cols=(1, 0)),                # pre-search clash
        Board(n=4, rows=(11, 0, 0, 0), cols=(0, 0, 0, 0)),   # no pattern at all
    ]
    shapes = {}
    for b in boards:
        for flags in itertools.product([False, True], repeat=4):
            for e in solve(b, Options(*flags), TraceRecorder(enabled=True)).trace.events:
                keys = frozenset(e.payload)
                first = shapes.setdefault(e.kind, keys)
                assert first == keys, (e.kind, sorted(first), sorted(keys))
    assert {"init", "exhausted", "solved", "assign", "backtrack", "conflict",
            "prune", "forced", "select_cell",
            "presearch_summary", "presearch_conflict"} <= set(shapes)


def test_propagating_solver_honours_its_deadline():
    # A propagating node drags a whole fixpoint sweep behind it, and the
    # pre-search pass is one sweep before any node exists. Both must be inside
    # the deadline's reach, or a benchmark harness cannot honour its own
    # timeout. The bound is deliberately 12x the deadline: before the fix this
    # board overshot by ~19x (935 ms against 50 ms), so the gap is not subtle.
    import time
    n = 20
    b = compute_clues([[int((i * 5 + j) % 3 == 0) for j in range(n)] for i in range(n)])
    t0 = time.perf_counter()
    r = solve(b, ALL_ON, TraceRecorder(enabled=False), timeout_s=0.05)
    elapsed = time.perf_counter() - t0
    assert r.timed_out and r.solution is None
    assert set(r.metrics) == METRIC_KEYS
    assert elapsed < 0.6, f"overshot a 50 ms deadline by {elapsed * 1000:.0f} ms"


def test_disabled_recorder_builds_no_trace_events_under_every_configuration():
    b = compute_clues([[1,0,0,1],[0,1,1,0],[1,1,0,0],[0,0,1,1]])
    for flags in itertools.product([False, True], repeat=4):
        rec = TraceRecorder(enabled=False)
        r = solve(b, Options(*flags), rec)
        assert rec._total == 0 and r.trace.events == [], flags


def test_domains_ready_explains_the_opening_position_in_every_configuration():
    """The counts in later explains are line domain sizes, and with propagate
    off nothing else described where they came from: the trace went straight
    from `init` to "row 2 has 1 patterns left" with nothing removed. This
    event is the only thing that states the starting position, so it has to
    fire for all sixteen configurations, not just the propagating ones."""
    grid = [[1,0,0,1],[0,1,1,0],[1,1,0,0],[0,0,1,1]]
    b = compute_clues(grid)
    for combo in itertools.product([False, True], repeat=4):
        opts = Options(*combo)
        events = solve(b, opts, TraceRecorder(enabled=True)).trace.events
        e = _only(events, "domains_ready")
        assert events.index(e) == 1, f"{combo}: must come straight after init"
        # The tightest line cannot be looser than the loosest one, and a
        # non-empty board always has at least one shading per line.
        assert 1 <= e.payload["tightest_count"] <= e.payload["loosest_count"]
        assert e.payload["lines"] == 2 * b.n
        assert e.payload["total"] >= e.payload["lines"]
        assert "nothing has been ruled out yet" in e.explain


def test_domains_ready_reports_sizes_taken_from_the_clues_alone():
    """Not post-filtering sizes: the whole point is that nothing has happened
    yet, so `total` must equal the sum of the untouched pattern sets."""
    from kakurasu.patterns import patterns_for
    grid = [[1,0,0,1],[0,1,1,0],[1,1,0,0],[0,0,1,1]]
    b = compute_clues(grid)
    expected = sum(len(patterns_for(b.n, c)) for c in list(b.rows) + list(b.cols))
    e = _only(solve(b, ALL_ON, TraceRecorder(enabled=True)).trace.events, "domains_ready")
    assert e.payload["total"] == expected


def test_conflicts_counts_broken_clues_not_every_undo():
    """`backtracks` increments after every value tried, so it sits within the
    solution depth of `nodes_explored` and its share of nodes pins to ~100% on
    hard boards -- useless as the percentage the metrics table shows against
    SAT's conflicts-per-decision. `conflicts` counts only branches that broke
    a clue, so it must be strictly smaller on a board that actually searches.
    """
    b = compute_clues([[(i * 7 + j) % 2 for j in range(9)] for i in range(9)])
    m = solve(b, Options(forward_check=True, propagate=False,
                         white_first=True, fewest_first=True),
              TraceRecorder(enabled=False), timeout_s=10).metrics
    assert m["nodes_explored"] > 0, "need a board that branches"
    assert 0 < m["conflicts"] < m["backtracks"] <= m["nodes_explored"]


def test_conflicts_are_counted_with_tracing_off_and_survive_the_trace_cap():
    """Counting `conflict` events after the fact silently plateaus once the
    20,000-event cap evicts the middle of the trace, which is exactly the run
    worth measuring. The metric must come from the counter, not the trace, so
    it has to agree whether or not tracing is on."""
    b = compute_clues([[(i * 7 + j) % 2 for j in range(9)] for i in range(9)])
    o = Options(forward_check=True, propagate=False, white_first=True, fewest_first=True)
    on = solve(b, o, TraceRecorder(enabled=True), timeout_s=10).metrics
    off = solve(b, o, TraceRecorder(enabled=False), timeout_s=10).metrics
    assert on["conflicts"] == off["conflicts"] > 0


def test_presearch_ms_is_part_of_runtime_and_zero_without_propagation():
    """The metrics table shows it as a share of this solver's own runtime, so
    it can never exceed it, and a configuration with no pre-search pass has to
    report 0 rather than an unset key."""
    b = compute_clues([[1,0,0,1],[0,1,1,0],[1,1,0,0],[0,0,1,1]])
    with_prop = solve(b, Options(propagate=True), TraceRecorder(enabled=False)).metrics
    assert with_prop["presearch_ms"] > 0
    assert with_prop["presearch_ms"] <= with_prop["runtime_ms"]
    no_prop = solve(b, OFF, TraceRecorder(enabled=False)).metrics
    assert no_prop["presearch_ms"] == 0.0


def _corpus_board(n):
    from kakurasu import corpus
    p = corpus.load_all()[n][0]
    return Board(p.n, p.rows, p.cols)


def test_presearch_count_survives_a_timeout_in_propagation():
    """A timed-out pre-search pass reports the cells it did force.

    The fixpoint raises out of `presearch_forced, presearch_bad =
    _propagate()`, so the assignment never happened and the count stayed 0
    while `forced_total` — incremented per cell inside — kept the real
    figure. The result claimed "91 cells settled by narrowing" and "0.0%
    determined before search" from the same pass.

    The budget is swept rather than fixed: the window is one fixpoint sweep
    wide and its position depends on machine speed.
    """
    b = _corpus_board(15)
    opts = Options(True, True, False, True)
    for i in range(1, 80):
        r = solve(b, opts, TraceRecorder(enabled=False), timeout_s=i * 0.0005)
        m = r.metrics
        if r.timed_out and m["cells_forced_by_propagation"] > 0:
            assert m["percent_determined_presearch"] > 0, (
                f"{m['cells_forced_by_propagation']} cells forced but "
                f"{m['percent_determined_presearch']}% determined")
            return
    raise AssertionError("no budget landed inside the pre-search pass")


def test_timeout_does_not_count_a_node_it_never_tried():
    """Every counted node was actually tried.

    The raise used to happen between `nodes += 1` and the assignment, so a
    timed-out run reported one node more than it explored. Counting `assign`
    events is the only way to see it: the count lands on a multiple of the
    check interval either way, so the reported number alone cannot tell the
    two apart — 1,000 nodes against 999 assignments is the signature.

    Needs a traced run that times out before the 20,000-event cap truncates,
    so the budget is swept; the first stop is the first clock check at 1,000
    nodes, which is comfortably inside the cap.
    """
    b = _corpus_board(12)
    opts = Options(True, False, False, True)  # propagation off: interval 1000
    for i in range(1, 200):
        r = solve(b, opts, TraceRecorder(enabled=True), timeout_s=i * 0.001)
        nodes = r.metrics["nodes_explored"]
        if r.timed_out and nodes > 0 and not r.trace.truncated:
            assigns = sum(1 for e in r.trace.events if e.kind == "assign")
            assert assigns == nodes, (
                f"reported {nodes} nodes but made {assigns} assignments")
            return
    raise AssertionError("no budget produced a traced, untruncated timeout")


def test_an_already_spent_budget_explores_nothing():
    b = _corpus_board(9)
    r = solve(b, Options(True, False, False, True), TraceRecorder(enabled=False),
              timeout_s=0.0)
    assert r.timed_out
    assert r.metrics["nodes_explored"] == 0
    assert r.solution is None


def test_setup_and_presearch_are_inside_runtime():
    """The two phases before the first guess, both counted in runtime_ms.

    They are reported separately because the UI labelled the whole of
    runtime_ms "searching" — including on puzzles propagation settles with
    zero nodes explored.
    """
    b = _corpus_board(9)
    m = solve(b, Options(True, True, False, True),
              TraceRecorder(enabled=False)).metrics
    assert m["setup_ms"] > 0
    assert m["setup_ms"] + m["presearch_ms"] <= m["runtime_ms"]
    assert m["nodes_explored"] == 0, "9x9 is settled by propagation alone"
