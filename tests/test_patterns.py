from kakurasu.board import max_clue
from kakurasu.patterns import count_patterns, patterns_for


def test_spec_example_four_wide_clue_five():
    # Appendix A: on a 4-wide line, 5 = 1+4 or 2+3 -> exactly 2 patterns
    pats = patterns_for(4, 5)
    assert len(pats) == 2
    assert {0b1001, 0b0110} == set(pats)   # {1,4} and {2,3}


def test_zero_clue_has_exactly_one_empty_pattern():
    assert patterns_for(6, 0) == (0,)


def test_unreachable_clue_is_empty_not_an_error():
    assert patterns_for(4, 11) == ()      # max is 10
    assert patterns_for(4, -1) == ()


def test_enumeration_matches_dp_count_for_every_clue_up_to_twelve():
    for L in range(1, 13):
        for K in range(0, max_clue(L) + 1):
            assert len(patterns_for(L, K)) == count_patterns(L, K)


def test_patterns_sum_to_clue_and_are_distinct():
    for L in (1, 5, 9):
        for K in range(0, max_clue(L) + 1):
            pats = patterns_for(L, K)
            assert len(set(pats)) == len(pats)
            for m in pats:
                assert 0 <= m < (1 << L)
                assert sum(i + 1 for i in range(L) if m >> i & 1) == K


def test_worst_case_fifteen_is_tractable():
    assert len(patterns_for(15, 60)) < 2000
