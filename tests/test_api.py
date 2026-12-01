import pytest
from fastapi.testclient import TestClient

from app import app
from kakurasu import corpus
from kakurasu.board import validate, Board

client = TestClient(app)


def post(path, **body):
    return client.post(path, json=body)


def test_new_puzzle_returns_clues_and_both_seeds_but_no_solution():
    r = post("/api/puzzle/new", n=6).json()
    assert len(r["clues"]["rows"]) == 6 and "solution" not in r
    assert r["seed_requested"] is not None and r["seed_used"] is not None
    assert r["source"] == "generated" and r["puzzle_id"]


def test_new_puzzle_is_reproducible_from_seed_used():
    a = post("/api/puzzle/new", n=6, seed=3).json()
    b = post("/api/puzzle/new", n=6, seed=a["seed_used"]).json()
    assert a["clues"] == b["clues"] and b["seed_used"] == a["seed_used"]


def test_large_sizes_are_served_from_the_corpus():
    r = post("/api/puzzle/new", n=14).json()
    assert r["n"] == 14 and r["source"] == "corpus"


def test_difficulty_served_from_corpus_when_it_exists():
    r = post("/api/puzzle/new", n=10, difficulty="hard").json()
    assert r["source"] == "corpus" and r["difficulty"] == "hard"
    assert r["requested_difficulty"] == "hard" and r["note"] is None


@pytest.mark.parametrize("n,asked,got", [
    (5, "hard", "easy"), (6, "medium", "easy"),
    (13, "medium", "easy"), (15, "medium", "easy"),
])
def test_missing_difficulty_returns_nearest_and_says_so(n, asked, got):
    r = post("/api/puzzle/new", n=n, difficulty=asked).json()
    assert r["source"] == "corpus" and r["n"] == n
    assert r["difficulty"] == got and r["requested_difficulty"] == asked
    assert asked in r["note"] and got in r["note"]


def test_reveal_solves_from_clues_with_no_server_state():
    new = post("/api/puzzle/new", n=5).json()
    rev = post("/api/puzzle/reveal", clues=new["clues"]).json()
    assert len(rev["solution"]) == 5
    board = Board(5, tuple(new["clues"]["rows"]), tuple(new["clues"]["cols"]))
    assert validate(board, rev["solution"]).solved


def test_reveal_consults_corpus_first():
    p = corpus.load(8)[0]
    rev = post("/api/puzzle/reveal", clues={"rows": list(p.rows), "cols": list(p.cols)}).json()
    assert rev["source"] == "corpus" and rev["solution"] == p.solution


def test_reveal_unsolvable_is_null():
    r = post("/api/puzzle/reveal", clues={"rows": [11, 0, 0, 0], "cols": [0, 0, 0, 0]})
    assert r.status_code == 200 and r.json()["solution"] is None


def test_reported_runtime_comes_from_the_untraced_pass():
    # 9x9 hard: ~17k trace events, so event-building dominates and
    # runtime_ms <= traced_runtime_ms holds with a wide margin (~24 vs ~38 ms).
    clues = post("/api/puzzle/new", n=9, difficulty="hard").json()["clues"]
    r = post("/api/solve/backtracking", clues=clues, options={}, trace=True).json()
    m = r["metrics"]
    assert r["trace"]["events"] and r["solution"]
    assert 0 < m["runtime_ms"] <= m["traced_runtime_ms"]


def test_sat_reports_both_runtimes():
    # SAT emits ~100 events regardless of effort, so tracing is nearly free and
    # an ordering assertion would be noise; assert only that both are reported.
    clues = post("/api/puzzle/new", n=8, difficulty="medium").json()["clues"]
    r = post("/api/solve/sat", clues=clues, trace=True).json()
    assert r["trace"]["events"] and r["solution"]
    assert r["metrics"]["runtime_ms"] > 0 and r["metrics"]["traced_runtime_ms"] > 0


def test_untraced_request_has_no_events_and_no_traced_runtime():
    clues = post("/api/puzzle/new", n=6).json()["clues"]
    r = post("/api/solve/sat", clues=clues, trace=False).json()
    assert r["trace"]["events"] == [] and r["metrics"]["traced_runtime_ms"] is None


def test_unsatisfiable_clues_give_a_clean_answer_not_a_500():
    clues = {"rows": [11, 0, 0, 0], "cols": [0, 0, 0, 0]}
    for path in ("/api/solve/sat", "/api/solve/backtracking"):
        for trace in (False, True):
            r = post(path, clues=clues, trace=trace)
            assert r.status_code == 200 and r.json()["solution"] is None
            assert not r.json()["timed_out"]


def test_malformed_validate_input_is_422_not_500():
    clues = {"rows": [1, 1], "cols": [1, 1]}
    assert post("/api/validate", clues=clues, grid=[[0, 1]]).status_code == 422
    assert post("/api/validate", clues=clues, grid=[[0, 5], [1, 0]]).status_code == 422
    assert post("/api/validate", clues=clues, grid=[[0, 1], [1]]).status_code == 422
    assert post("/api/validate", clues={"rows": [1, 1], "cols": [1]},
                grid=[[0, 1], [1, 0]]).status_code == 422


def test_validate_reports_per_line_results():
    p = corpus.load(5)[0]
    r = post("/api/validate", clues={"rows": list(p.rows), "cols": list(p.cols)},
             grid=p.solution).json()
    assert r["solved"] and all(r["row_ok"]) and all(r["col_ok"])


def test_timeout_is_reported_rather_than_hanging():
    clues = post("/api/puzzle/new", n=12).json()["clues"]
    opts = {"forward_check": False, "propagate": False, "white_first": False, "fewest_first": False}
    r = post("/api/solve/backtracking", clues=clues, options=opts, trace=False,
             timeout_s=0.2).json()
    assert r["timed_out"] and r["solution"] is None and r["metrics"]["runtime_ms"] > 0


def test_corpus_index_has_no_solutions():
    r = client.get("/api/puzzles").json()
    assert r["sizes"]["9"]["difficulty_counts"]["hard"] == 1
    assert "solution" not in r["sizes"]["9"]["puzzles"][0]
