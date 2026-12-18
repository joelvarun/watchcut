"""Render docs/before_after.png from bench/results.json.

Three panels, because handles and events are different measures and a single
plot with two scales would be unreadable:

  left    watch handles, per-directory watching against the watchcut optimum
  middle  paths exposed to wasted events, one recursive root watch against
          the watchcut optimum
  right   events Windows actually delivered during the live run

Left and middle are dumbbells on a log axis: they encode position, not bar
length, so a log axis stays honest across a 1-to-3295 range.
"""

import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_2 = "#52514e"
GRID = "#dedcd6"
AFTER = "#2a78d6"    # categorical slot 1
BEFORE = "#eb6834"   # categorical slot 2


def _style(ax):
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=INK_2, labelsize=9, length=0)


def _dumbbell(ax, labels, before, after, before_name, after_name, title, xlabel):
    ys = list(range(len(labels)))[::-1]
    for y, b, a in zip(ys, before, after):
        ax.plot([b, a], [y, y], color=GRID, linewidth=2, zorder=1,
                solid_capstyle="round")
    ax.scatter(before, ys, s=90, color=BEFORE, zorder=3, label=before_name,
               edgecolor=SURFACE, linewidth=1.5)
    ax.scatter(after, ys, s=90, color=AFTER, zorder=3, label=after_name,
               edgecolor=SURFACE, linewidth=1.5)
    for y, b, a in zip(ys, before, after):
        ax.annotate("%d" % b, (b, y), textcoords="offset points",
                    xytext=(0, 11), ha="center", fontsize=8.5, color=INK_2)
        ax.annotate("%d" % a, (a, y), textcoords="offset points",
                    xytext=(0, -16), ha="center", fontsize=8.5, color=INK)
    ax.set_yticks(ys)
    ax.set_yticklabels(labels, fontsize=9, color=INK)
    ax.set_xscale("log")
    ax.set_xlabel(xlabel, fontsize=9, color=INK_2)
    ax.set_title(title, fontsize=11, color=INK, loc="left", pad=30)
    ax.grid(axis="x", color=GRID, linewidth=0.7, alpha=0.8)
    ax.set_axisbelow(True)
    _style(ax)
    ax.set_ylim(-0.75, len(labels) - 0.25)
    lo = min(min(before), min(after))
    hi = max(max(before), max(after))
    ax.set_xlim(lo / 2.2, hi * 2.6)
    # The legend sits above the plot area: the lowest row carries data labels
    # on both sides and an inset legend lands on top of them.
    ax.legend(frameon=False, fontsize=8.5, loc="lower left",
              bbox_to_anchor=(0.0, 1.0), ncol=2, labelcolor=INK_2,
              handletextpad=0.4, columnspacing=1.4)


def main():
    with open(os.path.join(HERE, "results.json"), encoding="utf-8") as fh:
        data = json.load(fh)

    trees = data["trees"]
    labels = ["%s\n%s dirs" % (t["name"], format(t["dirs"], ",")) for t in trees]
    per_dir_h = [t["plans"]["per directory"]["handles"] for t in trees]
    best_h = [t["plans"]["watchcut optimum"]["handles"] for t in trees]
    rec_noise = [t["plans"]["recursive root"]["exposed"] for t in trees]
    best_noise = [max(1, t["plans"]["watchcut optimum"]["exposed"]) for t in trees]

    fig, axes = plt.subplots(1, 3, figsize=(15.2, 5.8), dpi=170)
    fig.patch.set_facecolor(SURFACE)

    _dumbbell(axes[0], labels, per_dir_h, best_h,
              "watch per directory", "watchcut optimum",
              "Watch handles, at identical event delivery",
              "open directory handles (log)")
    _dumbbell(axes[1], labels, rec_noise, best_noise,
              "one recursive root watch", "watchcut optimum",
              "Paths exposed to wasted events",
              "exposed paths (log)")
    axes[1].set_yticklabels([])

    live = data["live"]["per_plan"]
    order = ["recursive root", "per directory", "watchcut optimum"]
    wanted = [live[k]["wanted"] for k in order]
    wasted = [live[k]["wasted"] for k in order]
    xs = range(len(order))
    ax = axes[2]
    ax.bar([x - 0.19 for x in xs], wanted, width=0.36, color=AFTER,
           label="wanted", edgecolor=SURFACE, linewidth=2)
    ax.bar([x + 0.19 for x in xs], wasted, width=0.36, color=BEFORE,
           label="wasted", edgecolor=SURFACE, linewidth=2)
    for x, wv, sv in zip(xs, wanted, wasted):
        ax.annotate("%d" % wv, (x - 0.19, wv), textcoords="offset points",
                    xytext=(0, 4), ha="center", fontsize=8.5, color=INK)
        ax.annotate("%d" % sv, (x + 0.19, sv), textcoords="offset points",
                    xytext=(0, 4), ha="center", fontsize=8.5, color=INK)
    ax.set_xticks(list(xs))
    ax.set_xticklabels(["recursive\nroot", "per\ndirectory", "watchcut\noptimum"],
                       fontsize=9, color=INK)
    ax.set_ylabel("events delivered by Windows", fontsize=9, color=INK_2)
    ax.set_title("Live run: %s files touched across %s directories"
                 % (format(data["live"]["touched_files"], ","),
                    format(data["live"]["clone_dirs"], ",")),
                 fontsize=11, color=INK, loc="left", pad=30)
    ax.grid(axis="y", color=GRID, linewidth=0.7, alpha=0.8)
    ax.set_axisbelow(True)
    _style(ax)
    ax.set_ylim(0, max(wanted + wasted) * 1.18)
    ax.legend(frameon=False, fontsize=8.5, loc="lower left",
              bbox_to_anchor=(0.0, 1.0), ncol=2, labelcolor=INK_2,
              handletextpad=0.4, columnspacing=1.4)

    fig.suptitle("watchcut: exact watch plans against the two standard strategies",
                 fontsize=13, color=INK, x=0.012, ha="left", y=0.985)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    out = os.path.join(ROOT, "docs", "before_after.png")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    fig.savefig(out, facecolor=SURFACE)
    print("wrote %s" % out)


if __name__ == "__main__":
    main()
