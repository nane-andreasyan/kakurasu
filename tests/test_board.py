from kakurasu.board import Board, compute_clues, max_clue, validate


def test_compute_clues_weights_are_one_indexed():
    # 2x2, shade (1,2) and (2,1)
    grid = [[0, 1], [1, 0]]
    b = compute_clues(grid)
    assert b.rows == (2, 1)   # row1: col 2 -> 2 ; row2: col 1 -> 1
    assert b.cols == (2, 1)   # col1: row 2 -> 2 ; col2: row 1 -> 1


def test_validate_reports_per_line_status():
    b = Board(n=2, rows=(2, 1), cols=(2, 1))
    r = validate(b, [[0, 1], [1, 0]])
    assert r.solved and r.row_ok == [True, True] and r.row_sums == [2, 1]


def test_validate_flags_only_the_wrong_lines():
    b = Board(n=2, rows=(2, 1), cols=(2, 1))
    r = validate(b, [[0, 0], [1, 0]])
    assert not r.solved and r.row_ok == [False, True]


def test_max_clue():
    assert max_clue(4) == 10 and max_clue(15) == 120


def test_validate_rejects_a_grid_that_is_not_n_by_n():
    """The shape check is the guard's job, not its precondition.

    This is what catches a malformed solver result in app.py and bench.py.
    Pairing sums with clues by zip alone let the worst case through: an empty
    grid makes zero pairs and `all([])` is True, so `[]` validated as a solved
    puzzle. Short and ragged rows are the same hole one step down.
    """
    b = compute_clues([[1, 0], [0, 1]])
    assert validate(b, []).solved is False
    assert validate(b, [[1, 0]]).solved is False            # too few rows
    assert validate(b, [[1, 0], [0, 1], [0, 0]]).solved is False  # too many
    assert validate(b, [[1], [0, 1]]).solved is False       # ragged, no raise
    assert validate(b, [[1, 0], [0, 1]]).solved is True     # the real thing


def test_validate_requires_a_verdict_for_every_line():
    """A Board whose clue tuples are shorter than n must not validate.

    `zip` stops at the shorter side, so a 2x2 grid against a board carrying
    one row clue would otherwise be judged on that one line alone.
    """
    short = Board(n=2, rows=(1,), cols=(1, 2))
    assert validate(short, [[1, 0], [0, 1]]).solved is False
