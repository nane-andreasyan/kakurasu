import itertools

from pysat.solvers import Cadical153

from kakurasu.bdd import CNF, encode_equality


def brute_force_models(clauses, n_vars, k):
    """Every assignment of vars 1..k that extends to a model of `clauses`.

    Auxiliary variables (k+1..n_vars) are existentially quantified: an
    assignment is accepted if ANY setting of them satisfies the clauses.
    Returned as a set of k-tuples of 0/1.
    """
    accepted = set()
    with Cadical153(bootstrap_with=clauses) as s:
        for bits in itertools.product([0, 1], repeat=k):
            assumptions = [(i + 1) if b else -(i + 1) for i, b in enumerate(bits)]
            if s.solve(assumptions=assumptions):
                accepted.add(bits)
    return accepted


def test_encoding_is_exact_for_every_small_case():
    # Spec §7.1: non-negotiable. A wrong encoder yields confident wrong answers.
    for L in range(1, 6):
        weights = list(range(1, L + 1))
        for K in range(0, sum(weights) + 1):
            clauses, nv, _ = encode_equality(list(range(1, L + 1)), weights, K, L + 1)
            accepted = brute_force_models(clauses, nv - 1, L)
            expected = {a for a in itertools.product([0, 1], repeat=L)
                        if sum(w for w, b in zip(weights, a) if b) == K}
            assert accepted == expected, (L, K)


def test_unsatisfiable_target_produces_an_unsatisfiable_encoding():
    clauses, nv, _ = encode_equality([1, 2], [1, 2], 99, 3)
    with Cadical153(bootstrap_with=clauses) as s:
        assert not s.solve()


def test_zero_target_forces_all_literals_false():
    clauses, nv, _ = encode_equality([1, 2, 3], [1, 2, 3], 0, 4)
    with Cadical153(bootstrap_with=clauses) as s:
        assert s.solve() and all(v < 0 for v in s.get_model()[:3])


def test_node_count_is_reported_and_grows_with_length():
    _, _, small = encode_equality([1, 2], [1, 2], 2, 3)
    _, _, large = encode_equality(list(range(1, 11)), list(range(1, 11)), 25, 11)
    assert 0 < small < large


def test_next_var_advances_by_node_count_and_clauses_use_only_allocated_vars():
    clauses, nv, n = encode_equality([1, 2, 3, 4], [1, 2, 3, 4], 5, 5)
    assert nv == 5 + n
    assert all(1 <= abs(l) < nv for c in clauses for l in c)


def test_cnf_container_holds_clauses_and_var_count():
    cnf = CNF(clauses=[[1, -2]], n_vars=2)
    assert cnf.clauses == [[1, -2]] and cnf.n_vars == 2
