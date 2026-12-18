"""Measure every plan on every corpus tree and write bench/results.json.

Three things happen here and all three end up in the results file:

  1. the static account: handles and exposed paths for each plan, with a
     coverage assertion that no plan drops a wanted event
  2. the frontier: every vertex of the handle/noise hull, cross-checked
     against the exact tree knapsack wherever that is affordable
  3. the live account: the chosen plans run against real
     ReadDirectoryChangesW handles over a structural clone of one tree, so
     the delivered event counts are measured rather than predicted
"""

import json
import os
import pathlib
import shutil
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bench.corpora import available, LIVE_TREE  # noqa: E402
from watchcut import (  # noqa: E402
    RuleSet, scan_tree, frontier, plan_min_noise, exact_pareto,
    baseline_recursive_root, baseline_per_directory, verify_coverage,
)

EXACT_CHECK_MAX_DIRS = 1200


def _plan_row(root, plan):
    covered, total = verify_coverage(root, plan)
    if covered != total:
        raise AssertionError(
            "plan %r drops wanted events: %d of %d" % (plan.label, covered, total))
    return {
        "label": plan.label,
        "handles": plan.handles,
        "exposed": plan.noise,
        "recursive_watches": plan.recursive_watches,
        "coverage": "%d/%d" % (covered, total),
    }


def measure_tree(name, path, kind, ignore):
    rules = RuleSet(include=["**"], ignore=ignore)
    root, _index, stats = scan_tree(path, rules)
    rows = {}
    for plan in (baseline_recursive_root(root),
                 baseline_per_directory(root, rules),
                 plan_min_noise(root)):
        rows[plan.label] = _plan_row(root, plan)

    t0 = time.perf_counter()
    hull = frontier(root)
    hull_seconds = time.perf_counter() - t0

    exact_ok = None
    if stats.nodes <= EXACT_CHECK_MAX_DIRS:
        table = exact_pareto(root)
        exact_ok = all(abs(table[p.handles] - p.noise) < 1e-9
                       for p in hull if p.handles < len(table))

    return {
        "name": name,
        "path": path,
        "kind": kind,
        "ignore": list(ignore),
        "dirs": stats.nodes,
        "files": stats.files,
        "wanted_files": stats.interesting_files,
        "scan_seconds": round(stats.scan_seconds, 3),
        "plans": rows,
        "hull": [{"handles": p.handles, "exposed": p.noise} for p in hull],
        "hull_seconds": round(hull_seconds, 3),
        "hull_matches_exact_pareto": exact_ok,
    }


def clone_structure(src, dst):
    """Copy a tree shape, directories only, into a scratch location.

    The live measurement must not write into the real project trees, and the
    event accounting only depends on tree shape, so the clone carries no file
    contents at all.
    """
    made = 0
    src = os.path.abspath(src)
    for dirpath, _dirnames, _files in os.walk(src):
        rel = os.path.relpath(dirpath, src)
        target = dst if rel == "." else os.path.join(dst, rel)
        os.makedirs(target, exist_ok=True)
        made += 1
    return made


def live_measure(entry, buffer_bytes=65536, settle=1.5):
    """Run each plan for real and count the events Windows delivers.

    The workload touches one file in every directory of the clone. That is
    parameter free: it assumes nothing about which parts of a tree a developer
    edits, and every plan sees the identical sequence of filesystem changes.
    """
    from watchcut.win_watch import PlanRunner

    rules = RuleSet(include=["**"], ignore=entry["ignore"])
    scratch = tempfile.mkdtemp(prefix="watchcut_live_")
    results = {}
    try:
        clone_structure(entry["path"], scratch)
        root, _index, stats = scan_tree(scratch, rules)
        dirs = []
        stack = [root]
        while stack:
            node = stack.pop()
            dirs.append(node.rel)
            stack.extend(node.children)

        def workload():
            time.sleep(0.4)
            for i, rel in enumerate(dirs):
                parts = [scratch] + (rel.split("/") if rel else [])
                try:
                    pathlib.Path(*parts, "probe.ts").write_text("x", encoding="utf-8")
                except OSError:
                    continue
                if i % 64 == 63:
                    time.sleep(0.01)

        def cleanup():
            for p in pathlib.Path(scratch).rglob("probe.ts"):
                try:
                    p.unlink()
                except OSError:
                    pass

        plans = [baseline_recursive_root(root),
                 baseline_per_directory(root, rules),
                 plan_min_noise(root)]
        for plan in plans:
            cleanup()
            time.sleep(0.5)
            with PlanRunner(scratch, plan, rules, buffer_bytes=buffer_bytes) as runner:
                thread = threading.Thread(target=workload)
                thread.start()
                thread.join()
                runner.drain(settle)
                results[plan.label] = {
                    "handles": plan.handles,
                    "open_failures": runner.open_failures,
                    "delivered": runner.delivered,
                    "wanted": runner.wanted,
                    "wasted": runner.wasted,
                    "overflows": runner.overflows,
                }
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return {
        "tree": entry["name"],
        "clone_dirs": stats.nodes,
        "touched_files": len(dirs),
        "buffer_bytes": buffer_bytes,
        "per_plan": results,
    }


def main():
    trees = available()
    if not trees:
        raise SystemExit("no corpus tree found on this machine; edit bench/corpora.py")
    out = {"trees": [], "live": None}
    for name, path, kind, ignore in trees:
        print("scanning %s ..." % name, flush=True)
        entry = measure_tree(name, path, kind, ignore)
        out["trees"].append(entry)
        plans = entry["plans"]
        print("  dirs=%d wanted=%d | per-directory %d handles / %d exposed"
              " | watchcut %d handles / %d exposed | hull %d vertices%s"
              % (entry["dirs"], entry["wanted_files"],
                 plans["per directory"]["handles"], plans["per directory"]["exposed"],
                 plans["watchcut optimum"]["handles"], plans["watchcut optimum"]["exposed"],
                 len(entry["hull"]),
                 "" if entry["hull_matches_exact_pareto"] is None
                 else " (exact-pareto check %s)"
                 % ("passed" if entry["hull_matches_exact_pareto"] else "FAILED")),
              flush=True)

    if os.name == "nt":
        target = next((e for e in out["trees"] if e["name"] == LIVE_TREE), out["trees"][0])
        print("live run on %s ..." % target["name"], flush=True)
        out["live"] = live_measure(target)
        for label, row in out["live"]["per_plan"].items():
            print("  %-18s handles=%5d delivered=%6d wasted=%6d overflows=%d"
                  % (label, row["handles"], row["delivered"], row["wasted"],
                     row["overflows"]), flush=True)

    dest = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results.json")
    with open(dest, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2)
    print("wrote %s" % dest)


if __name__ == "__main__":
    main()
