"""Backtracking CSP solver for Kakurasu, with four independent optimisations.

The variables are the n*n cells, each with domain {0, 1}. The constraints are
the 2n lines: a line is satisfiable only if the bits assigned to it so far
agree with at least one of the line's pattern masks (all subsets of positions
summing to the line's clue, from ``patterns.patterns_for``).

``Options`` carries four toggles that are honoured independently, so the
ablation study can switch each one on and off:

``forward_check``
    After every assignment, drop from both crossing lines each pattern whose
    bit at the assigned index disagrees with the assigned value. An empty
    domain means the branch is dead. With it off, a line is only tested at the
    moment its last cell is assigned, by looking the completed mask up in the
    line's domain — rows then prune at the end of a row and columns only in
    the last row. That weakness is deliberate: all-toggles-off is the
    reference the optimised configurations are measured against.

``propagate``
    After every assignment, run the spec §6.3 fixpoint over the filtered
    domains: per line ``forced_one`` is the AND of the surviving masks and
    ``forced_zero`` is ``~(OR of surviving masks) & full_mask``; assign every
    newly forced cell (which filters its crossing line in turn) and repeat
    until nothing changes. Propagation is defined over *filtered* domains, so
    ``propagate`` implies the filtering ``forward_check`` provides and
    ``forward_check`` is a no-op whenever ``propagate`` is on (spec §6.4). The
    fixpoint also runs once before the search starts, and the pre-search
    metrics are taken from that pass.

``white_first``
    Try 0 before 1 rather than 1 before 0.

``fewest_first``
    Branch on the first unassigned cell of the line with the smallest
    surviving pattern domain, rather than the first unassigned cell in
    row-major order.

Every filtered pattern and every assignment is recorded on a single trail, so
undoing a branch restores the domains to exactly the sets they held before it.

Trace event kinds and their payload keys. One kind means one shape, so a
consumer can dispatch on ``kind`` and index the payload without guarding —
which is why the two pre-search events have kinds of their own rather than
reusing ``forced`` and ``conflict`` with a different shape:

======================  ====================================================
``init``                n, rows, cols, forward_check, propagate, white_first,
                        fewest_first
``domains_ready``       total, lines, tightest_line, tightest_index,
                        tightest_clue, tightest_count, loosest_line,
                        loosest_index, loosest_clue, loosest_count
``presearch_summary``   count, percent, patterns_remaining, contradiction
``presearch_conflict``  line_kind, index, clue
``select_cell``         row, col
``assign``              row, col, value
``prune``               row, col, value, removed, row_remaining, col_remaining
``forced``              row, col, value, count, line
``conflict``            row, col, value
``backtrack``           row, col, value
``solved``              nodes
``exhausted``           nodes, timed_out
======================  ====================================================
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from kakurasu.board import Board, max_clue
from kakurasu.patterns import patterns_for
from kakurasu.trace import Trace, TraceRecorder

# How often the search reads the clock, in nodes. The check fires when
# `nodes % interval == 0`, so it fires on the first node too: a deadline that
# has already passed stops the search instead of letting a short one run to
# completion without ever looking.
#
# The interval bounds the overshoot at `interval` nodes of work. A node here
# measures a flat ~2 us from 8x8 to 15x15, so 1000 nodes is ~2 ms — far below
# any timeout worth setting, and reading the clock every node instead would
# cost ~2% of runtime (perf_counter is ~41 ns) to save that 2 ms.
_CLOCK_CHECK_INTERVAL = 1000
# With propagation on, a single node drags a whole fixpoint sweep over all 2n
# domains behind it, so 1000 nodes between clock reads can be many seconds of
# work. Propagating runs explore few nodes anyway, so check far more often.
_PROPAGATING_CLOCK_CHECK_INTERVAL = 16

# Trail entry tags. A cell entry is (_CELL, r, c); a domain entry is
# (_DOM, domains_list, index, removed_set).
_CELL = 0
_DOM = 1

# Conflict locations, as returned by _assign and _propagate.
_ROW = 0
_COL = 1

_UNASSIGNED = -1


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


def _build_domains(board: Board):
    """Per-line pattern domains as sets, plus why the board is unsatisfiable.

    Returns (row_domains, col_domains, empty_reason). ``empty_reason`` is None
    when every line has at least one pattern; otherwise it explains the first
    line whose clue no pattern can reach. O(lines) setup, not search, so it is
    shared by every configuration.
    """
    n = board.n
    row_domains = [set(patterns_for(n, c)) for c in board.rows]
    col_domains = [set(patterns_for(n, c)) for c in board.cols]
    for name, clues, domains in (("Row", board.rows, row_domains),
                                 ("Column", board.cols, col_domains)):
        for i, domain in enumerate(domains):
            if not domain:
                return row_domains, col_domains, (
                    f"{name} {i + 1}'s clue {clues[i]} exceeds the maximum "
                    f"{max_clue(n)}, so no pattern can match it and the puzzle "
                    "has no solution."
                )
    return row_domains, col_domains, None


def _remaining(row_domains, col_domains):
    return sum(len(d) for d in row_domains) + sum(len(d) for d in col_domains)


def _unsatisfiable_result(board, options, row_domains, col_domains, reason,
                          recorder, start, setup_ms):
    if recorder.enabled:
        # Same payload shape as the main path's init/exhausted: one event kind
        # means one set of keys, so a consumer never has to guard a lookup.
        recorder.emit(
            "init",
            {"n": board.n, "rows": list(board.rows), "cols": list(board.cols),
             "forward_check": options.forward_check, "propagate": options.propagate,
             "white_first": options.white_first, "fewest_first": options.fewest_first},
            f"Checking a {board.n}x{board.n} puzzle before any search starts.")
        recorder.emit("exhausted", {"nodes": 0, "timed_out": False}, reason)
    return SolveResult(
        solution=None,
        metrics=_metrics(start=start, setup_ms=setup_ms,
                         remaining=_remaining(row_domains, col_domains)),
        trace=recorder.finish(),
        timed_out=False,
    )


def _metrics(
    *,
    start,
    nodes=0,
    backtracks=0,
    forced=0,
    pruned=0,
    remaining=0,
    solved_by_propagation=False,
    percent_presearch=0.0,
    conflicts=0,
    presearch_ms=0.0,
    setup_ms=0.0,
):
    """The eleven metric keys every result carries, on every path.

    ``conflicts`` counts the branches that broke a clue outright — the guess
    was made, a line was left with no shading that fits, and the branch died
    there. It is NOT ``backtracks``, which increments after every value tried
    and so is within the solution depth of ``nodes_explored``: on an 8x8
    timeout those two read 10,005,000 and 10,004,946. As a share of nodes,
    ``backtracks`` pins to 100% on exactly the hard instances where you want
    signal, which is why the metrics table needed a real conflict count to
    put a percentage against SAT's conflicts-per-decision.

    ``setup_ms`` and ``presearch_ms`` are the two phases that run before the
    first guess: building each line's pattern domains, and the pre-search
    propagation fixpoint. Both are inside ``runtime_ms``, which is why they
    have to be reported separately — the UI labelled the whole of
    ``runtime_ms`` "searching", and on a puzzle propagation settles outright
    that label covers a run with ``nodes_explored == 0``, where about 80% of
    the time is domain building and none of it is search.

    Together they are the counterpart of SAT's ``encode_ms``: everything each
    approach does before it starts guessing.

    ``forced`` and ``pruned`` are both *cumulative work* counters, not net
    counts of the final state: ``forced`` counts cells propagation decided
    without a branch and ``pruned`` counts pattern removals, each over the
    whole run, undone branches included. So ``forced`` can exceed the n*n
    cells on the board and ``pruned`` the patterns the board started with.
    That is deliberate — they are the counterparts of SAT's cumulative unit
    propagations, which the app's metrics table compares them against.

    ``remaining`` is the net size of all 2n domains immediately after the
    pre-search pass — snapshotted there, because the domains keep shrinking
    and growing again as the search moves.
    """
    return {
        "nodes_explored": nodes,
        "backtracks": backtracks,
        "cells_forced_by_propagation": forced,
        "patterns_pruned": pruned,
        "patterns_remaining_after_presearch": remaining,
        "runtime_ms": (time.perf_counter() - start) * 1000.0,
        "solved_by_propagation_alone": solved_by_propagation,
        "percent_determined_presearch": percent_presearch,
        "conflicts": conflicts,
        "presearch_ms": presearch_ms,
        "setup_ms": setup_ms,
    }


def solve(
    board: Board,
    options: Options,
    recorder: TraceRecorder,
    timeout_s: float | None = None,
) -> SolveResult:
    start = time.perf_counter()
    n = board.n
    # 1-indexed clue lookups are done as clue[i-1]; masks use bit (pos-1).
    row_domains, col_domains, empty_reason = _build_domains(board)
    # Inside runtime_ms, and not search: at 15x15 this alone is ~25 ms, and on
    # a puzzle propagation settles outright it is most of the run.
    setup_ms = (time.perf_counter() - start) * 1000.0
    if empty_reason is not None:
        return _unsatisfiable_result(board, options, row_domains, col_domains,
                                     empty_reason, recorder, start, setup_ms)

    # Propagation is defined over filtered domains, so it implies filtering.
    propagating = options.propagate
    filtering = options.forward_check or propagating
    fewest_first = options.fewest_first
    values = (0, 1) if options.white_first else (1, 0)
    full_mask = (1 << n) - 1

    grid = [[_UNASSIGNED] * n for _ in range(n)]
    row_masks = [0] * n
    col_masks = [0] * n
    row_filled = [0] * n
    col_filled = [0] * n
    trail: list[tuple] = []
    assigned = 0
    nodes = 0
    backtracks = 0
    conflicts = 0
    forced_total = 0
    pruned_total = 0
    deadline = None if timeout_s is None else start + timeout_s
    clock_interval = (_PROPAGATING_CLOCK_CHECK_INTERVAL if propagating
                      else _CLOCK_CHECK_INTERVAL)
    emit = recorder.emit
    # Trace pattern: every emit site is wrapped in `if tracing:` so that with
    # tracing off no payload dict, f-string or helper sum is ever built.
    tracing = recorder.enabled

    def _check_deadline():
        if deadline is not None and time.perf_counter() >= deadline:
            raise _Timeout

    def _prune(domains, idx, bit, value):
        """Drop every pattern of line ``idx`` whose ``bit`` disagrees; log it.

        The surviving masks stay in the *same* set object, and the removed
        masks go on the trail, so _undo_to can put back exactly what this call
        took away.
        """
        nonlocal pruned_total
        domain = domains[idx]
        removed = {m for m in domain if (m >> bit) & 1 != value}
        if removed:
            domain -= removed
            trail.append((_DOM, domains, idx, removed))
            pruned_total += len(removed)
        return len(removed)

    def _assign(r, c, value):
        """Assign one cell. Returns None, or (_ROW|_COL, index) on conflict.

        With filtering on, the two crossing lines are pruned and an emptied
        domain is the conflict. With filtering off there is nothing to prune,
        so a line can only be refuted once every one of its cells is assigned.
        """
        nonlocal assigned
        grid[r][c] = value
        row_filled[r] += 1
        col_filled[c] += 1
        assigned += 1
        if value:
            row_masks[r] |= 1 << c
            col_masks[c] |= 1 << r
        trail.append((_CELL, r, c))

        if not filtering:
            if row_filled[r] == n and row_masks[r] not in row_domains[r]:
                return (_ROW, r)
            if col_filled[c] == n and col_masks[c] not in col_domains[c]:
                return (_COL, c)
            return None

        dropped_row = _prune(row_domains, r, c, value)
        dropped_col = _prune(col_domains, c, r, value)
        if tracing and (dropped_row or dropped_col):
            emit(
                "prune",
                {"row": r + 1, "col": c + 1, "value": value,
                 "removed": dropped_row + dropped_col,
                 "row_remaining": len(row_domains[r]),
                 "col_remaining": len(col_domains[c])},
                f"{'Shading' if value else 'Leaving white'} row {r + 1}, column "
                f"{c + 1} contradicts {dropped_row + dropped_col} line patterns, "
                f"so they are dropped now instead of being rediscovered deeper: "
                f"{len(row_domains[r])} shadings still fit row {r + 1} and "
                f"{len(col_domains[c])} still fit column {c + 1}.",
            )
        if not row_domains[r]:
            return (_ROW, r)
        if not col_domains[c]:
            return (_COL, c)
        return None

    def _undo_to(mark):
        """Rewind the trail, restoring cells and domains exactly."""
        nonlocal assigned
        while len(trail) > mark:
            entry = trail.pop()
            if entry[0] == _CELL:
                _, r, c = entry
                if grid[r][c]:
                    row_masks[r] &= ~(1 << c)
                    col_masks[c] &= ~(1 << r)
                grid[r][c] = _UNASSIGNED
                row_filled[r] -= 1
                col_filled[c] -= 1
                assigned -= 1
            else:
                _, domains, idx, removed = entry
                domains[idx] |= removed

    def _propagate():
        """Spec §6.3 fixpoint. Returns (cells forced, conflict location or None).

        Both deductions are one integer operation over the line's surviving
        masks: a bit in the AND is shaded in every surviving pattern, a bit
        missing from the OR is white in every surviving pattern. Either way
        the cell has only one value left, so assigning it loses no solution.
        """
        nonlocal forced_total
        forced_here = 0
        changed = True
        while changed:
            # One sweep is the fixpoint's unit of work, so this bounds the
            # overshoot past the deadline at a single sweep.
            _check_deadline()
            changed = False
            for is_row in (True, False):
                domains = row_domains if is_row else col_domains
                for i in range(n):
                    domain = domains[i]
                    if not domain:
                        return forced_here, ((_ROW if is_row else _COL), i)
                    and_all = full_mask
                    or_all = 0
                    for mask in domain:
                        and_all &= mask
                        or_all |= mask
                    todo = and_all | (~or_all & full_mask)
                    while todo:
                        low = todo & -todo
                        todo ^= low
                        b = low.bit_length() - 1
                        value = (and_all >> b) & 1
                        r, c = (i, b) if is_row else (b, i)
                        current = grid[r][c]
                        if current == value:
                            continue
                        if current != _UNASSIGNED:
                            # Unreachable while filtering is on (the opposite
                            # assignment would already have emptied this
                            # domain), but a contradiction is a conflict.
                            return forced_here, ((_ROW if is_row else _COL), i)
                        if tracing:
                            emit(
                                "forced",
                                {"row": r + 1, "col": c + 1, "value": value,
                                 "count": len(domain),
                                 "line": f"{'row' if is_row else 'column'} {i + 1}"},
                                # Singular when one shading is left, which is
                                # not a rare case: the clues 0, 1, 2 and the
                                # top three each allow exactly one shading, so
                                # "All 1 shadings" was on screen often.
                                (f"The only shading that still fits "
                                 f"{'row' if is_row else 'column'} {i + 1} "
                                 f"{'shades' if value else 'leaves'} "
                                 if len(domain) == 1 else
                                 f"All {len(domain)} shadings that still fit "
                                 f"{'row' if is_row else 'column'} {i + 1} "
                                 f"{'shade' if value else 'leave'} ")
                                + f"{'column' if is_row else 'row'} {b + 1}"
                                + ("" if value else " white")
                                + f", so row {r + 1}, column {c + 1} must be "
                                f"{'shaded' if value else 'white'} — no guess needed.",
                            )
                        forced_here += 1
                        forced_total += 1
                        bad = _assign(r, c, value)
                        changed = True
                        if bad is not None:
                            return forced_here, bad
        return forced_here, None

    def _select():
        """The next cell to branch on."""
        if fewest_first:
            best_r = best_c = -1
            best_size = -1
            for i in range(n):
                if row_filled[i] < n:
                    size = len(row_domains[i])
                    if best_size < 0 or size < best_size:
                        best_size = size
                        best_r = i
                        best_c = grid[i].index(_UNASSIGNED)
            for j in range(n):
                if col_filled[j] < n:
                    size = len(col_domains[j])
                    if best_size < 0 or size < best_size:
                        best_size = size
                        best_c = j
                        for r in range(n):
                            if grid[r][j] == _UNASSIGNED:
                                best_r = r
                                break
            return best_r, best_c
        for r in range(n):
            row = grid[r]
            for c in range(n):
                if row[c] == _UNASSIGNED:
                    return r, c
        raise AssertionError("_select called with every cell assigned")

    def _conflict_explain(bad, r, c, value):
        """Why the branch just taken cannot work. Called only while tracing."""
        kind, i = bad
        line = f"Row {i + 1}" if kind == _ROW else f"Column {i + 1}"
        clue = board.rows[i] if kind == _ROW else board.cols[i]
        if not filtering:
            mask = row_masks[i] if kind == _ROW else col_masks[i]
            total = sum(j + 1 for j in range(n) if mask >> j & 1)
            return (
                f"{line} is now complete and sums to {total}, but its clue is "
                f"{clue} — this branch cannot work."
            )
        return (
            f"After {'shading' if value else 'leaving white'} row {r + 1}, column "
            f"{c + 1}, no pattern at all is left for {line.lower()}, so its clue "
            f"{clue} can no longer be met — this branch cannot work."
        )

    if tracing:
        on = [name for name, flag in (("forward checking", options.forward_check),
                                      ("propagation", options.propagate),
                                      ("white-first value order", options.white_first),
                                      ("fewest-options-first cell order", options.fewest_first))
              if flag]
        if on:
            init_explain = (
                f"Starting a backtracking search on a {n}x{n} grid with "
                f"{', '.join(on)}. "
                + ("Each line keeps the shadings that still match its clue, and a "
                   "branch dies the moment some line has none left."
                   if filtering else
                   "No pattern filtering is on, so a row or column is still only "
                   "checked once every one of its cells has been filled.")
            )
        else:
            init_explain = (
                f"Starting a plain backtracking search on a {n}x{n} grid. Cells are "
                "filled row by row, trying shaded before white, and a row or column "
                "is only checked once its last cell has been filled."
            )
        emit(
            "init",
            {"n": n, "rows": list(board.rows), "cols": list(board.cols),
             "forward_check": options.forward_check, "propagate": options.propagate,
             "white_first": options.white_first, "fewest_first": options.fewest_first},
            init_explain,
        )
        # Where every later count comes from. Without this the first thing a
        # viewer sees is "row 2 has 1 patterns left" with nothing ever having
        # been taken away -- the number is the line's STARTING size, read
        # straight off its clue. Propagation's own summary only fires when
        # propagate is on, so with it off nothing described the opening
        # position at all. Emitted for every configuration, before any of them
        # has done anything.
        tight = loose = None
        for kind, clues, domains in (("Row", board.rows, row_domains),
                                     ("Column", board.cols, col_domains)):
            for i, domain in enumerate(domains):
                entry = (len(domain), kind, i + 1, clues[i])
                if tight is None or entry[0] < tight[0]:
                    tight = entry
                if loose is None or entry[0] > loose[0]:
                    loose = entry
        total = _remaining(row_domains, col_domains)
        plural = lambda k: "shading" if k == 1 else "shadings"  # noqa: E731
        emit(
            "domains_ready",
            {"total": total, "lines": 2 * n,
             "tightest_line": tight[1].lower(), "tightest_index": tight[2],
             "tightest_clue": tight[3], "tightest_count": tight[0],
             "loosest_line": loose[1].lower(), "loosest_index": loose[2],
             "loosest_clue": loose[3], "loosest_count": loose[0]},
            f"Every line starts holding each way of shading it that matches its "
            f"clue, and those are the counts quoted from here on — nothing "
            f"has been ruled out yet. {tight[1]} {tight[2]}'s clue {tight[3]} allows "
            f"only {tight[0]} {plural(tight[0])}; {loose[1].lower()} {loose[2]}'s "
            f"clue {loose[3]} allows {loose[0]}. Across all {2 * n} lines there "
            f"are {total} to choose between, and the search narrows them down.",
        )

    presearch_forced = 0
    presearch_bad = None
    timed_out = False
    presearch_ms = 0.0
    if propagating:
        # Inside its own timeout guard: on a large board one fixpoint pass can
        # outlast a short deadline all by itself.
        _t0 = time.perf_counter()
        _forced_before = forced_total
        try:
            presearch_forced, presearch_bad = _propagate()
        except _Timeout:
            timed_out = True
            # The raise skips the assignment above, so `presearch_forced`
            # would keep its initial 0 while `forced_total` — a nonlocal the
            # fixpoint already incremented per cell — kept the real count.
            # A timed-out run then reported "91 cells settled by narrowing"
            # next to "0.0% determined before search", from the same pass.
            # The delta is what this pass actually forced, partial or not.
            presearch_forced = forced_total - _forced_before
        # Timed on both paths: a pass that ran out of time still consumed the
        # time, and reporting 0 there would flatter the configuration most
        # likely to be slow.
        presearch_ms = (time.perf_counter() - _t0) * 1000.0
    # Snapshot now: the domains keep changing once the search starts.
    remaining_after_presearch = _remaining(row_domains, col_domains)

    if propagating and tracing and n and not timed_out:
        if presearch_bad is not None:
            tail = (
                f"settled {presearch_forced} of the {n * n} cells and then ran into a "
                "contradiction between two clues, so no search is needed to rule this "
                "puzzle out."
            )
        elif presearch_forced == n * n:
            tail = (
                f"settled all {n * n} cells on its own, so there is nothing left to "
                "guess and no search runs at all."
            )
        else:
            tail = (
                f"settled {presearch_forced} of the {n * n} cells; the remaining "
                f"{n * n - presearch_forced} need a search because no single line "
                "pins them down."
            )
        emit(
            "presearch_summary",
            {"count": presearch_forced,
             "percent": 100.0 * presearch_forced / (n * n),
             "patterns_remaining": remaining_after_presearch,
             "contradiction": presearch_bad is not None},
            "Before any guessing, propagating the clues against each other " + tail,
        )

    def _search() -> bool:
        nonlocal nodes, backtracks, conflicts
        if assigned == n * n:
            return True
        r, c = _select()
        if tracing:
            if fewest_first:
                explain = (
                    f"Row {r + 1} still has {len(row_domains[r])} possible "
                    f"{'shading' if len(row_domains[r]) == 1 else 'shadings'} and "
                    f"column {c + 1} has {len(col_domains[c])}; row "
                    f"{r + 1}, column {c + 1} is the first open cell of the line "
                    "with the fewest, so deciding it rules out the most and fails "
                    "fastest if wrong."
                )
            else:
                explain = (
                    f"Next cell in row-major order is row {r + 1}, column {c + 1}; "
                    "no smarter choice is made, the search simply follows the grid order."
                )
            emit("select_cell", {"row": r + 1, "col": c + 1}, explain)
        for value in values:
            # Checked BEFORE the node is counted. Incrementing first meant the
            # raise happened after `nodes += 1` but before the value was ever
            # tried, so every timed-out run reported one node it never
            # explored. Checking at nodes % interval == 0 also fires on the
            # very first node, which is what makes an already-expired deadline
            # stop a search instead of starting one.
            if deadline is not None and nodes % clock_interval == 0:
                if time.perf_counter() >= deadline:
                    raise _Timeout
            nodes += 1
            mark = len(trail)
            if tracing:
                emit(
                    "assign",
                    {"row": r + 1, "col": c + 1, "value": value},
                    f"Try {'shading' if value else 'leaving white'} row {r + 1}, "
                    f"column {c + 1}; "
                    + ("every shading of a crossing line that disagrees is dropped "
                       "straight away."
                       if filtering else
                       "nothing rules it out yet because lines are only checked "
                       "when complete."),
                )
            bad = _assign(r, c, value)
            if bad is None and propagating:
                _, bad = _propagate()
            if bad is None:
                if _search():
                    return True
            else:
                # Counted whether or not we are tracing: the trace caps at
                # 20,000 events, so counting `conflict` events after the fact
                # silently plateaus on exactly the long runs worth measuring.
                conflicts += 1
                if tracing:
                    emit("conflict", {"row": r + 1, "col": c + 1, "value": value},
                         _conflict_explain(bad, r, c, value))
            _undo_to(mark)
            backtracks += 1
            if tracing:
                emit(
                    "backtrack",
                    {"row": r + 1, "col": c + 1, "value": value},
                    f"Undo row {r + 1}, column {c + 1} (was "
                    f"{'shaded' if value else 'white'}) because it led to a "
                    "dead end, then try the next option.",
                )
        return False

    solved = False
    if timed_out:
        pass
    elif presearch_bad is None:
        try:
            solved = _search()
        except _Timeout:
            timed_out = True
    elif tracing:
        kind, i = presearch_bad
        line = f"row {i + 1}" if kind == _ROW else f"column {i + 1}"
        clue = board.rows[i] if kind == _ROW else board.cols[i]
        emit(
            "presearch_conflict",
            {"line_kind": "row" if kind == _ROW else "col", "index": i + 1,
             "clue": clue},
            f"Propagating the clues before any guessing left no pattern at all for "
            f"{line}, so its clue {clue} cannot be met alongside the others and the "
            "puzzle has no solution.",
        )

    if tracing:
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
        elif presearch_bad is not None:
            emit(
                "exhausted",
                {"nodes": nodes, "timed_out": False},
                "Propagation alone reached a contradiction, so no search was needed "
                "to know this puzzle has no solution.",
            )
        else:
            emit(
                "exhausted",
                {"nodes": nodes, "timed_out": False},
                "Every combination was tried and each one broke a clue, so this "
                "puzzle has no solution.",
            )

    metrics = _metrics(
        start=start,
        nodes=nodes,
        backtracks=backtracks,
        forced=forced_total,
        pruned=pruned_total,
        remaining=remaining_after_presearch,
        # A 0x0 board is vacuously solved; it was not propagation that did it.
        solved_by_propagation=bool(propagating and solved and n and presearch_forced == n * n),
        percent_presearch=(100.0 * presearch_forced / (n * n)) if n else 0.0,
        conflicts=conflicts,
        presearch_ms=presearch_ms,
        setup_ms=setup_ms,
    )
    return SolveResult(
        solution=[row[:] for row in grid] if solved else None,
        metrics=metrics,
        trace=recorder.finish(),
        timed_out=timed_out,
    )
