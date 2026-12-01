"""Figures from the benchmark CSV.

Usage (from the repo root):
    python bench/plots.py [--raw results/raw.csv] [--outdir results/]
                          [--heatmap-size N]

Writes runtime_vs_size.png, solve_rate_vs_size.png, ablation_heatmap.png.

Conventions: a timed-out run is plotted at the timeout it hit (it is
right-censored, not a measurement), and skipped (config, size) pairs are
absent rather than zero. The four (forward_check=off, propagate=on) cells are
identical to (on, on) by construction and are labelled as duplicates.
"""

import argparse
import csv
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

TOGGLES = ("forward_check", "propagate", "white_first", "fewest_first")

# (label, solver, forward_check, propagate, white_first, fewest_first)
SERIES = [
    ("SAT", "sat", None),
    ("backtracking: all off", "backtracking", (False, False, False, False)),
    ("backtracking: forward-check only", "backtracking", (True, False, False, False)),
    ("backtracking: forward-check + propagate", "backtracking", (True, True, False, False)),
    ("backtracking: all on", "backtracking", (True, True, True, True)),
]
STYLE = ["#222222", "#d95f02", "#7570b3", "#1b9e77", "#e7298a"]


def read(raw) -> list[dict]:
    rows = []
    with open(raw, newline="") as f:
        for r in csv.DictReader(f):
            if r["skipped"] == "True":
                continue
            r["size"] = int(r["size"])
            r["runtime_ms"] = float(r["runtime_ms"])
            r["timed_out"] = r["timed_out"] == "True"
            r["solved"] = r["solved"] == "True"
            rows.append(r)
    return rows


def select(rows, solver, combo):
    out = [r for r in rows if r["solver"] == solver]
    if combo is not None:
        out = [r for r in out if tuple(r[t] == "True" for t in TOGGLES) == combo]
    return out


def by_size(rows):
    d: dict[int, list[dict]] = {}
    for r in rows:
        d.setdefault(r["size"], []).append(r)
    return dict(sorted(d.items()))


def _int_x(ax, rows):
    ax.set_xticks(sorted({r["size"] for r in rows}))


def runtime_plot(rows, timeout_s, path):
    fig, ax = plt.subplots(figsize=(8, 5))
    for (label, solver, combo), color in zip(SERIES, STYLE):
        sel = by_size(select(rows, solver, combo))
        if not sel:
            continue
        xs, ys, to = [], [], []
        for n, rs in sel.items():
            # timed-out runs count at the timeout (censored), not at their overshoot
            vals = [timeout_s * 1000 if r["timed_out"] and solver == "backtracking"
                    else r["runtime_ms"] for r in rs]
            xs.append(n)
            ys.append(max(statistics.median(vals), 1e-3))
            to.append(sum(r["timed_out"] for r in rs))
        ax.plot(xs, ys, "-o", color=color, label=label, ms=4)
        hit = [(x, y) for x, y, t in zip(xs, ys, to) if t]
        if hit:
            ax.plot(*zip(*hit), "x", color=color, ms=11, mew=2)
    ax.axhline(timeout_s * 1000, color="gray", ls=":", lw=1)
    ax.text(ax.get_xlim()[0], timeout_s * 1000, " timeout", va="bottom", color="gray", fontsize=8)
    _int_x(ax, rows)
    ax.set_yscale("log")
    ax.set_xlabel("grid size n")
    ax.set_ylabel("median runtime (ms, log)")
    ax.set_title("Runtime vs size  (x = at least one instance timed out)")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.3, which="both")
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def solve_rate_plot(rows, path):
    fig, ax = plt.subplots(figsize=(8, 5))
    for (label, solver, combo), color in zip(SERIES, STYLE):
        sel = by_size(select(rows, solver, combo))
        if not sel:
            continue
        xs = list(sel)
        # a run counts as solved only if it found a valid solution before timing out
        ys = [100 * sum(r["solved"] and not r["timed_out"] for r in rs) / len(rs)
              for rs in sel.values()]
        ax.plot(xs, ys, "-o", color=color, label=label, ms=4)
    _int_x(ax, rows)
    ax.set_ylim(-3, 103)
    ax.set_xlabel("grid size n")
    ax.set_ylabel("solved within timeout (%)")
    ax.set_title("Solve rate vs size  (a configuration disappears once it is skipped)")
    ax.legend(fontsize=8, loc="lower left")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def heatmap(rows, timeout_s, path, size=None):
    bt = [r for r in rows if r["solver"] == "backtracking"]
    sizes = sorted({r["size"] for r in bt})
    size = size or max(sizes)
    rs = [r for r in bt if r["size"] == size]
    fc_pr = [(True, True), (True, False), (False, True), (False, False)]
    wf_ff = [(True, True), (True, False), (False, True), (False, False)]
    on = lambda b: "on" if b else "off"  # noqa: E731
    val = np.full((4, 4), np.nan)
    text = [[""] * 4 for _ in range(4)]
    dup = [[False] * 4 for _ in range(4)]
    for i, (fc, pr) in enumerate(fc_pr):
        for j, (wf, ff) in enumerate(wf_ff):
            cell = [r for r in rs if tuple(r[t] == "True" for t in TOGGLES) == (fc, pr, wf, ff)]
            dup[i][j] = (not fc) and pr
            if not cell:
                text[i][j] = "skipped\n(timed out\nat smaller n)"
                continue
            ms = statistics.median(timeout_s * 1000 if r["timed_out"] else r["runtime_ms"]
                                   for r in cell)
            nodes = statistics.median(float(r["nodes"]) for r in cell)
            to = sum(r["timed_out"] for r in cell)
            val[i, j] = np.log10(max(ms, 1e-2))
            text[i][j] = f"{ms:.3g} ms\n{nodes:.0f} nodes" + (f"\n{to}/{len(cell)} T/O" if to else "")
    fig, ax = plt.subplots(figsize=(9, 6.6))
    im = ax.imshow(val, cmap="viridis_r")
    for i in range(4):
        for j in range(4):
            if dup[i][j]:
                ax.add_patch(plt.Rectangle((j - .5, i - .5), 1, 1, fill=False,
                                           hatch="//", ec="0.45", lw=0, alpha=0.6))
                text[i][j] += "\nDUPLICATE of\nFC=on, P=on"
            # viridis_r: high values are dark, so they take white text
            dark = not np.isnan(val[i, j]) and val[i, j] > np.nanmean(val)
            ax.text(j, i, text[i][j], ha="center", va="center", fontsize=8,
                    color="white" if dark else "black",
                    bbox=dict(fc="white" if dup[i][j] else "none", ec="none", alpha=0.85)
                    if dup[i][j] else None)
    ax.set_xticks(range(4), [f"white-first {on(a)}\nfewest-first {on(b)}" for a, b in wf_ff], fontsize=8)
    ax.set_yticks(range(4), [f"forward-check {on(a)}\npropagate {on(b)}" for a, b in fc_pr], fontsize=8)
    ax.set_title(f"Ablation at n={size}: median runtime, median nodes\n"
                 "12 distinct configurations; hatched cells repeat another cell by construction\n"
                 "(propagate implies forward-check's filtering). More toggles is not always cheaper.",
                 fontsize=9)
    fig.colorbar(im, ax=ax, label="log10 median runtime (ms)")
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="results/raw.csv")
    ap.add_argument("--outdir", default="results")
    ap.add_argument("--timeout", type=float, default=5,
                    help="the --timeout the sweep used (timed-out runs plot at this value)")
    ap.add_argument("--heatmap-size", type=int, default=None)
    a = ap.parse_args()
    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    rows = read(a.raw)
    if not rows:
        sys.exit("no non-skipped rows in " + a.raw)
    runtime_plot(rows, a.timeout, out / "runtime_vs_size.png")
    solve_rate_plot(rows, out / "solve_rate_vs_size.png")
    heatmap(rows, a.timeout, out / "ablation_heatmap.png", a.heatmap_size)
    print("wrote 3 figures to", out)


if __name__ == "__main__":
    main()
