r"""Plan a real directory tree and print the handle/noise frontier.

    python examples/plan_tree.py D:\my-project
    python examples/plan_tree.py . --ignore node_modules/ .git/ dist/
    python examples/plan_tree.py . --emit-plan
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from watchcut import (  # noqa: E402
    RuleSet, scan_tree, frontier, plan_min_noise,
    baseline_per_directory, baseline_recursive_root, verify_coverage,
)

DEFAULT_IGNORE = ["node_modules/", ".git/", "dist/", "build/", ".next/",
                  "__pycache__/", "**/*.pyc", "**/*.log", ".venv/", "coverage/"]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Exact watch plans for a directory tree.")
    ap.add_argument("root")
    ap.add_argument("--include", nargs="*", default=["**"])
    ap.add_argument("--ignore", nargs="*", default=DEFAULT_IGNORE)
    ap.add_argument("--emit-plan", action="store_true",
                    help="print the chosen watches instead of only the summary")
    args = ap.parse_args(argv)

    rules = RuleSet(include=args.include, ignore=args.ignore)
    root, _index, stats = scan_tree(args.root, rules)
    print("tree   %s" % os.path.abspath(args.root))
    print("scan   %d directories, %d files, %d wanted, %.2f s"
          % (stats.nodes, stats.files, stats.interesting_files, stats.scan_seconds))
    print()
    print("%-22s %9s %9s %11s" % ("plan", "handles", "exposed", "coverage"))
    plans = [baseline_recursive_root(root),
             baseline_per_directory(root, rules),
             plan_min_noise(root)]
    for plan in plans:
        covered, total = verify_coverage(root, plan)
        print("%-22s %9d %9d %11s"
              % (plan.label, plan.handles, plan.noise, "%d/%d" % (covered, total)))

    best, per_dir, rec = plans[2], plans[1], plans[0]
    print()
    if best.handles:
        print("watchcut needs %.1fx fewer handles than a watch per directory,"
              % (per_dir.handles / best.handles))
        print("and exposes %d paths where one recursive root watch exposes %d."
              % (best.noise, rec.noise))

    hull = frontier(root)
    print()
    print("frontier (%d hull vertices)" % len(hull))
    print("%9s %9s" % ("handles", "exposed"))
    for plan in hull:
        print("%9d %9d" % (plan.handles, plan.noise))

    if args.emit_plan:
        print()
        print("watches (%d):" % best.handles)
        for spec in sorted(best.watches, key=lambda w: w.rel):
            print("  %-9s %s" % ("recursive" if spec.recursive else "flat",
                                 spec.rel or "."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
