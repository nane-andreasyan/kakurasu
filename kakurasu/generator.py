"""Seeded puzzle generator that only returns uniquely solvable puzzles."""

from __future__ import annotations

import random
from dataclasses import dataclass

from .board import compute_clues
from .difficulty import classify
from .sat_solver import count_solutions


class GenerationFailed(Exception):
    """No uniquely solvable puzzle found within max_attempts."""


@dataclass(frozen=True)
class Puzzle:
    n: int
    rows: tuple[int, ...]
    cols: tuple[int, ...]
    solution: list[list[int]]
    seed_requested: int
    seed_used: int  # only this seed reproduces the instance
    p: float
    attempts: int
    difficulty: str


def default_p(n: int) -> float:
    """Shading probability: 0.5 up to n=9, 0.8 from n=10 (uniqueness rate
    collapses at p=0.5 for large n; small grids at 0.8 are dull to play)."""
    return 0.5 if n <= 9 else 0.8


def generate(n: int, seed: int, p: float | None = None, max_attempts: int = 200) -> Puzzle:
    if p is None:
        p = default_p(n)
    for attempt in range(max_attempts):
        used = seed + attempt
        rng = random.Random(used)
        grid = [[1 if rng.random() < p else 0 for _ in range(n)] for _ in range(n)]
        board = compute_clues(grid)
        if count_solutions(board, limit=2) == 1:
            return Puzzle(
                n=n, rows=board.rows, cols=board.cols, solution=grid,
                seed_requested=seed, seed_used=used, p=p,
                attempts=attempt + 1, difficulty=classify(board),
            )
    raise GenerationFailed(
        f"no unique {n}x{n} puzzle in {max_attempts} attempts (seed={seed}, p={p})"
    )
