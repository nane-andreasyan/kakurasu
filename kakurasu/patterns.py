"""Line-pattern enumeration.

A pattern for a line of length L and clue K is a subset of {1..L} summing to K.
It is encoded as an L-bit mask: bit i-1 set means position i (1-indexed) is shaded.
"""

from __future__ import annotations

from functools import lru_cache


@lru_cache(maxsize=None)
def patterns_for(length: int, clue: int) -> tuple[int, ...]:
    """All bitmasks of a `length`-wide line whose shaded positions sum to `clue`.

    Unreachable clues (negative or above the line maximum) yield an empty tuple.
    Results are cached because the solver asks for the same (length, clue) often.
    """
    if length < 0 or clue < 0 or clue > length * (length + 1) // 2:
        return ()
    # partial[s] = masks over positions 1..p whose shaded positions sum to s.
    # Only sums <= clue are kept, so no 2**length scan happens.
    partial: dict[int, list[int]] = {0: [0]}
    for pos in range(1, length + 1):
        bit = 1 << (pos - 1)
        nxt = {s: list(ms) for s, ms in partial.items()}
        for s, ms in partial.items():
            t = s + pos
            if t <= clue:
                nxt.setdefault(t, []).extend(m | bit for m in ms)
        partial = nxt
    return tuple(sorted(partial.get(clue, ())))


def count_patterns(length: int, clue: int) -> int:
    """Number of subsets of {1..length} summing to `clue`.

    Independent subset-sum counting DP; deliberately does not use patterns_for,
    so it can serve as a test oracle for it.
    """
    if length < 0 or clue < 0:
        return 0
    ways = [0] * (clue + 1)
    ways[0] = 1
    for pos in range(1, length + 1):
        for s in range(clue, pos - 1, -1):
            ways[s] += ways[s - pos]
    return ways[clue]
