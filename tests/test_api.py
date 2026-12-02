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


# 4x4 is the stable case: every one of the 2^16 grids was enumerated and all
# 64,382 uniquely solvable boards are easy, so no corpus rebuild can ever give
# it a medium or a hard. 5x5 and 6x6 now carry a medium (the builder hunts for
# the rare ones), so asking for hard falls back one step rather than two.
@pytest.mark.parametrize("n,asked,got", [
    (4, "medium", "easy"), (4, "hard", "easy"),
    (5, "hard", "medium"), (6, "hard", "medium"),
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


@pytest.mark.parametrize("module_name,path,extra", [
    ("backtracking", "/api/solve/backtracking", {"options": {}}),
    ("sat_solver", "/api/solve/sat", {}),
])
def test_reported_runtime_comes_from_the_untraced_pass(monkeypatch, module_name, path, extra):
    # Deterministic: wrap the solver, stamp a sentinel runtime on each pass
    # keyed by whether its recorder was enabled, and check which one is reported.
    import app as app_module
    module = getattr(app_module, module_name)
    real = module.solve
    calls = []

    def spy(board, *args, **kwargs):
        recorder = next(a for a in list(args) + list(kwargs.values())
                        if hasattr(a, "enabled"))
        res = real(board, *args, **kwargs)
        res.metrics["runtime_ms"] = 222.0 if recorder.enabled else 111.0
        calls.append(recorder.enabled)
        return res

    monkeypatch.setattr(module, "solve", spy)
    puzzle = corpus.load(8)[0]
    body = {"rows": list(puzzle.rows), "cols": list(puzzle.cols)}
    r = post(path, clues=body, trace=True, **extra).json()
    assert calls == [False, True]            # untraced first, then traced
    assert r["metrics"]["runtime_ms"] == 111.0
    assert r["metrics"]["traced_runtime_ms"] == 222.0
    assert r["trace"]["events"]
    calls.clear()
    r = post(path, clues=body, trace=False, **extra).json()
    assert calls == [False] and r["metrics"]["traced_runtime_ms"] is None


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
    hard = next(p for p in corpus.load(12) if p.difficulty == "hard")
    clues = {"rows": list(hard.rows), "cols": list(hard.cols)}
    opts = {"forward_check": False, "propagate": False, "white_first": False, "fewest_first": False}
    r = post("/api/solve/backtracking", clues=clues, options=opts, trace=False,
             timeout_s=0.2).json()
    assert r["timed_out"] and r["solution"] is None and r["metrics"]["runtime_ms"] > 0


def test_corpus_index_has_no_solutions():
    r = client.get("/api/puzzles").json()
    assert r["sizes"]["9"]["difficulty_counts"]["hard"] == 1
    assert "solution" not in r["sizes"]["9"]["puzzles"][0]


def test_invalid_solver_output_is_withheld_and_flagged(monkeypatch):
    # Spec A3: a grid that fails the clues must never reach the display.
    import app as app_module
    from kakurasu.board import compute_clues
    b = compute_clues([[1, 0], [0, 1]])
    clues = {"rows": list(b.rows), "cols": list(b.cols)}
    real = app_module.sat_solver.solve

    def bad(board, rec, **kw):
        res = real(board, rec, **kw)
        res.solution = [[0, 0], [0, 0]]
        return res

    monkeypatch.setattr(app_module.sat_solver, "solve", bad)
    r = post("/api/solve/sat", clues=clues, trace=False).json()
    assert r["solution"] is None and r["invalid"] is True
    r = post("/api/puzzle/reveal", clues=clues).json()
    assert r["solution"] is None and r["invalid"] is True


def test_static_files_must_be_revalidated_not_served_from_cache():
    # Without Cache-Control a browser may apply heuristic freshness and serve a
    # stale app.js after an edit, which is exactly what happened in use. The
    # ETag must survive too, or revalidation stops being a cheap 304.
    r = client.get("/app.js")
    assert r.status_code == 200
    assert r.headers.get("cache-control") == "no-cache"
    assert r.headers.get("etag")
