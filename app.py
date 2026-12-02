"""HTTP API over both solvers. Stateless: nothing is cached or kept between
requests; `reveal` re-solves from the clues (corpus first)."""

from __future__ import annotations

import hashlib
import random
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from kakurasu import backtracking, corpus, sat_solver
from kakurasu.api_models import (
    BacktrackingRequest, Clues, NewPuzzleRequest, RevealRequest, SatRequest,
    ValidateRequest,
)
from kakurasu.backtracking import Options
from kakurasu.board import Board, validate
from kakurasu.generator import GenerationFailed, default_p, generate
from kakurasu.trace import TraceRecorder

app = FastAPI(title="Kakurasu")

LIVE_GENERATION_MAX_N = 12
DIFFICULTY_ORDER = ["easy", "medium", "hard"]


def puzzle_id(n: int, rows, cols) -> str:
    """Content hash for corpus lookup / labelling only; never a server key."""
    raw = f"{n}|{','.join(map(str, rows))}|{','.join(map(str, cols))}"
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


@lru_cache(maxsize=1)
def _corpus() -> dict:
    # Read-only static data loaded from disk, not session state.
    return corpus.load_all()


def _corpus_lookup(board: Board):
    for p in _corpus().get(board.n, []):
        if p.rows == board.rows and p.cols == board.cols:
            return p
    return None


def _board(clues: Clues) -> Board:
    return Board(clues.n, tuple(clues.rows), tuple(clues.cols))


def _trace_json(trace) -> dict:
    return {
        "events": [{"step": e.step, "kind": e.kind, "payload": e.payload,
                    "explain": e.explain} for e in trace.events],
        "truncated": trace.truncated,
        "total": trace.total,
    }


def _run_twice(board, run, want_trace: bool) -> dict:
    """`run(recorder)` -> result. Untraced pass supplies the reported metrics
    (spec section 9: tracing work must not contaminate timings); the traced
    pass, if requested, supplies only the events and traced_runtime_ms."""
    plain = run(TraceRecorder(enabled=False))
    metrics = dict(plain.metrics)
    metrics["traced_runtime_ms"] = None
    out = {"solution": plain.solution, "timed_out": plain.timed_out,
           "metrics": metrics, "trace": _trace_json(plain.trace)}
    # Spec A3: a grid is validated against the clues before it is displayed.
    if plain.solution is not None and not validate(board, plain.solution).solved:
        out["solution"] = None
        out["invalid"] = True
    if want_trace and not plain.timed_out:
        traced = run(TraceRecorder(enabled=True))
        metrics["traced_runtime_ms"] = traced.metrics["runtime_ms"]
        out["trace"] = _trace_json(traced.trace)
    return out


@app.post("/api/puzzle/new")
def new_puzzle(req: NewPuzzleRequest):
    n = req.n
    note = None
    source = "generated"
    puzzle = None
    if req.difficulty is None and n <= LIVE_GENERATION_MAX_N:
        seed = req.seed if req.seed is not None else random.SystemRandom().randrange(2**31)
        try:
            puzzle = generate(n, seed)
        except GenerationFailed:
            note = "Live generation failed; served a stored puzzle instead."
    if puzzle is None:
        source = "corpus"
        pool = _corpus().get(n, [])
        if req.difficulty is not None:
            have = [d for d in DIFFICULTY_ORDER if any(p.difficulty == d for p in pool)]
            want = DIFFICULTY_ORDER.index(req.difficulty)
            # Nearest available; ties go to the easier level.
            got = min(have, key=lambda d: (abs(DIFFICULTY_ORDER.index(d) - want),
                                           DIFFICULTY_ORDER.index(d)))
            if got != req.difficulty:
                note = (f"No {req.difficulty} puzzle exists at {n}x{n}; "
                        f"served {got} instead.")
            pool = [p for p in pool if p.difficulty == got]
        rng = random.Random(req.seed) if req.seed is not None else random.SystemRandom()
        puzzle = rng.choice(pool)
    return {
        "puzzle_id": puzzle_id(puzzle.n, puzzle.rows, puzzle.cols),
        "n": puzzle.n,
        "clues": {"rows": list(puzzle.rows), "cols": list(puzzle.cols)},
        "source": source,
        "seed_requested": puzzle.seed_requested,
        "seed_used": puzzle.seed_used,
        "p": puzzle.p,
        "difficulty": puzzle.difficulty,
        "requested_difficulty": req.difficulty,
        "note": note,
    }


@app.post("/api/puzzle/reveal")
def reveal(req: RevealRequest):
    board = _board(req.clues)
    known = _corpus_lookup(board)
    if known is not None:
        return {"solution": known.solution, "source": "corpus", "timed_out": False}
    res = sat_solver.solve(board, TraceRecorder(enabled=False), probe=False,
                           timeout_s=req.timeout_s)
    if res.solution is not None and not validate(board, res.solution).solved:
        return {"solution": None, "source": "solved", "timed_out": res.timed_out,
                "invalid": True}
    return {"solution": res.solution, "source": "solved", "timed_out": res.timed_out}


@app.post("/api/solve/backtracking")
def solve_backtracking(req: BacktrackingRequest):
    board = _board(req.clues)
    opts = Options(**req.options.model_dump())
    return _run_twice(
        board,
        lambda rec: backtracking.solve(board, opts, rec, timeout_s=req.timeout_s),
        req.trace)


@app.post("/api/solve/sat")
def solve_sat(req: SatRequest):
    board = _board(req.clues)
    return _run_twice(
        board,
        lambda rec: sat_solver.solve(board, rec, probe=True, timeout_s=req.timeout_s),
        req.trace)


@app.post("/api/validate")
def validate_grid(req: ValidateRequest):
    r = validate(_board(req.clues), [list(row) for row in req.grid])
    return {"solved": r.solved, "row_ok": r.row_ok, "col_ok": r.col_ok,
            "row_sums": r.row_sums, "col_sums": r.col_sums}


@app.get("/api/puzzles")
def puzzles():
    """Corpus index (no solutions)."""
    sizes = {}
    for n, pool in sorted(_corpus().items()):
        counts: dict = {}
        for p in pool:
            counts[p.difficulty] = counts.get(p.difficulty, 0) + 1
        sizes[str(n)] = {
            "total": len(pool),
            "difficulty_counts": counts,
            "puzzles": [{"puzzle_id": puzzle_id(p.n, p.rows, p.cols), "n": p.n,
                         "difficulty": p.difficulty, "p": p.p,
                         "seed_used": p.seed_used,
                         "clues": {"rows": list(p.rows), "cols": list(p.cols)}}
                        for p in pool],
        }
    return {"sizes": sizes}


class NoCacheStatic(StaticFiles):
    """StaticFiles that always makes the browser revalidate.

    Starlette sends an ETag and Last-Modified but no Cache-Control, and with
    no Cache-Control a browser is free to apply *heuristic* freshness and
    serve a cached copy without asking. That bit during development: edits to
    app.js did not appear on reload. ``no-cache`` means "ask every time", not
    "do not store", so the ETag still makes the answer a cheap 304.
    """

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


_static = Path(__file__).resolve().parent / "static"
if _static.is_dir():  # Task 11 creates it; the API works without it
    app.mount("/", NoCacheStatic(directory=_static, html=True), name="static")


if __name__ == "__main__":
    import os

    import uvicorn

    # RELOAD defaults on because the alternative bites silently: a server
    # started before an edit keeps the old module in memory and answers with
    # the old shape, so the page renders a metric added since it booted as
    # "NaN" with nothing on screen to say the process is stale. PORT is
    # configurable because 8000 is a popular port and the failure when it is
    # taken ("address already in use") says nothing about what to do next.
    reload = os.environ.get("RELOAD", "1") != "0"
    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run("app:app" if reload else app, host="127.0.0.1", port=port,
                reload=reload)
