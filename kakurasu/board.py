"""Board type, clue computation and solution validation.

Cells and clues are 1-indexed. A shaded cell at (r, c) contributes its
1-indexed column position c to its row clue and its 1-indexed row position
r to its column clue.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Board:
    n: int
    rows: tuple[int, ...]
    cols: tuple[int, ...]


@dataclass
class ValidationResult:
    solved: bool
    row_ok: list[bool]
    col_ok: list[bool]
    row_sums: list[int]
    col_sums: list[int]


def compute_clues(grid: list[list[int]]) -> Board:
    n = len(grid)
    row_sums = _row_sums(grid)
    col_sums = _col_sums(grid)
    return Board(n=n, rows=tuple(row_sums), cols=tuple(col_sums))


def validate(board: Board, grid: list[list[int]]) -> ValidationResult:
    """Check a grid against the clues. A grid that is not exactly n*n fails.

    The shape check is the point of the function, not a precondition of it.
    This is the guard that catches a malformed solver result (app.py's reveal
    and solve paths, bench.py's `solved` column), so it has to reject the
    malformed cases rather than assume them away. Pairing sums with clues by
    ``zip`` alone made the worst case pass: ``[]`` yields no pairs, ``all([])``
    is True, and an empty grid validated as a solved puzzle. Short rows are
    the same bug one step down, and ragged rows used to raise IndexError out
    of ``_col_sums``.
    """
    n = board.n
    if len(grid) != n or any(len(row) != n for row in grid):
        return ValidationResult(solved=False, row_ok=[], col_ok=[],
                                row_sums=[], col_sums=[])
    row_sums = _row_sums(grid)
    col_sums = _col_sums(grid)
    row_ok = [s == t for s, t in zip(row_sums, board.rows)]
    col_ok = [s == t for s, t in zip(col_sums, board.cols)]
    return ValidationResult(
        # `len(board.rows) == n` is not guaranteed by the Board type, so the
        # zips above could still be short; require one verdict per line.
        solved=(len(row_ok) == n and len(col_ok) == n
                and all(row_ok) and all(col_ok)),
        row_ok=row_ok,
        col_ok=col_ok,
        row_sums=row_sums,
        col_sums=col_sums,
    )


def max_clue(length: int) -> int:
    """Largest possible clue for a line of the given length: 1 + 2 + ... + length."""
    return length * (length + 1) // 2


def _row_sums(grid: list[list[int]]) -> list[int]:
    return [
        sum(c + 1 for c, cell in enumerate(row) if cell)
        for row in grid
    ]


def _col_sums(grid: list[list[int]]) -> list[int]:
    n = len(grid)
    return [
        sum(r + 1 for r in range(n) if grid[r][c])
        for c in range(n)
    ]
