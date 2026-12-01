"""Difficulty rating derived from the solver's own behaviour."""

from __future__ import annotations

from .backtracking import Options, solve
from .board import Board
from .trace import TraceRecorder

MEDIUM_MAX_BACKTRACKS = 50


def classify(board: Board) -> str:
    """'easy' if propagation alone solves it, 'medium' if search needs fewer
    than MEDIUM_MAX_BACKTRACKS backtracks, else 'hard'. All toggles on."""
    result = solve(board, Options(), TraceRecorder(enabled=False))
    if result.metrics["solved_by_propagation_alone"]:
        return "easy"
    if result.metrics["backtracks"] < MEDIUM_MAX_BACKTRACKS:
        return "medium"
    return "hard"
