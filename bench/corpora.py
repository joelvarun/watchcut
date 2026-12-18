"""The real directory trees and the real watcher configs used to measure.

Ignore rules are the published defaults of the watchers themselves, not rules
invented to flatter the planner:

  chokidar/vite   the ignore list vite sets for its dev server watcher, which
                  webpack-dev-server, nodemon and tailwind inherit through
                  chokidar
  watchfiles      the DefaultFilter ignore set shipped by watchfiles, which is
                  what uvicorn --reload and the Django autoreloader use
"""

import os

VITE_IGNORE = [
    "node_modules/", ".git/", "dist/", "build/", ".next/", ".expo/",
    ".metro-cache/", "coverage/", "**/*.log",
]

WATCHFILES_IGNORE = [
    "__pycache__/", ".git/", ".hg/", ".svn/", ".tox/", ".venv/", "venv/",
    "site-packages/", ".idea/", "node_modules/", ".mypy_cache/",
    ".pytest_cache/", ".hypothesis/", "**/*.pyc", "**/*.pyo", "**/*.pyd",
    "**/.DS_Store", "**/*.egg-info",
]

TREES = [
    ("Aircraft-Atlas", r"D:\Aircraft-Atlas", "vite / React", VITE_IGNORE),
    ("antigravity-app1", r"D:\antigravity\app1", "Next.js", VITE_IGNORE),
    ("halo-veylite", r"D:\brake new\halo-veylite\frontend", "Expo / React Native", VITE_IGNORE),
    ("sizepin", r"D:\github_auto\sizepin", "Python / venv", WATCHFILES_IGNORE),
    ("claude-home", r"C:\Users\JO\.claude", "agent config tree",
     WATCHFILES_IGNORE + ["**/*.jsonl", "**/*.log"]),
]

LIVE_TREE = "Aircraft-Atlas"


def available():
    return [t for t in TREES if os.path.isdir(t[1])]
