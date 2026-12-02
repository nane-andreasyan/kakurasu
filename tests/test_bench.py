import csv
import subprocess
import sys
from pathlib import Path

from bench.bench import run_bench

ROOT = Path(__file__).resolve().parent.parent
TOGGLES = ("forward_check", "propagate", "white_first", "fewest_first")


def _rows(out):
    return list(csv.DictReader(out.open()))


def test_rows_carry_every_toggle_and_the_reproducing_seed(tmp_path):
    out = tmp_path / "raw.csv"
    run_bench(sizes=[4], instances=2, timeout=5, configs="all", out=out)
    rows = _rows(out)
    assert {"forward_check", "propagate", "white_first", "fewest_first",
            "size", "seed_used", "solved", "timed_out", "runtime_ms",
            "backtracks", "nodes", "conflicts", "propagations"} <= set(rows[0])
    bt = [r for r in rows if r["solver"] == "backtracking"]
    sat = [r for r in rows if r["solver"] == "sat"]
    # 16 toggle combinations x 2 instances, plus SAT once per instance.
    assert len(bt) == 32 and len(sat) == 2
    assert len({tuple(r[t] for t in TOGGLES) for r in bt}) == 16
    # The seed really is the corpus puzzle's, not a placeholder.
    from kakurasu.corpus import load
    assert {r["seed_used"] for r in bt} == {str(p.seed_used) for p in load(4)[:2]}
    # Every 4x4 corpus puzzle is solvable, and solutions are validated.
    assert all(r["solved"] == "True" for r in rows)


def test_rows_are_appended_so_an_interrupted_run_keeps_its_work(tmp_path):
    out = tmp_path / "raw.csv"
    run_bench(sizes=[4], instances=1, configs="all", out=out)
    first = out.read_text().splitlines()
    run_bench(sizes=[5], instances=1, configs="all", out=out)
    lines = out.read_text().splitlines()
    assert len(lines) > len(first)
    assert lines[:len(first)] == first            # earlier work untouched
    assert sum(l.startswith("run_id,") for l in lines) == 1  # one header only
    assert {r["size"] for r in _rows(out)} == {"4", "5"}


def test_a_config_timing_out_everywhere_is_skipped_and_recorded(tmp_path):
    out = tmp_path / "raw.csv"
    # The timeout has to clear the configs this test asserts are NOT skipped by
    # enough that a loaded machine cannot push them over it. Measured at idle on
    # this suite's sizes: sat peaks at 56ms (n=9) and all-on at 47ms (n=9), so a
    # 0.05 budget straddled both and this test failed intermittently under CPU
    # contention. 0.5 leaves ~9x headroom; all-off still exceeds 5000ms at n=9,
    # so it remains the canonical victim the assertions below depend on.
    run_bench(sizes=[9, 10, 11], instances=2, timeout=0.5, configs="all", out=out)
    rows = _rows(out)
    skipped = [r for r in rows if r["skipped"] == "True"]
    assert skipped
    for r in skipped:
        assert int(r["size"]) >= 10                       # never at the first size
        # it genuinely timed out on every instance at the last size it ran
        ran = [p for p in rows if p["skipped"] != "True" and p["solver"] == r["solver"]
               and int(p["size"]) < int(r["size"])
               and all(p[t] == r[t] for t in TOGGLES)]
        last = max(int(p["size"]) for p in ran)
        prev = [p for p in ran if int(p["size"]) == last]
        assert prev and all(p["timed_out"] == "True" for p in prev)
    # the all-off config is the canonical victim; all-on must not be skipped
    assert any(r["forward_check"] == "False" and r["propagate"] == "False"
               and r["white_first"] == "False" and r["fewest_first"] == "False"
               for r in skipped)
    assert not any(all(r[t] == "True" for t in TOGGLES) for r in skipped)
    assert not any(r["solver"] == "sat" for r in skipped)


def test_duplicate_configs_are_labelled(tmp_path):
    out = tmp_path / "raw.csv"
    run_bench(sizes=[4], instances=1, configs="all", out=out)
    dups = {tuple(r[t] for t in TOGGLES): r["duplicate_of"]
            for r in _rows(out) if r["solver"] == "backtracking" and r["duplicate_of"]}
    assert len(dups) == 4
    assert all(k[0] == "False" and k[1] == "True" for k in dups)
    assert all(v.startswith("True/True/") for v in dups.values())


def test_cli_and_plots_run_from_repo_root_without_pythonpath(tmp_path):
    raw = tmp_path / "raw.csv"
    env = {"PATH": "/usr/bin:/bin"}
    r = subprocess.run([sys.executable, "bench/bench.py", "--sizes", "4-5",
                        "--instances", "1", "--out", str(raw)],
                       cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    r = subprocess.run([sys.executable, "bench/plots.py", "--raw", str(raw),
                        "--outdir", str(tmp_path)],
                       cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    for name in ("runtime_vs_size.png", "solve_rate_vs_size.png", "ablation_heatmap.png"):
        assert (tmp_path / name).stat().st_size > 5000, name


def test_solved_means_a_validated_solution_not_merely_a_returned_grid(tmp_path, monkeypatch):
    import bench.bench as b
    from kakurasu.backtracking import SolveResult
    real = b.backtracking.solve

    def bogus(board, options, recorder, timeout_s=None):
        res = real(board, options, recorder, timeout_s)
        return SolveResult([[0] * board.n for _ in range(board.n)], res.metrics,
                           res.trace, False)

    monkeypatch.setattr(b.backtracking, "solve", bogus)
    out = tmp_path / "raw.csv"
    run_bench(sizes=[4], instances=1, configs="default", out=out)
    rows = _rows(out)
    assert [r["solved"] for r in rows if r["solver"] == "backtracking"] == ["False"]
    assert [r["solved"] for r in rows if r["solver"] == "sat"] == ["True"]


def _plots_cli(raw, outdir):
    return subprocess.run([sys.executable, "bench/plots.py", "--raw", str(raw),
                           "--outdir", str(outdir)], cwd=ROOT, capture_output=True, text=True)


def test_rows_record_timeout_and_run_id(tmp_path):
    out = tmp_path / "raw.csv"
    run_bench(sizes=[4], instances=1, timeout=7, configs="default", out=out)
    run_bench(sizes=[5], instances=1, timeout=7, configs="default", out=out)
    rows = _rows(out)
    assert {float(r["timeout_s"]) for r in rows} == {7.0}
    assert len({r["run_id"] for r in rows}) == 2      # one id per invocation


def test_plots_refuses_a_file_holding_the_same_sweep_twice(tmp_path):
    raw = tmp_path / "raw.csv"
    run_bench(sizes=[4], instances=1, configs="default", out=raw)
    assert _plots_cli(raw, tmp_path).returncode == 0   # a single copy is fine
    run_bench(sizes=[4], instances=1, configs="default", out=raw)   # again, new run id
    r = _plots_cli(raw, tmp_path)
    assert r.returncode != 0 and "duplicate measurement" in r.stderr


def test_plots_refuses_mixed_timeouts(tmp_path):
    raw = tmp_path / "raw.csv"
    run_bench(sizes=[4], instances=1, timeout=5, configs="default", out=raw)
    run_bench(sizes=[5], instances=1, timeout=10, configs="default", out=raw)
    r = _plots_cli(raw, tmp_path)
    assert r.returncode != 0 and "different timeouts" in r.stderr


def test_heatmap_title_names_an_inversion_only_when_the_data_has_one():
    from bench.plots import _inversion_note
    base = {(True, True, True, True): 1.0, (True, True, False, False): 1.2,
            (False, False, False, False): 50.0}
    assert _inversion_note(base) == ""                      # all-on is cheapest: no claim
    inv = {**base, (True, True, True, True): 40.0, (True, True, False, False): 2.0}
    note = _inversion_note(inv)
    assert "forward-check+propagate+white-first+fewest-first" in note and "40" in note
    assert "forward-check+propagate (2 ms)" in note
    # identical-by-construction cells never count as an inversion
    dup = {(True, True, True, True): 1.0, (False, True, True, True): 9.0}
    assert _inversion_note(dup) == ""


def test_inversion_needs_a_real_margin_not_noise():
    from bench.plots import _inversion_note
    # all-on is 1.03x slower than its subset: within noise, so no claim
    near = {(True, True, True, True): 1.03, (True, True, False, False): 1.0}
    assert _inversion_note(near) == ""
    # at 1.2x it is a real inversion
    far = {(True, True, True, True): 1.2, (True, True, False, False): 1.0}
    assert "slower than" in _inversion_note(far)


def test_plots_gives_a_message_not_a_traceback_for_a_pre_fix_csv(tmp_path):
    raw = tmp_path / "old.csv"
    raw.write_text("solver,size,instance,seed_used,difficulty,forward_check,propagate,"
                   "white_first,fewest_first,duplicate_of,solved,timed_out,skipped,"
                   "runtime_ms,nodes\nbacktracking,4,0,1,easy,True,True,True,True,,"
                   "True,False,False,0.1,0\n")
    r = _plots_cli(raw, tmp_path)
    assert r.returncode != 0
    assert "predates" in r.stderr and "Traceback" not in r.stderr
