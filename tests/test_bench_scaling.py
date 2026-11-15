"""kit.bench + scripts/scaling_study.py + jobs/bench_scaling_2node.sbatch: throughput points, the nodes
axis, multi-node points kept as their own points, and no stats file ever dropped silently."""
import csv
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from kit.bench import load_task, run

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import scaling_study  # noqa: E402
from scaling_study import merge_node_stats, scaling_table  # noqa: E402


def test_bench_runs_a_task_and_writes_stats(tmp_path):
    s = run("kit.bench:demo_task", 8, 2, tmp_path / "w2")
    assert s["n"] == 8 and s["workers"] == 2 and s["throughput_per_min"] > 0
    assert json.loads((tmp_path / "w2" / "stats.json").read_text())["task"] == "kit.bench:demo_task"
    assert load_task("kit.bench:demo_task")(1) == load_task("kit.bench:demo_task")(1)


def test_scaling_table_uses_throughput_so_workload_size_does_not_matter(tmp_path):
    rows = [{"n": 100, "workers": 1, "wall_s": 120.0}, {"n": 1000, "workers": 8, "wall_s": 150.0},
            {"n": 1000, "workers": 64, "wall_s": 30.0, "throughput_per_min": 2000.0}]
    t = scaling_study.scaling_table(rows)
    assert [r["workers"] for r in t] == [1, 8, 64] and t[0]["throughput"] == 50.0
    assert t[1]["speedup"] == 8.0 and t[1]["efficiency"] == 1.0 and t[2]["speedup"] == 40.0
    g = scaling_study.scaling_table([{"gpus": 1, "calls_per_min": 1025.3}, {"gpus": 2, "calls_per_min": 2040.2}],
                                    x="gpus", metric="calls_per_min")
    assert g[1]["speedup"] == round(2040.2 / 1025.3, 3)
    scaling_study.write_csv(t, tmp_path / "s.csv")
    scaling_study.plot(t, tmp_path / "s.png", "t")
    assert (tmp_path / "s.png").stat().st_size > 1000


def _bench(job, workers, n=1000, wall=10.0, nodes="1", host="h1", **kw):
    """A stats row shaped like kit.bench's (slurm_nodes is a string: it comes from the environment)."""
    r = {"task": "kit.bench:demo_task", "n": n, "workers": workers, "wall_s": wall,
         "throughput_per_min": round(60 * n / wall, 2), "mean_task_s": 0.5, "host": host,
         "slurm_job": str(job), "slurm_nodes": nodes, "file": f"bench_{job}_w{workers}_{host}.json"}
    r.update(kw)
    return r


def test_nodes_axis_reads_slurm_nodes_and_keeps_the_full_node_point():
    sweep = [_bench(100, w, wall=600.0 / w) for w in (1, 2, 4)]                  # one node: 100, 200, 400 /min
    shares = [_bench(200, 4, n=500, wall=80.0, nodes="2", host="a"), _bench(200, 4, n=500, wall=78.0, nodes="2", host="b")]
    msgs = []
    t = scaling_table(sweep + shares, x="nodes", warn=msgs.append)
    assert [r["nodes"] for r in t] == [1, 2]
    assert t[0]["file"] == "bench_100_w4_h1.json"                                 # the full node, not the 1-worker run
    assert any("nodes=1" in m and "ignored" in m and "bench_100_w1_h1.json" in m and "bench_100_w2_h1.json" in m
               for m in msgs), msgs
    assert t[1]["n"] == 1000 and t[1]["wall_s"] == 80.0 and t[1]["throughput"] == 750.0   # slowest node's wall
    assert t[1]["speedup"] == 1.875 and t[1]["efficiency"] == round(1.875 / 2, 3)


def test_per_node_files_become_their_own_point_instead_of_being_swallowed():
    # the review's reproduction: a 1/2/4-worker sweep (job 100) + kit.bench run on each of 2 nodes (job 200)
    rows = [_bench(100, w, n=100, wall=60.0 / w) for w in (1, 2, 4)]
    rows += [_bench(200, 4, n=100, wall=8.0, nodes="2", host="a"), _bench(200, 4, n=100, wall=8.4, nodes="2", host="b")]
    msgs = []
    t = scaling_table(rows, warn=msgs.append)
    assert [(r["workers"], r["nodes"]) for r in t] == [(1, 1), (2, 1), (4, 1), (8, 2)]
    assert t[3]["file"] == "bench_200_w4_a.json;bench_200_w4_b.json" and t[3]["host"] == "a,b"
    assert any("merged 2 per-node files" in m for m in msgs), msgs


def test_incomplete_or_duplicated_node_files_are_skipped_loudly():
    msgs = []
    t = scaling_table([_bench(100, 4), _bench(200, 4, nodes="2", host="a")], warn=msgs.append)
    assert [(r["workers"], r["nodes"]) for r in t] == [(4, 1)]
    assert any("1 of 2 per-node files" in m and "bench_200_w4_a.json" in m for m in msgs), msgs
    a = _bench(400, 4, nodes="2", host="a")
    msgs = []
    assert scaling_table([a, dict(a, file="copy/" + a["file"])], warn=msgs.append) == []
    assert any("repeats another file" in m for m in msgs) and any("1 of 2" in m for m in msgs), msgs


def test_a_whole_run_file_covers_its_own_node_files():
    whole = merge_node_stats([_bench(300, 4, nodes="2", host="a"), _bench(300, 4, nodes="2", host="b")], wall_s=11.0)
    whole["file"] = "bench_300_w8.json"
    msgs = []
    t = scaling_table([whole, _bench(300, 4, nodes="2", host="a")], warn=msgs.append)
    assert [(r["file"], r["nodes"], r["workers"]) for r in t] == [("bench_300_w8.json", 2, 8)]
    assert any("covers them" in m for m in msgs), msgs


def test_duplicate_points_keep_the_latest_job_and_name_the_others():
    msgs = []
    t = scaling_table([_bench(100, 8, wall=10.0), _bench(300, 8, wall=9.0), _bench(100, 1, n=100, wall=10.0)],
                      warn=msgs.append)
    assert [(r["workers"], r["job"]) for r in t] == [(1, "100"), (8, "300")]
    assert any("workers=8 nodes=1" in m and "kept bench_300_w8_h1.json" in m and "bench_100_w8_h1.json" in m
               for m in msgs), msgs


def test_files_without_the_axis_are_named_and_main_fails_when_nothing_is_left(tmp_path):
    msgs = []
    assert scaling_table([_bench(100, 4)], x="gpus", warn=msgs.append) == []
    assert any("skipped" in m and "'gpus'" in m for m in msgs), msgs
    f = tmp_path / "bench_100_w4.json"
    f.write_text(json.dumps(_bench(100, 4)))
    assert scaling_study.main(["--glob", str(f), "--x", "gpus", "--outdir", str(tmp_path / "out")]) == 1
    assert not (tmp_path / "out").exists()


def test_merge_node_stats_adds_up_and_records_each_node():
    p = [_bench(5, 64, wall=40.0, nodes="2", host="a", cpu_model="EPYC 7513"),
         _bench(5, 64, wall=41.5, nodes="2", host="b", cpu_model="EPYC 7542")]
    m = merge_node_stats(p, wall_s=42.0)
    assert (m["n"], m["workers"], m["nodes"], m["wall_s"]) == (2000, 128, 2, 42.0)
    assert m["throughput_per_min"] == round(60 * 2000 / 42.0, 2) and m["per_node_wall_s"] == [40.0, 41.5]
    assert m["cpu_models"] == ["EPYC 7513", "EPYC 7542"] and m["host"] == "a,b" and "whole" in m["wall_measured"]
    assert merge_node_stats(p)["wall_s"] == 41.5 and "slowest" in merge_node_stats(p)["wall_measured"]
    with pytest.raises(ValueError):
        merge_node_stats([p[0], dict(p[1], task="other:task")])
    with pytest.raises(ValueError):
        merge_node_stats([])


def test_real_kit_bench_files_from_a_two_node_allocation(tmp_path, monkeypatch):
    monkeypatch.setenv("SLURM_JOB_ID", "77")
    monkeypatch.setenv("SLURM_JOB_NUM_NODES", "1")
    run("kit.bench:demo_task", 8, 2, tmp_path / "one")
    monkeypatch.setenv("SLURM_JOB_ID", "78")
    monkeypatch.setenv("SLURM_JOB_NUM_NODES", "2")
    for k in (0, 1):                                      # what running kit.bench on each node writes
        run("kit.bench:demo_task", 8, 2, tmp_path / f"node{k}")
    rows = scaling_study.load(str(tmp_path / "*" / "stats.json"))
    for r in rows:
        r["host"] = Path(r["file"]).parent.name            # one laptop plays both nodes
    t = scaling_table(rows, x="nodes", warn=[].append)
    assert [(r["nodes"], r["n"], r["job"]) for r in t] == [(1, 8, "77"), (2, 16, "78")]


def test_cli_combines_globs_keeps_the_csv_columns_and_draws_both_series(tmp_path, capsys):
    a, b = tmp_path / "sweep", tmp_path / "two"
    a.mkdir()
    b.mkdir()
    for w in (1, 2, 4):
        (a / f"bench_100_w{w}.json").write_text(json.dumps(_bench(100, w, wall=600.0 / w)))
    whole = merge_node_stats([_bench(200, 4, nodes="2", host="x"), _bench(200, 4, nodes="2", host="y")], wall_s=12.0)
    (b / "bench_200_w8.json").write_text(json.dumps(whole))
    out = tmp_path / "out"
    assert scaling_study.main(["--glob", f"{a}/*.json", "--glob", f"{b}/*.json", "--tag", "w", "--outdir", str(out)]) == 0
    with open(out / "scaling_w.csv") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == ["workers", "nodes", "n", "wall_s", "throughput", "host", "job", "file", "speedup", "efficiency"]
    assert [(r["workers"], r["nodes"]) for r in rows] == [("1", "1"), ("2", "1"), ("4", "1"), ("8", "2")]
    assert (out / "scaling_w.png").stat().st_size > 1000
    assert "nodes=2" in capsys.readouterr().out
    assert scaling_study.main(["--glob", f"{a}/*.json", "--glob", f"{b}/*.json", "--x", "nodes", "--tag", "n",
                               "--outdir", str(out)]) == 0
    with open(out / "scaling_n.csv") as f:
        assert [r["nodes"] for r in csv.DictReader(f)] == ["1", "2"]
    assert "WARNING" in capsys.readouterr().err


# ---------- jobs/bench_scaling_2node.sbatch, run on the laptop with stub srun/module/conda/lscpu ----------
SRUN_STUB = """#!/usr/bin/env bash
# stub srun: one copy of the command per task with SLURM_PROCID = 0..n-1 (srun: one task per node)
n=1
while [ $# -gt 0 ]; do
  case "$1" in --ntasks=*) n=${1#--ntasks=};; -*) ;; *) break;; esac
  shift
done
echo "srun ntasks=$n" >> "$SRUN_LOG"
pids=""
for k in $(seq 0 $((n - 1))); do SLURM_PROCID=$k "$@" & pids="$pids $!"; done
rc=0; for p in $pids; do wait "$p" || rc=1; done; exit $rc
"""
PROBE = """import os
from pathlib import Path
def record(i):
    Path(os.environ["PROBE_DIR"], f"{os.environ['SLURM_PROCID']}-{i}").touch()
    return i
"""


def _exe(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def fake_cluster(tmp_path: Path) -> tuple[Path, dict]:
    """A copy of the kit with a filled-in kit.env, fake conda envs and stub SLURM/module/conda tools."""
    proj = tmp_path / "proj"
    for d in ("scripts", "jobs", "src", "config"):
        shutil.copytree(ROOT / d, proj / d, ignore=shutil.ignore_patterns("__pycache__"))
    env_text = next(p for p in (ROOT / "kit.env.example", ROOT / "kit.env") if p.exists()).read_text()   # a project has kit.env
    for k, v in {"optical-classifier-fullwave": "demo", "shresthr": "tester", "anakano_429": "acct", "slipstr34m": "me"}.items():
        env_text = env_text.replace(k, v)
    paths = {"KIT_CLUSTER_PROJECT_ROOT": tmp_path / "project", "KIT_CLUSTER_PATH": "/cluster/clone",
             "KIT_CLUSTER_ARTIFACTS": tmp_path / "artifacts", "KIT_CLUSTER_SCRATCH_ROOT": tmp_path / "scratch",
             "KIT_CLUSTER_SCRATCH": tmp_path / "scratch" / "demo", "KIT_CLUSTER_HF_HOME": tmp_path / "scratch" / "hf_home",
             "KIT_CLUSTER_CPU_ENV": tmp_path / "envs" / "cpu", "KIT_CLUSTER_SERVE_ENV": tmp_path / "envs" / "serve"}
    (proj / "kit.env").write_text(env_text + "\n" + "".join(f'{k}="{v}"\n' for k, v in paths.items()))
    for e in ("cpu", "serve"):
        (tmp_path / "envs" / e / "bin").mkdir(parents=True)
        _exe(tmp_path / "envs" / e / "bin" / "python", f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    _exe(stubs / "module", "#!/bin/sh\nexit 0\n")
    _exe(stubs / "conda", "#!/bin/sh\necho 'conda() { [ \"$1\" = activate ] && export CONDA_PREFIX=\"$2\"; return 0; }'\n")
    _exe(stubs / "lscpu", "#!/bin/sh\necho 'Model name:            Fake CPU 9000'\n")
    _exe(stubs / "srun", SRUN_STUB)
    env = dict(os.environ, PATH=f"{stubs}:{os.environ['PATH']}", PYTHONPATH=str(proj / "src"),
               SLURM_SUBMIT_DIR=str(proj), SRUN_LOG=str(tmp_path / "srun.log"))
    return proj, env


def test_two_node_job_splits_the_items_and_writes_both_points(tmp_path):
    proj, env = fake_cluster(tmp_path)
    (proj / "src" / "probe_task.py").write_text(PROBE)
    probe = tmp_path / "probe"
    probe.mkdir()
    env.update(SLURM_JOB_ID="4242", SLURM_JOB_NUM_NODES="2", SLURM_CPUS_PER_TASK="2", SLURM_JOB_NODELIST="fake[1-2]",
               TASK="probe_task:record", PROBE_DIR=str(probe))
    p = subprocess.run(["bash", str(proj / "jobs" / "bench_scaling_2node.sbatch"), "8"], cwd=proj, env=env,
                       capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "BENCH_2NODE_DONE" in p.stdout
    assert (tmp_path / "srun.log").read_text().split("\n")[:2] == ["srun ntasks=1", "srun ntasks=2"]
    # node 1 took items 4..7: the nodes split the work instead of both doing items 0..3
    seen = {f.name for f in probe.iterdir()}
    assert {f"1-{i}" for i in range(4, 8)} <= seen and not {f"1-{i}" for i in range(4)} & seen
    assert {f"0-{i}" for i in range(8)} <= seen                      # the one-node reference did all 8
    scaling = tmp_path / "artifacts" / "scaling"
    ref = json.loads((scaling / "bench_4242_w2.json").read_text())
    two = json.loads((scaling / "bench_4242_w4.json").read_text())
    assert (ref["nodes"], ref["n"], ref["workers"]) == (1, 8, 2)
    assert (two["nodes"], two["n"], two["workers"], two["per_node_n"]) == (2, 8, 4, [4, 4])
    assert two["cpu_models"] == ["Fake CPU 9000"] * 2 and two["alloc_nodes"] == 2 and two["slurm_job"] == "4242"
    assert ref["task"] == two["task"] == "probe_task:record"            # the real task, not the offset wrapper
    assert two["wall_s"] >= two["max_node_wall_s"] > 0                # measured around the whole step
    msgs = []
    t = scaling_table(scaling_study.load(str(scaling / "bench_4242_w*.json")), x="nodes", warn=msgs.append)
    assert [r["nodes"] for r in t] == [1, 2] and msgs == []
