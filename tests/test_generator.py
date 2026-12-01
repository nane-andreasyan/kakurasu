import pytest

from kakurasu.board import Board, validate
from kakurasu.difficulty import MEDIUM_MAX_BACKTRACKS, classify
from kakurasu.generator import GenerationFailed, default_p, generate
from kakurasu.sat_solver import count_solutions


def test_default_p_splits_at_nine():
    assert default_p(9) == 0.5 and default_p(10) == 0.8
    assert default_p(4) == 0.5 and default_p(15) == 0.8


def test_generated_puzzles_are_unique_and_match_their_solution():
    for n in (4, 5, 6):
        p = generate(n, seed=1)
        b = Board(n=n, rows=p.rows, cols=p.cols)
        assert validate(b, p.solution).solved
        assert count_solutions(b, limit=2) == 1


def test_seed_used_reproduces_the_instance_and_may_differ_from_requested():
    # Uniqueness retries advance the seed.
    a = generate(6, seed=1)
    assert generate(6, seed=a.seed_used).rows == a.rows
    assert a.seed_requested == 1
    assert a.seed_used == 1 + a.attempts - 1


def test_seed_used_reproduces_when_retries_happened():
    for s in range(1, 30):
        a = generate(5, seed=s)
        if a.attempts > 1:
            b = generate(5, seed=a.seed_used)
            assert (b.rows, b.cols, b.solution) == (a.rows, a.cols, a.solution)
            assert b.seed_used == a.seed_used and b.attempts == 1
            return
    pytest.fail("no retry observed in the sampled seeds")


def test_puzzle_records_p():
    assert generate(4, seed=1).p == 0.5
    assert generate(4, seed=1, p=0.7).p == 0.7


def test_generation_reports_failure_rather_than_hanging():
    with pytest.raises(GenerationFailed):
        generate(15, seed=1, p=0.5, max_attempts=2)


def test_classify_returns_a_known_level():
    p = generate(5, seed=3)
    assert classify(Board(n=5, rows=p.rows, cols=p.cols)) in {"easy", "medium", "hard"}
    assert generate(5, seed=3).difficulty == classify(Board(n=5, rows=p.rows, cols=p.cols))


def test_easy_means_solved_without_search():
    b = Board(n=4, rows=(0, 0, 0, 0), cols=(0, 0, 0, 0))
    assert classify(b) == "easy"


def test_medium_threshold_constant():
    assert MEDIUM_MAX_BACKTRACKS == 50
