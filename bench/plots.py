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
    ("backtracking: propagate only", "backtracking", (False, True, False, False)),
    ("backtracking: all on", "backtracking", (True, True, True, True)),
]
STYLE = ["#222222", "#d95f02", "#7570b3", "#1b9e77", "#e7298a"]


def read(raw) -> list[dict]:
    rows = []
    with open(raw, newline="") as f:
        reader = csv.DictReader(f)
        missing = {"run_id", "timeout_s"} - set(reader.fieldnames or [])
        if missing:
            sys.exit(f"{raw}: this CSV predates the {'/'.join(sorted(missing))} "
                     "column(s) and cannot be plotted safely; regenerate it with "
                     "bench/bench.py.")
        for r in reader:
            if r["skipped"] == "True":
                continue
            r["size"] = int(r["size"])
            r["runtime_ms"] = float(r["runtime_ms"])
            r["timed_out"] = r["timed_out"] == "True"
            r["solved"] = r["solved"] == "True"
            # Absent in CSVs written before the column existed; those rows
            # predate the split and are treated as having probed fully.
            r["probe_complete"] = r.get("probe_complete", "True") != "False"
            # Time with an answer in hand: SAT's excludes its uniqueness
            # probing, backtracking's is its whole runtime. Older CSVs have
            # neither column; fall back to the runtime of a solved run, which
            # is exact for backtracking and overstates SAT by its probing.
            raw_ts = r.get("to_solution_ms", "")
            r["to_solution_ms"] = (float(raw_ts) if raw_ts not in ("", None)
                                   else (r["runtime_ms"] if r["solved"] else None))
            if "solved_in_budget" in r and r["solved_in_budget"] != "":
                r["solved_in_budget"] = r["solved_in_budget"] == "True"
            else:
                ts = r["to_solution_ms"]
                r["solved_in_budget"] = bool(
                    r["solved"] and ts is not None
                    and ts <= float(r["timeout_s"]) * 1000.0)
            rows.append(r)
    check(rows, raw)
    return rows


def check(rows, raw) -> None:
    """Refuse data that would silently corrupt a median."""
    stamps = {float(r["timeout_s"]) for r in rows}
    if len(stamps) > 1:
        sys.exit(f"{raw}: rows were produced under different timeouts "
                 f"({', '.join(map(str, sorted(stamps)))} s); timed_out is meaningless "
                 "across thresholds. Split the file by timeout_s.")
    seen: dict[tuple, str] = {}
    for r in rows:
        key = (r["solver"], *(r[t] for t in TOGGLES), r["size"], r["instance"])
        if key in seen:
            sys.exit(f"{raw}: duplicate measurement for solver={r['solver']} "
                     f"toggles={'/'.join(r[t] for t in TOGGLES)} size={r['size']} "
                     f"instance={r['instance']} (runs {seen[key]} and {r['run_id']}). "
                     "The same sweep was appended twice, which would double-count "
                     "every median; delete the file or use a fresh --out.")
        seen[key] = r["run_id"]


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
            # Time to an answer, so the chart measures the same work for both
            # series: SAT's uniqueness probing is excluded here exactly as it
            # is in the app's metrics table, which plotted runtime_ms and so
            # disagreed with the live comparison by up to 90% at the top end.
            # A run with no answer is censored at the timeout rather than
            # plotted at whatever it had spent when it gave up.
            vals = [timeout_s * 1000 if r["to_solution_ms"] is None
                    else r["to_solution_ms"] for r in rs]
            xs.append(n)
            ys.append(max(statistics.median(vals), 1e-3))
            # Mark where the budget failed to buy an answer, which is the
            # same question the solve-rate chart plots.
            to.append(sum(not r["solved_in_budget"] for r in rs))
        ax.plot(xs, ys, "-o", color=color, label=label, ms=4)
        hit = [(x, y) for x, y, t in zip(xs, ys, to) if t]
        if hit:
            ax.plot(*zip(*hit), "x", color=color, ms=11, mew=2)
    ax.axhline(timeout_s * 1000, color="gray", ls=":", lw=1)
    ax.text(ax.get_xlim()[0], timeout_s * 1000, " timeout", va="bottom", color="gray", fontsize=8)
    _int_x(ax, rows)
    ax.set_yscale("log")
    ax.set_xlabel("grid size n")
    ax.set_ylabel("median time to a solution (ms, log)")
    ax.set_title("Time to a solution vs size\n"
                 "(SAT probing excluded; x = at least one instance missed the budget)",
                 fontsize=10)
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
        # "Produced a valid grid, and did it inside the budget." Both halves
        # are needed and neither flag carries both. `solved and not timed_out`
        # discarded SAT runs whose *probing* was cut short though the grid was
        # in hand; plain `solved` then admitted the opposite error, counting a
        # solve that ran to 89 ms against a 50 ms budget, because the solve is
        # uninterruptible and finishes whatever the clock says.
        ys = [100 * sum(bool(r["solved_in_budget"]) for r in rs) / len(rs)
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


def _inversion_note(cells) -> str:
    """Name the worst pair where turning MORE toggles on costs more, if any.

    Measured, not asserted: prints nothing when the data has no such pair.
    Cells that duplicate another by construction are excluded.
    """
    def label(k):
        names = [n for n, v in zip(("forward-check", "propagate", "white-first",
                                    "fewest-first"), k) if v]
        return "+".join(names) or "all off"

    worst = None
    for a, ma in cells.items():
        for b, mb in cells.items():
            if (not a[0] and a[1]) or (not b[0] and b[1]):
                continue
            if a != b and all(x >= y for x, y in zip(a, b)) and ma > mb * 1.05:
                if worst is None or ma / mb > worst[0]:
                    worst = (ma / mb, a, b, ma, mb)
    if not worst:
        return ""
    _, a, b, ma, mb = worst
    return (f"\nInversion in this data: {label(a)} ({ma:.3g} ms) is slower than "
            f"its subset {label(b)} ({mb:.3g} ms).")


def heatmap(rows, timeout_s, path, size=None):
    bt = [r for r in rows if r["solver"] == "backtracking"]
    sizes = sorted({r["size"] for r in bt})
    if not sizes:
        sys.exit("no backtracking rows in this CSV (was it produced with "
                 "--configs sat?); the ablation heatmap needs backtracking runs")
    size = size or max(sizes)
    rs = [r for r in bt if r["size"] == size]
    fc_pr = [(True, True), (True, False), (False, True), (False, False)]
    wf_ff = [(True, True), (True, False), (False, True), (False, False)]
    on = lambda b: "on" if b else "off"  # noqa: E731
    cells = {}  # (fc, pr, wf, ff) -> median ms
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
            cells[(fc, pr, wf, ff)] = ms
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
                 "(propagate implies forward-check's filtering)." + _inversion_note(cells),
                 fontsize=9)
    fig.colorbar(im, ax=ax, label="log10 median runtime (ms)")
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="results/raw.csv")
    ap.add_argument("--outdir", default="results")
    ap.add_argument("--heatmap-size", type=int, default=None)
    a = ap.parse_args()
    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    rows = read(a.raw)
    if not rows:
        sys.exit("no non-skipped rows in " + a.raw)
    timeout_s = float(rows[0]["timeout_s"])  # check() guarantees it is uniform
    runtime_plot(rows, timeout_s, out / "runtime_vs_size.png")
    solve_rate_plot(rows, out / "solve_rate_vs_size.png")
    heatmap(rows, timeout_s, out / "ablation_heatmap.png", a.heatmap_size)
    print("wrote 3 figures to", out)


if __name__ == "__main__":
    main()
