"""watchcut: exact handle and noise watch plans for recursive file watchers."""

from watchcut.patterns import RuleSet, compile_pattern
from watchcut.tree import scan_tree, TreeStats, Node
from watchcut.plan import (
    Plan,
    WatchSpec,
    frontier,
    plan_at_price,
    plan_min_noise,
    min_noise_price,
    baseline_recursive_root,
    baseline_per_directory,
    exact_pareto,
    verify_coverage,
)

__version__ = "0.1.0"

__all__ = [
    "RuleSet", "compile_pattern", "scan_tree", "TreeStats", "Node",
    "Plan", "WatchSpec", "frontier", "plan_at_price", "plan_min_noise",
    "min_noise_price", "baseline_recursive_root", "baseline_per_directory",
    "exact_pareto", "verify_coverage",
]
