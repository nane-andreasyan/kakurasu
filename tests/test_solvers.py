import random

import pytest

from kakurasu.backtracking import Options, solve as bt_solve
from kakurasu.board import Board, max_clue, validate
from kakurasu.corpus import load_all
from kakurasu.sat_solver import solve as sat_solve
from kakurasu.trace import TraceRecorder


def _off():
    return TraceRecorder(enabled=False)


def test_both_solvers_agree_with_the_clues_on_every_corpus_puzzle():
    # Review Focus 2: compare each solution to the CLUES, not to each other.
    for n, puzzles in load_all().items():
        for p in puzzles:
            b = Board(n=n, rows=p.rows, cols=p.cols)
            bt = bt_solve(b, Options(), _off())
            st = sat_solve(b, _off(), probe=False)
            assert bt.solution is not None and validate(b, bt.solution).solved, (n, p.seed_used)
            assert st.solution is not None and validate(b, st.solution).solved, (n, p.seed_used)


def test_corpus_puzzles_are_genuinely_unique_so_solvers_must_also_match():
    for n, puzzles in load_all().items():
        for p in puzzles:
            b = Board(n=n, rows=p.rows, cols=p.cols)
            assert bt_solve(b, Options(), _off()).solution == p.solution, (n, p.seed_used)
            st = sat_solve(b, _off(), probe=True)
            assert st.solution == p.solution, (n, p.seed_used)
            assert st.metrics["cells_forced_by_probing"] == n * n, (n, p.seed_used)


def test_corpus_covers_the_required_sizes():
    # Floor of 15 matches bench.py --instances 15 (controller ruling R17); it
    # was not lowered to hide a failure. Sizes 13-15 are slow to generate.
    all_p = load_all()
    assert all(len(all_p[n]) >= 15 for n in range(4, 13))
    assert all(len(all_p[n]) >= 5 for n in range(13, 16))


def test_corpus_records_p_and_difficulty():
    for puzzles in load_all().values():
        for p in puzzles:
            assert 0.0 < p.p < 1.0
            assert p.difficulty in ("easy", "medium", "hard")


def _all_options():
    return [Options(a, b, c, d) for a in (True, False) for b in (True, False)
            for c in (True, False) for d in (True, False)]


def test_seeded_sweep_of_random_clue_boards_never_disagrees():
    # Regression guard for backtracking pruning: random clues are mostly
    # unsatisfiable, the direction where a pruning bug hides as a plausible
    # "no solution". Every toggle config must match SAT's verdict.
    rng = random.Random(20261201)
    configs = _all_options()
    assert len(configs) == 16
    sat_count = unsat_count = 0
    for _ in range(40):
        n = rng.choice([3, 4, 5])
        b = Board(n=n,
                  rows=tuple(rng.randint(0, max_clue(n)) for _ in range(n)),
                  cols=tuple(rng.randint(0, max_clue(n)) for _ in range(n)))
        st = sat_solve(b, _off(), probe=False)
        if st.solution is None:
            unsat_count += 1
        else:
            sat_count += 1
            assert validate(b, st.solution).solved
        for opt in configs:
            bt = bt_solve(b, opt, _off())
            assert (bt.solution is None) == (st.solution is None), (b, opt)
            if bt.solution is not None:
                assert validate(b, bt.solution).solved, (b, opt)
    assert sat_count > 0 and unsat_count > 0  # both directions exercised


def test_sat_probing_detects_a_genuinely_free_cell():
    # Spec 7.3: non-uniqueness alarm. Two solutions exist, so some cell is free.
    b = Board(3, rows=(3, 3, 3), cols=(3, 3, 3))
    r = sat_solve(b, TraceRecorder(enabled=True), probe=True)
    assert validate(b, r.solution).solved
    assert r.metrics["cells_forced_by_probing"] < b.n * b.n
    probes = [e for e in r.trace.events if e.kind == "probe"]
    assert len(probes) == b.n * b.n
    assert any(e.payload["forced"] is False for e in probes)
