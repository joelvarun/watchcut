# watchcut

Exact minimum-handle watch plans for file watchers: the same events delivered, with up to 30x fewer open directory handles.

## The problem

A file watcher has exactly two primitives to work with, and on a real project tree both of them are wrong.

The first is one recursive watch on the project root. That costs a single handle and delivers every change under it, including every write inside `node_modules`, `.git`, `__pycache__` and `dist`. The watcher throws most of them away in user space, after the kernel has already copied each one into a buffer and the process has already normalized and glob-tested each path. On the React Native tree measured below, that is 71,212 paths capable of producing an event the application will discard, against 6,976 it actually wants.

The second is a non-recursive watch on every directory the ignore rules do not exclude. Nothing is wasted, but the handle count becomes a property of the tree rather than of the thing being watched. On an agent configuration tree of 4,179 directories, that is 3,295 open directory handles, each with its own kernel buffer, for a watcher that cares about source files.

Watchers pick one of the two and live with it. chokidar 3.6.0, which vite, webpack-dev-server, nodemon and tailwind all watch through, takes the second: `lib/nodefs-handler.js:119` calls `fs.watch(path, options, handleEvent)` and the string `recursive` appears nowhere in its watch setup. Watchers built on a single recursive primitive take the first.

Neither is necessary. The choice is not global, it is per directory, and the best assignment over a whole tree is computable exactly.

## What it does

watchcut walks a tree once, counts per directory how many entries are wanted and how many would be discarded, and then solves for the assignment of watches that minimizes

    noise + price * handles

over the tree. Every directory gets one of three decisions: a recursive watch covering its whole subtree, a flat watch covering only its immediate entries, or no watch at all. A subtree with nothing ignored inside it collapses into one recursive watch; a subtree that is entirely ignored disappears; the mixed ones, which is where real trees spend their directories, are where the solver earns its keep.

That is a three-option dynamic program over the tree, solved in one post-order pass. Sweeping the price by the Eisner-Severance rule enumerates every vertex of the handle/noise frontier in a finite number of solves, with no search over price values and no guessing at a weighting. Setting the price below `1 / (directories + 1)` makes the objective exactly lexicographic, because no plan uses more handles than the tree has directories, so the handle term can never outweigh a single unit of noise: the result is the fewest handles among all plans that deliver the least noise possible.

The package also runs the plan. `PlanRunner` opens one real `ReadDirectoryChangesW` handle per watch, binds them all to a single completion port, and counts what Windows actually delivers, so the planner output is checked against measurement rather than trusted.

## Why it is interesting

Watch planning has had no optimality notion at all. Watchers ship a strategy, not a solution, and the strategy is chosen once for all trees. Three things fall out of treating it as an optimization instead:

- **The per-directory strategy is dominated outright.** On all five trees measured, the exact plan is exposed to exactly the same number of paths as a watch per directory, and uses between 1.3x and 28.2x fewer handles to do it. That is not a tradeoff: the noise column is identical and the handle column is strictly smaller. Against a single recursive root watch the comparison is a tradeoff, and the frontier prices it: on the React Native tree, 8 extra handles remove 78,263 exposed paths.
- **The correct coverage rule is about capability, not contents.** A plan that watches only directories currently holding wanted files is wrong: a file created later in a skipped directory is never reported. watchcut requires coverage of every directory the rules would allow a wanted entry into. This was not a design decision made up front; the live run caught the snapshot version silently dropping 6 events, which is exactly the class of bug that makes a dev server miss a new file.
- **Some noise is irreducible and the solver says how much.** A directory holding both wanted and ignored entries must be watched, and its ignored entries then generate events no matter what the rest of the plan does. The frontier bottoms out at that floor, so the number it reports is a property of the tree and the rules, not of the watcher.

The dynamic program is verified against brute-force enumeration of all three choices at every node, and the swept hull is verified against a full tree-knapsack Pareto computation, which also finds frontier points no price can expose.

## Architecture

FigJam board: https://www.figma.com/board/iMgtCnojU6jwuY6UjwW1a9

The diagram shows one scan of the tree feeding per-directory counts into the dynamic program, the three solvers that read it (the lexicographic plan, the price sweep, and the knapsack that checks the sweep), and the resulting plan running on real completion-port handles alongside the two baselines it is measured against.

```mermaid
graph TD
  A["directory d, not covered from above"] --> R["recursive watch: 1 handle, all subtree noise"]
  A --> N["flat watch: 1 handle, local noise, children decide"]
  A --> S["skip: 0 handles, children decide"]
  S --> G{"can a wanted entry ever appear in d?"}
  G -->|"yes"| X["not admissible"]
  G -->|"no"| Y["admissible"]
```

## Results

![Before vs After](docs/before_after.png)

Three panels, all from `bench/run_bench.py` on five real trees on one Windows machine. The ignore rules are the published defaults of the watchers themselves (the vite dev server ignore list for the JavaScript trees, the watchfiles `DefaultFilter` set that uvicorn and the Django autoreloader use for the Python trees), not rules chosen to flatter the planner.

**Left: watch handles, at identical event delivery.** The baseline is a non-recursive watch on every directory the rules do not ignore. watchcut covers the same directories with recursive watches wherever a subtree is entirely wanted. On the agent configuration tree this is 3,295 handles down to 117, a factor of 28.2, with the exposed-path count unchanged at 134. On the React Native tree it is 62 down to 9. Both plans pass the same coverage assertion: every wanted entry is delivered.

**Middle: paths exposed to wasted events.** The baseline is one recursive watch on the root, the other standard choice. On the React Native tree that watch is exposed to 78,266 paths whose changes the application will discard; the watchcut plan is exposed to 3, for 9 handles instead of 1. The residual 3 is the irreducible floor for this tree and these rules: three directories hold both wanted and ignored entries, so any admissible plan pays for them. The per-directory baseline reaches the same floor, which is why the left panel is a pure handle saving rather than a tradeoff.

**Right: events Windows actually delivered.** This is a live run, not a model. The directory shape of the `Aircraft-Atlas` tree is cloned into a scratch location, each plan is executed with real `ReadDirectoryChangesW` handles on a completion port, and the identical workload (one file created in every one of the 920 directories) runs against each. The recursive root watch received 1,840 events of which 1,790 were discarded, 97.3 percent waste. The per-directory plan received 50 with 25 handles. watchcut received the same 50, zero wasted, with 12 handles. The wanted counts agreeing across the two admissible plans is the check that matters: the handle saving costs no events.

The metric throughout is the resource a watcher actually spends, open directory handles and delivered events. The baseline in each panel is one of the two strategies real watchers ship. What changes is that the recursive/flat decision is made per directory by a solver instead of once for the whole tree by the library author.

## How to run it

Python 3.9 or newer. The planner is pure standard library; matplotlib is needed only for the chart, pytest only for the tests. The live runner is Windows only, everything else is portable.

```
pip install -r requirements.txt
```

Plan any tree:

```
python examples/plan_tree.py D:\my-project
python examples/plan_tree.py . --ignore node_modules/ .git/ dist/ --emit-plan
python examples/plan_tree.py . --include "src/**" "*.json" --ignore node_modules/
```

Run the correctness tests (brute-force optimality, hull tightness, lexicographic price, plan admissibility):

```
python -m pytest tests/ -q
```

Reproduce the measurements and the chart. Edit `bench/corpora.py` to point `TREES` at trees that exist on your machine first; the benchmark refuses to invent numbers for trees it cannot find.

```
python bench/run_bench.py
python bench/make_chart.py
```

Use it from code:

```python
from watchcut import RuleSet, scan_tree, plan_min_noise, verify_coverage

rules = RuleSet(include=["**"], ignore=["node_modules/", ".git/", "dist/"])
root, index, stats = scan_tree("D:/my-project", rules)

plan = plan_min_noise(root)
covered, total = verify_coverage(root, plan)
assert covered == total

for spec in plan.watches:
    print("recursive" if spec.recursive else "flat", spec.rel or ".")
```

## Example output

A real run against an Expo React Native tree, with the CLI default ignore list:

```
$ python examples/plan_tree.py "D:/brake new/halo-veylite/frontend" --emit-plan
tree   D:\brake new\halo-veylite\frontend
scan   9420 directories, 69098 files, 6976 wanted, 4.77 s

plan                     handles   exposed    coverage
recursive root                 1     71212   7635/7635
per directory                330         3   7635/7635
watchcut optimum              11         3   7635/7635

watchcut needs 30.0x fewer handles than a watch per directory,
and exposes 3 paths where one recursive root watch exposes 71212.

frontier (2 hull vertices)
  handles   exposed
        1     71212
       11         3

watches (11):
  flat      .
  recursive .expo
  recursive .metro-cache
  recursive app
  recursive assets
  recursive constants
  recursive ios
  recursive modules
  recursive plugins
  recursive scripts
  recursive src
```

The plan is readable, which is the point: one flat watch on the root to catch new top-level entries, and one recursive watch per top-level directory that has nothing ignored inside it. `node_modules` is not in the list at all, so no handle is spent on its 9,089 directories and no event from them ever reaches the process.

The same tree under the stricter vite ignore list, which also excludes `.expo` and `.metro-cache`, needs 9 handles against 62.

An interleaved tree, where ignored entries sit inside nearly every directory rather than in one subtree, is where the frontier has structure:

```
$ python examples/plan_tree.py "C:/Users/JO/.claude" --ignore __pycache__/ .git/ .venv/ node_modules/ "**/*.pyc" "**/*.jsonl" "**/*.log"
scan   4179 directories, 17764 files, 9981 wanted, 2.88 s

plan                     handles   exposed    coverage
recursive root                 1      8667 16570/16570
per directory               3295       134 16570/16570
watchcut optimum             117       134 16570/16570

frontier (4 hull vertices)
  handles   exposed
        1      8667
       71       178
      117       134
```

The intermediate vertex is the interesting one. Giving up 44 of the 117 handles costs only 44 extra exposed paths, so a watcher under handle pressure has a priced option rather than a cliff between the two standard strategies.

And the live run, from `bench/run_bench.py`, with each plan executed on real completion-port handles against an identical workload:

```
live run on Aircraft-Atlas ...
  recursive root     handles=    1 delivered=  1840 wasted=  1790 overflows=0
  per directory      handles=   25 delivered=    50 wasted=     0 overflows=0
  watchcut optimum   handles=   12 delivered=    50 wasted=     0 overflows=0
```

## Layout

```
watchcut/patterns.py    include/ignore matching and the watchability predicate
watchcut/tree.py        one walk, per-directory and per-subtree counts
watchcut/plan.py        the dynamic program, the price sweep, the baselines
watchcut/win_watch.py   ReadDirectoryChangesW execution on a completion port
examples/plan_tree.py   plan any tree from the command line
bench/corpora.py        the measured trees and the watcher ignore defaults
bench/run_bench.py      static account, frontier, and the live run
bench/make_chart.py     docs/before_after.png
tests/test_watchcut.py  brute-force optimality and admissibility
```

## Limits

- The live runner is Windows only. The planner, the frontier and the tests are portable, and the same three-option decision maps onto the Linux pairing of `inotify` (flat only, so recursive watches become subtree expansions) and `fanotify` with `FAN_MARK_FILESYSTEM`.
- Pattern support is a documented subset of gitignore syntax, listed at the top of `watchcut/patterns.py`. The matcher sees paths rather than stat results, so `build/` and `build` behave identically.
- Noise is counted in paths capable of producing an unwanted event, which is parameter free but assumes nothing about which files a workload actually touches. The live run is there precisely because that assumption deserves checking, and it measures delivered events directly.
- Planning requires walking ignored subtrees once to price recursive watches over them, so the scan is a full walk. On the 9,420 directory tree that is 4.8 seconds cold, and the resulting plan is reusable until the tree shape changes.
