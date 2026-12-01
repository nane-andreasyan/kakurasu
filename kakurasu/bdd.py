"""BDD encoding of a weighted-sum equality into CNF.

Implements the BDD route of Een & Sorensson (2006), "Translating
pseudo-Boolean constraints into SAT". To encode  sum(w_i * l_i) == total
we build a BDD over partial sums, left to right. A node is the state
(index, partial_sum): "literals 0..index-1 are decided and their weights
sum to partial_sum". States are memoized by that key, so different paths
reaching the same state share one node (this is what makes it a BDD and
not a tree).

Terminals: reaching index == len(lits) with partial_sum == total is TRUE;
any state that overshot (partial_sum > total) or can no longer reach the
total (partial_sum + remaining weights < total) is FALSE and pruned.

Each surviving node gets one fresh auxiliary variable x. With literal l,
true-child t (l shaded) and false-child f (l unshaded):
    x -> (l -> t)     i.e. (-x, -l, t)
    x -> (-l -> f)    i.e. (-x,  l, f)
A FALSE child turns its clause into (-x, -l) / (-x, l); a TRUE child
makes the clause trivially satisfied and it is omitted. The root is
asserted. The implications are one-directional, which is enough: any
assignment of the literals with the right sum extends to a model (set x
true exactly on the nodes along its path), and any model's true
auxiliaries form a path to the TRUE terminal.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CNF:
    clauses: list[list[int]] = field(default_factory=list)
    n_vars: int = 0


def encode_equality(
    lits: list[int], weights: list[int], total: int, next_var: int
) -> tuple[list[list[int]], int, int]:
    """CNF for sum(weights[i] * lits[i]) == total.

    Auxiliary variables are allocated from `next_var` upward. Returns
    (clauses, new_next_var, n_bdd_nodes); new_next_var is the first unused
    variable, so callers can chain calls without collisions.
    """
    if len(lits) != len(weights):
        raise ValueError("lits and weights must have the same length")
    n = len(lits)
    # remaining[i] = sum of weights[i:], used for the unreachable-target prune.
    remaining = [0] * (n + 1)
    for i in range(n - 1, -1, -1):
        remaining[i] = remaining[i + 1] + weights[i]

    clauses: list[list[int]] = []
    node_var: dict[tuple[int, int], int] = {}
    var = next_var

    TRUE, FALSE = True, False

    def build(i: int, s: int):
        """Aux variable for state (i, s), or TRUE/FALSE for a terminal."""
        nonlocal var
        if s > total or s + remaining[i] < total:
            return FALSE
        if i == n:
            return TRUE  # here s == total: the two prunes above rule out the rest
        key = (i, s)
        if key in node_var:
            return node_var[key]
        x = var
        var += 1
        node_var[key] = x
        t = build(i + 1, s + weights[i])
        f = build(i + 1, s)
        lit = lits[i]
        if t is FALSE:
            clauses.append([-x, -lit])
        elif t is not TRUE:
            clauses.append([-x, -lit, t])
        if f is FALSE:
            clauses.append([-x, lit])
        elif f is not TRUE:
            clauses.append([-x, lit, f])
        return x

    root = build(0, 0)
    if root is TRUE:
        pass  # empty line with total 0: nothing to constrain
    elif root is FALSE:
        # Unreachable target: emit an explicit contradiction on a fresh variable.
        clauses.append([var])
        clauses.append([-var])
        var += 1
    else:
        clauses.append([root])
    return clauses, var, len(node_var)
