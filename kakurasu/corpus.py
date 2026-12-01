"""Loader for the committed puzzle corpus (data/puzzles/n{NN}.json)."""

from __future__ import annotations

import json
from pathlib import Path

from .generator import Puzzle

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "puzzles"


def puzzle_from_dict(d: dict) -> Puzzle:
    return Puzzle(
        n=d["n"], rows=tuple(d["rows"]), cols=tuple(d["cols"]),
        solution=[list(r) for r in d["solution"]],
        seed_requested=d["seed_requested"], seed_used=d["seed_used"],
        p=d["p"], attempts=d["attempts"], difficulty=d["difficulty"],
    )


def puzzle_to_dict(p: Puzzle) -> dict:
    return {
        "n": p.n, "rows": list(p.rows), "cols": list(p.cols),
        "solution": p.solution, "seed_requested": p.seed_requested,
        "seed_used": p.seed_used, "p": p.p, "attempts": p.attempts,
        "difficulty": p.difficulty,
    }


def load(n: int, data_dir: Path | None = None) -> list[Puzzle]:
    path = (data_dir or DATA_DIR) / f"n{n:02d}.json"
    with open(path, encoding="utf-8") as f:
        return [puzzle_from_dict(d) for d in json.load(f)]


def load_all(data_dir: Path | None = None) -> dict[int, list[Puzzle]]:
    out: dict[int, list[Puzzle]] = {}
    for path in sorted((data_dir or DATA_DIR).glob("n[0-9][0-9].json")):
        n = int(path.stem[1:])
        out[n] = load(n, data_dir)
    return out
