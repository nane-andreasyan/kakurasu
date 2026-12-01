"""Backtracking CSP solver for Kakurasu.

Only the all-toggles-off baseline is implemented here: cells are assigned in
row-major order, 1 (shaded) before 0, and a line is tested only at the moment
its final cell is assigned, by looking its completed mask up in the line's
pattern domain. There is no domain filtering, no propagation and no
partial-sum bound check, so rows prune at the end of each row and columns only
in the last row. That weakness is deliberate: it is the reference the
optimised configurations are compared against.

``Options`` already carries the four optimisation toggles; they are accepted
but not yet honoured.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from kakurasu.board import Board
from kakurasu.patterns import patterns_for
from kakurasu.trace import Trace, TraceRecorder

_CLOCK_CHECK_INTERVAL = 1000


@dataclass(frozen=True)
class Options:
    forward_check: bool = True
    propagate: bool = True
    white_first: bool = True
    fewest_first: bool = True


@dataclass
class SolveResult:
    solution: list[list[int]] | None
    metrics: dict
    trace: Trace
    timed_out: bool


class _Timeout(Exception):
    pass


def solve(
    board: Board,
    options: Options,
    recorder: TraceRecorder,
    timeout_s: float | None = None,
) -> SolveResult:
    start = time.perf_counter()
    n = board.n
    # 1-indexed clue lookups are done as clue[i-1]; masks use bit (pos-1).
    row_domains = [set(patterns_for(n, c)) for c in board.rows]
    col_domains = [set(patterns_for(n, c)) for c in board.cols]
    total_patterns = sum(len(d) for d in row_domains) + sum(len(d) for d in col_domains)

    grid = [[0] * n for _ in range(n)]
    col_masks = [0] * n
    row_masks = [0] * n
    nodes = 0
    backtracks = 0
    deadline = None if timeout_s is None else start + timeout_s
    emit = recorder.emit

    emit(
        "init",
        {"n": n, "rows": list(board.rows), "cols": list(board.cols)},
        f"Starting a plain backtracking search on a {n}x{n} grid. Cells are filled "
        "row by row, trying shaded before white, and a row or column is only "
        "checked once its last cell has been filled.",
    )

    def search(k: int) -> bool:
        nonlocal nodes, backtracks
        if k == n * n:
            return True
        r, c = divmod(k, n)
        emit(
            "select_cell",
            {"row": r + 1, "col": c + 1},
            f"Next cell in row-major order is row {r + 1}, column {c + 1}; "
            "no smarter choice is made, the search simply follows the grid order.",
        )
        for value in (1, 0):
            nodes += 1
            if deadline is not None and nodes % _CLOCK_CHECK_INTERVAL == 0:
                if time.perf_counter() >= deadline:
                    raise _Timeout
            grid[r][c] = value
            if value:
                row_masks[r] |= 1 << c
                col_masks[c] |= 1 << r
            emit(
                "assign",
                {"row": r + 1, "col": c + 1, "value": value},
                f"Try {'shading' if value else 'leaving white'} row {r + 1}, "
                f"column {c + 1}; nothing rules it out yet because lines are "
                "only checked when complete.",
            )
            reason = None
            if c == n - 1 and row_masks[r] not in row_domains[r]:
                total = sum(j + 1 for j in range(n) if row_masks[r] >> j & 1)
                reason = (
                    f"Row {r + 1} is now complete and sums to {total}, but its "
                    f"clue is {board.rows[r]} — this branch cannot work."
                )
            elif r == n - 1 and col_masks[c] not in col_domains[c]:
                total = sum(i + 1 for i in range(n) if col_masks[c] >> i & 1)
                reason = (
                    f"Column {c + 1} is now complete and sums to {total}, but its "
                    f"clue is {board.cols[c]} — this branch cannot work."
                )
            if reason is None:
                if search(k + 1):
                    return True
            else:
                emit("conflict", {"row": r + 1, "col": c + 1, "value": value}, reason)
            # Undo this cell.
            if value:
                row_masks[r] &= ~(1 << c)
                col_masks[c] &= ~(1 << r)
            grid[r][c] = 0
            backtracks += 1
            emit(
                "backtrack",
                {"row": r + 1, "col": c + 1, "value": value},
                f"Undo row {r + 1}, column {c + 1} (was "
                f"{'shaded' if value else 'white'}) because it led to a "
                "dead end, then try the next option.",
            )
        return False

    timed_out = False
    solved = False
    try:
        solved = search(0)
    except _Timeout:
        timed_out = True

    if solved:
        emit(
            "solved",
            {"nodes": nodes},
            "Every row and column sum matches its clue, so the grid is a solution.",
        )
    elif timed_out:
        emit(
            "exhausted",
            {"nodes": nodes, "timed_out": True},
            "The time limit ran out before the search finished, so it is unknown "
            "whether a solution exists.",
        )
    else:
        emit(
            "exhausted",
            {"nodes": nodes},
            "Every combination was tried and each one broke a clue, so this "
            "puzzle has no solution.",
        )

    metrics = {
        "nodes_explored": nodes,
        "backtracks": backtracks,
        "cells_forced_by_propagation": 0,
        "patterns_pruned": 0,
        "patterns_remaining_after_presearch": total_patterns,
        "runtime_ms": (time.perf_counter() - start) * 1000.0,
        "solved_by_propagation_alone": False,
        "percent_determined_presearch": 0.0,
    }
    return SolveResult(
        solution=[row[:] for row in grid] if solved else None,
        metrics=metrics,
        trace=recorder.finish(),
        timed_out=timed_out,
    )

