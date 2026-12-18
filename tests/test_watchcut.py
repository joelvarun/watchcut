"""Correctness tests: optimality against brute force, and plan admissibility."""

import itertools
import os
import random
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from watchcut import (  # noqa: E402
    RuleSet, scan_tree, frontier, plan_at_price, plan_min_noise, exact_pareto,
    baseline_per_directory, baseline_recursive_root, verify_coverage,
)
from watchcut.plan import _materialize, _post_order  # noqa: E402
from watchcut.tree import Node  # noqa: E402

PRICES = (0.0, 0.5, 1.0, 3.0, 50.0)


def _random_tree(rng, depth=0):
    node = Node(rel="n%d" % rng.randrange(10 ** 9))
    node.local_interesting = rng.randrange(0, 3)
    node.local_noise = rng.randrange(0, 4)
    node.requires_watch = rng.random() < 0.6
    if depth < 3:
        for _ in range(rng.randrange(0, 3)):
            node.children.append(_random_tree(rng, depth + 1))
    node.sub_interesting = node.local_interesting + sum(c.sub_interesting for c in node.children)
    node.sub_noise = node.local_noise + sum(c.sub_noise for c in node.children)
    node.n_dirs = 1 + sum(c.n_dirs for c in node.children)
    return node


def _brute_force(root, price):
    """Cheapest admissible plan by enumerating all three choices per node."""
    nodes = _post_order(root)
    best = None
    for combo in itertools.product("RNS", repeat=len(nodes)):
        choice = {id(n): o for n, o in zip(nodes, combo)}
        plan = _materialize(root, choice, "brute")
        covered, total = verify_coverage(root, plan)
        if covered != total:
            continue
        cost = plan.noise + price * plan.handles
        if best is None or cost < best:
            best = cost
    return best


def test_dp_matches_brute_force():
    rng = random.Random(11)
    checked = 0
    for _ in range(80):
        root = _random_tree(rng)
        if root.n_dirs > 8:
            continue
        for price in PRICES:
            plan = plan_at_price(root, price)
            covered, total = verify_coverage(root, plan)
            assert covered == total
            dp = plan.noise + price * plan.handles
            assert abs(dp - _brute_force(root, price)) < 1e-9
            checked += 1
    assert checked > 50


def test_swept_hull_matches_exact_pareto():
    rng = random.Random(23)
    for _ in range(30):
        root = _random_tree(rng)
        if root.n_dirs > 16:
            continue
        table = exact_pareto(root)
        for plan in frontier(root):
            if plan.handles < len(table):
                assert abs(table[plan.handles] - plan.noise) < 1e-9


def test_min_noise_price_is_lexicographic():
    rng = random.Random(5)
    for _ in range(40):
        root = _random_tree(rng)
        if root.n_dirs > 14:
            continue
        best = plan_min_noise(root)
        floor = min(exact_pareto(root))
        assert abs(best.noise - floor) < 1e-9
        # No admissible plan reaches that noise with fewer handles.
        table = exact_pareto(root)
        for handles in range(best.handles):
            assert table[handles] > best.noise - 1e-9


def _build_tree(base):
    for i in range(3):
        for j in range(3):
            os.makedirs(os.path.join(base, "src", "m%d" % i, "s%d" % j))
            open(os.path.join(base, "src", "m%d" % i, "s%d" % j, "a.ts"), "w").close()
    for i in range(6):
        os.makedirs(os.path.join(base, "node_modules", "p%d" % i, "dist"))
        open(os.path.join(base, "node_modules", "p%d" % i, "dist", "i.js"), "w").close()


def test_real_tree_plans_are_admissible_and_ordered():
    base = tempfile.mkdtemp(prefix="watchcut_test_")
    _build_tree(base)
    rules = RuleSet(include=["**"], ignore=["node_modules/"])
    root, _index, stats = scan_tree(base, rules)
    assert stats.nodes == 1 + 1 + 3 + 9 + 1 + 6 + 6

    per_dir = baseline_per_directory(root, rules)
    best = plan_min_noise(root)
    rec = baseline_recursive_root(root)
    for plan in (per_dir, best, rec):
        covered, total = verify_coverage(root, plan)
        assert covered == total, plan.label

    # The optimum never pays more on either axis than the baseline it ties.
    assert best.noise <= per_dir.noise
    assert best.handles <= per_dir.handles
    assert best.noise < rec.noise
    # src is entirely wanted, so it collapses to a single recursive watch.
    assert best.recursive_watches >= 1


def test_ignored_subtree_never_needs_a_handle():
    rules = RuleSet(include=["**"], ignore=["node_modules/"])
    assert rules.may_contain_wanted("node_modules") is False
    assert rules.may_contain_wanted("node_modules/vite") is False
    assert rules.may_contain_wanted("src/deep/nested") is True
