"""Glob matching for watch include/ignore rules.

Supports the gitignore-style subset that real watcher configs use:

    node_modules/        directory anywhere, with everything under it
    **/node_modules/**   same thing written out
    *.log                extension match at any depth
    /dist                anchored at the tree root
    src/**/*.test.ts     anchored path with a segment wildcard

Paths handed to the matcher are tree-relative and always use forward
slashes, so no platform separator handling leaks into the regexes. Matching
is done against the path with a leading slash prepended, which is what makes
"**" composable: it stands for zero or more whole segments, each of which
carries its own separator.

A trailing slash is accepted and ignored. The matcher sees paths, not stat
results, so it cannot distinguish a directory named `build` from a file of
the same name, and treats `build/` and `build` alike.
"""

import re

__all__ = ["compile_pattern", "RuleSet"]


def _segment_regex(seg: str) -> str:
    out = []
    for ch in seg:
        if ch == "*":
            out.append("[^/]*")
        elif ch == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(ch))
    return "".join(out)


def compile_pattern(pattern: str) -> "re.Pattern":
    """Translate one pattern into a regex over slash-prefixed paths."""
    pat = pattern.strip()
    anchored = pat.startswith("/")
    body = pat.strip("/")
    if not body:
        raise ValueError("empty pattern: " + repr(pattern))
    segs = body.split("/")
    # An unanchored pattern with no internal separator matches at any depth.
    if not anchored and len(segs) == 1:
        segs = ["**"] + segs
    parts = []
    for seg in segs:
        if seg == "**":
            parts.append("(?:/[^/]+)*")
        else:
            parts.append("/" + _segment_regex(seg))
    # Anything below a match is also a match: ignoring a directory ignores
    # its whole subtree.
    return re.compile("^" + "".join(parts) + "(?:/.*)?$")


class RuleSet:
    """An include/ignore rule set evaluated per tree-relative path.

    Ignore wins over include, matching how every watcher config resolves the
    two. `include` defaults to everything, which is the common case: the
    interesting set is defined by subtraction.
    """

    def __init__(self, include=("**",), ignore=()):
        self.include_src = tuple(include)
        self.ignore_src = tuple(ignore)
        self._include = [compile_pattern(p) for p in include]
        self._ignore = [compile_pattern(p) for p in ignore]

    def ignored(self, rel: str) -> bool:
        path = "/" + rel
        return any(r.match(path) for r in self._ignore)

    def interesting(self, rel: str) -> bool:
        """True when a change to this path should reach the application."""
        path = "/" + rel
        if any(r.match(path) for r in self._ignore):
            return False
        return any(r.match(path) for r in self._include)

    # A watcher must cover a directory that is merely capable of holding a
    # wanted entry, not only one that holds a wanted entry right now: a file
    # created later in a skipped directory would never be reported. The probe
    # name stands in for an arbitrary future file name, and literal include
    # patterns contribute their own final segment because a wildcard probe
    # cannot speak for them.
    _PROBE = "__watchcut_probe__"

    def _candidate_names(self):
        names = [self._PROBE]
        for pattern in self.include_src:
            last = pattern.strip().strip("/").split("/")[-1]
            if last and "*" not in last and "?" not in last:
                names.append(last)
        return names

    def may_contain_wanted(self, rel: str) -> bool:
        """True when some entry placed directly in `rel` would be wanted."""
        if rel and self.ignored(rel):
            return False
        base = (rel + "/") if rel else ""
        return any(self.interesting(base + n) for n in self._candidate_names())
