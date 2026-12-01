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
