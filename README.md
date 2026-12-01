# Kakurasu: backtracking vs SAT

A Kakurasu puzzle app and solver comparison. You can play puzzles by hand, watch a constraint-satisfaction (backtracking) solver and a SAT solver work on the same puzzle side by side, and reproduce the benchmark that compares them.

Course project by Nane Narimanyan, Nare Davtyan, Mane Mirzoyan and Nane Andreasyan.

## Install and run

Requires Python 3.10 or newer.

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

Then open <http://localhost:8000>. (Inside an already-activated environment this is just `pip install -r requirements.txt` then `python app.py`.)

`python-sat` is pinned exactly (`python-sat==1.9.dev25`) because it is a pre-release version and pip skips pre-releases under a loose specifier. If you loosen the pin, pip may install an older release that behaves differently.

## Tests

```
.venv/bin/pytest                  # 110 Python tests
node --test tests/*.test.js       # 27 JavaScript tests
```

Use the glob form for Node. The bare `node --test tests/` form **fails on current Node** (it treats `tests/` as a module to run), which makes a healthy checkout look broken. The JavaScript tests need Node only; there is no `package.json` and no `npm install`.

## Benchmark

The full sweep, then the plots:

```
.venv/bin/python bench/bench.py --sizes 4-12 --instances 15 --timeout 5 --configs all --out results/raw.csv
.venv/bin/python bench/plots.py --raw results/raw.csv --outdir results/
```

This takes **about 13 minutes** (an estimate extrapolated from a 3-instance run that took 158 s). `--repeats` defaults to 1; `--repeats 3` reports the median of three solves per instance and takes roughly 40 minutes.

**Use a fresh `--out` file for every sweep.** Rows are appended, and `plots.py` refuses a file that contains the same measurement twice or rows recorded with different timeouts, because either would silently corrupt the medians. If you see "duplicate measurement" or a mixed-timeout error, delete the file or choose a new `--out`.

Quick smoke test (a fraction of a second): `.venv/bin/python bench/bench.py --sizes 4-6 --instances 3 --out results/smoke.csv`.

## Map of the repo

```
app.py              FastAPI server and HTTP API
kakurasu/
  board.py          Board, clue computation, validation
  patterns.py       legal shadings of one line, as bitmasks
  backtracking.py   CSP solver with four independent toggles
  bdd.py            BDD encoding of a weighted-sum clue into CNF
  sat_solver.py     SAT solver and probing
  generator.py      seeded, uniqueness-checked puzzle generation
  difficulty.py     easy / medium / hard rating
  api_models.py     request/response models for the API
  trace.py          event recording for the animation
  corpus.py         loader for the pre-built puzzle corpus
static/             the web app (plain ES modules, no build step)
bench/              benchmark harness and plots
scripts/            corpus builder
data/puzzles/       pre-built puzzles, sizes 4-15
tests/              Python and JavaScript tests
docs/               design spec and the four walkthroughs
```

## Walkthroughs

Each team member owns one module and one page that explains why it is built the way it is:

- [docs/walkthrough-csp.md](docs/walkthrough-csp.md): line-pattern domains, forced-cell bit tricks, the ablation
- [docs/walkthrough-sat.md](docs/walkthrough-sat.md): the BDD encoding and the conflict-count question
- [docs/walkthrough-gen.md](docs/walkthrough-gen.md): generation, difficulty, and the benchmark harness
- [docs/walkthrough-ui.md](docs/walkthrough-ui.md): the dual-transport animation and the app

The design spec is at `docs/superpowers/specs/2026-12-01-kakurasu-design.md`.
