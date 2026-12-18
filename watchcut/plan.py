"""Exact watch plans over a scanned directory tree.

A watcher may place, on any directory, either a recursive watch (which
delivers every event in the subtree, wanted or not) or a non-recursive watch
(which delivers only that directory immediate entries). Every wanted entry
must be covered by one of them. Two costs matter and they pull apart:

    handles  one kernel handle plus one buffer per watch
    noise    unwanted events delivered, each paid for in a copy, a path
             normalization and a glob test, and each filling the buffer
             that an overflow would turn into a full rescan

Minimizing `noise + price * handles` over a tree is a three-option dynamic
program solved in one post-order pass. Sweeping the price by the
Eisner-Severance rule enumerates every vertex of the lower convex hull of
the (handles, noise) frontier in a finite number of solves, with no search
over price values. `exact_pareto` computes the complete frontier, convex
vertices and all, and exists to confirm the swept hull is tight.
"""

from dataclasses import dataclass

RECURSIVE, NONRECURSIVE, SKIP = "R", "N", "S"


def _skippable(node):
    """A directory may go unwatched only when nothing wanted can appear in it.

    Holding no wanted entry today is not enough. A file created later in an
    unwatched directory would never be reported, so a directory the rules
    allow a wanted entry into must be covered either by its own handle or by
    a recursive watch above it.
    """
    return not node.requires_watch and node.local_interesting == 0


@dataclass(frozen=True)
class WatchSpec:
    rel: str
    recursive: bool


@dataclass
class Plan:
    label: str
    watches: list
    handles: int
    noise: int

    @property
    def recursive_watches(self):
        return sum(1 for w in self.watches if w.recursive)


def _post_order(root):
    """Iterative post-order, so tree depth never touches the recursion limit."""
    order, stack = [], [root]
    while stack:
        node = stack.pop()
        order.append(node)
        stack.extend(node.children)
    order.reverse()
    return order


def _materialize(root, choice, label):
    watches, handles, noise = [], 0, 0
    stack = [root]
    while stack:
        node = stack.pop()
        opt = choice[id(node)]
        if opt == RECURSIVE:
            watches.append(WatchSpec(node.rel, True))
            handles += 1
            noise += node.sub_noise
            continue
        if opt == NONRECURSIVE:
            watches.append(WatchSpec(node.rel, False))
            handles += 1
            noise += node.local_noise
        stack.extend(node.children)
    return Plan(label, watches, handles, noise)


def plan_at_price(root, price):
    """Minimize noise + price * handles over the tree. Returns a Plan."""
    choice, cost = {}, {}
    for node in _post_order(root):
        kids = sum(cost[id(c)] for c in node.children)
        best_opt, best_cost = RECURSIVE, price + node.sub_noise
        cand = price + node.local_noise + kids
        if cand < best_cost:
            best_opt, best_cost = NONRECURSIVE, cand
        if _skippable(node) and kids < best_cost:
            best_opt, best_cost = SKIP, kids
        choice[id(node)] = best_opt
        cost[id(node)] = best_cost
    return _materialize(root, choice, "price=%g" % price)


def min_noise_price(root):
    """A handle price low enough to make the objective lexicographic.

    A plan never uses more handles than the tree has directories, so pricing
    a handle below 1 / (directories + 1) keeps the whole handle term under
    one unit of noise. Noise is an integer count, so no amount of handle
    saving can buy even a single extra unwanted event: minimizing
    `noise + price * handles` at this price minimizes noise first and
    handles second, exactly.
    """
    return 1.0 / (root.n_dirs + 1.0)


def plan_min_noise(root):
    """Fewest handles among the plans that deliver the least possible noise.

    Some noise is unavoidable: a directory holding both wanted and ignored
    entries must be watched, and its ignored entries then generate events no
    matter how the rest of the tree is covered. This is the cheapest plan
    that pays only that unavoidable cost.
    """
    plan = plan_at_price(root, min_noise_price(root))
    plan.label = "watchcut optimum"
    return plan


def baseline_recursive_root(root):
    """One recursive watch on the tree root, then filter in user space.

    What a watcher built on a single recursive primitive does: fs.watch with
    recursive true on Node, Deno.watchFs, the esbuild and bun watch modes.
    """
    return Plan("recursive root", [WatchSpec(root.rel, True)], 1, root.sub_noise)


def baseline_per_directory(root, rules):
    """A non-recursive watch on every directory the rules do not ignore.

    What chokidar does on Windows, and so what vite, webpack-dev-server,
    nodemon and tailwind do through it: walk the tree, skip ignored
    directories, give each surviving directory its own handle.
    """
    watches, noise = [], 0
    stack = [root]
    while stack:
        node = stack.pop()
        if node.rel and rules.ignored(node.rel):
            continue
        watches.append(WatchSpec(node.rel, False))
        noise += node.local_noise
        stack.extend(node.children)
    return Plan("per directory", watches, len(watches), noise)


def frontier(root, max_price=None):
    """Every vertex of the lower convex hull of the (handles, noise) frontier.

    Eisner-Severance: the price at which two known hull points tie is the only
    price that can expose a vertex between them. Solve there; if the answer
    falls below the chord it is a new vertex, and both halves recurse.
    """
    if max_price is None:
        max_price = max(1, root.sub_noise) * 2 + 2
    lo = plan_at_price(root, 0.0)
    hi = plan_at_price(root, float(max_price))
    vertices = {}

    def record(p):
        k = p.handles
        if k not in vertices or p.noise < vertices[k].noise:
            vertices[k] = p

    record(lo)
    record(hi)

    def recurse(p1, p2):
        # p1 has more handles and less noise than p2.
        dh, dn = p1.handles - p2.handles, p2.noise - p1.noise
        if dh <= 0 or dn <= 0:
            return
        mid = plan_at_price(root, dn / dh)
        if mid.noise * dh + mid.handles * dn < p1.noise * dh + p1.handles * dn:
            record(mid)
            recurse(p1, mid)
            recurse(mid, p2)

    recurse(lo, hi)
    return sorted(vertices.values(), key=lambda p: p.handles)


def exact_pareto(root, handle_cap=None):
    """Complete handles -> minimum noise frontier by tree knapsack.

    Far more work than the price sweep and used only to check it: this one
    also finds frontier points that sit above their own chord and so are
    invisible to every price.
    """
    cap = handle_cap or root.n_dirs
    INF = float("inf")
    table = {}
    for node in _post_order(root):
        kids = [0.0] + [INF] * cap
        for child in node.children:
            ct = table.pop(id(child))
            merged = [INF] * (cap + 1)
            for h1, n1 in enumerate(kids):
                if n1 == INF:
                    continue
                for h2, n2 in enumerate(ct):
                    if h1 + h2 > cap:
                        break
                    if n2 != INF and n1 + n2 < merged[h1 + h2]:
                        merged[h1 + h2] = n1 + n2
            kids = merged
        own = [INF] * (cap + 1)
        own[1] = float(node.sub_noise)
        for h, n in enumerate(kids):
            if n == INF:
                continue
            if h + 1 <= cap and n + node.local_noise < own[h + 1]:
                own[h + 1] = n + node.local_noise
            if _skippable(node) and n < own[h]:
                own[h] = n
        for h in range(1, cap + 1):
            own[h] = min(own[h], own[h - 1])
        table[id(node)] = own
    return table[id(root)]


def verify_coverage(root, plan):
    """Wanted entries the plan delivers, against the tree total.

    A plan is only admissible when these are equal. Every plan this module
    produces is checked against it in the test suite and the benchmark.
    """
    covered = total = 0
    by_rel = {w.rel: w for w in plan.watches}
    stack = [(root, False)]
    while stack:
        node, inherited = stack.pop()
        need = node.local_interesting + (1 if node.requires_watch else 0)
        total += need
        spec = by_rel.get(node.rel)
        here = inherited or (spec is not None and spec.recursive)
        if here or spec is not None:
            covered += need
        for child in node.children:
            stack.append((child, here))
    return covered, total
