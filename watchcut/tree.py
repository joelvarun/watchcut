"""Directory tree scan with per-node interesting/noise accounting.

A watch plan is chosen over the real tree, so the planner needs, for every
directory: how many entries directly inside it would produce an event the
application cares about, and how many would produce an event it must throw
away. Both counts are also accumulated over each subtree, which is what a
recursive watch on that directory would deliver.
"""

import os
from dataclasses import dataclass, field


@dataclass
class Node:
    rel: str                      # tree-relative posix path ("" for the root)
    children: list = field(default_factory=list)
    local_interesting: int = 0    # wanted entries directly in this directory
    local_noise: int = 0          # unwanted entries directly in this directory
    sub_interesting: int = 0      # wanted entries anywhere in the subtree
    sub_noise: int = 0            # unwanted entries anywhere in the subtree
    n_dirs: int = 1               # directories in the subtree, including self
    requires_watch: bool = False  # a future entry here would be wanted


@dataclass
class TreeStats:
    root: str
    nodes: int
    files: int
    interesting_files: int
    scan_seconds: float


def _join(rel: str, name: str) -> str:
    return name if not rel else rel + "/" + name


def scan_tree(root: str, rules):
    """Walk `root` and return (root_node, index, stats).

    `index` maps relative path to Node. Every directory is visited, including
    ignored ones: a recursive watch placed above them still pays for their
    events, so the planner needs their entry counts to price that choice.
    """
    import time

    t0 = time.perf_counter()
    root = os.path.abspath(root)
    index = {}
    total_files = 0
    total_interesting = 0

    def visit(abs_path: str, rel: str) -> Node:
        nonlocal total_files, total_interesting
        node = Node(rel=rel)
        node.requires_watch = rules.may_contain_wanted(rel)
        index[rel] = node
        try:
            entries = list(os.scandir(abs_path))
        except OSError:
            entries = []
        for entry in entries:
            child_rel = _join(rel, entry.name)
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                is_dir = False
            if is_dir:
                child = visit(entry.path, child_rel)
                node.children.append(child)
                node.sub_interesting += child.sub_interesting
                node.sub_noise += child.sub_noise
                node.n_dirs += child.n_dirs
                # Creating or removing the directory itself is an event in
                # the parent, classified the same way a file would be.
                if rules.interesting(child_rel):
                    node.local_interesting += 1
                else:
                    node.local_noise += 1
            else:
                total_files += 1
                if rules.interesting(child_rel):
                    node.local_interesting += 1
                    total_interesting += 1
                else:
                    node.local_noise += 1
        node.sub_interesting += node.local_interesting
        node.sub_noise += node.local_noise
        return node

    root_node = visit(root, "")
    stats = TreeStats(
        root=root,
        nodes=len(index),
        files=total_files,
        interesting_files=total_interesting,
        scan_seconds=time.perf_counter() - t0,
    )
    return root_node, index, stats
