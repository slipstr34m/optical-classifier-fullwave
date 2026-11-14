"""kit.chain and jobs/chained_template.sbatch: the deadline comes from SLURM and adapts to the last
unit's wall time; only COMPLETE units are resumed; the latest pointer moves atomically; a bounded run
writes DONE so it never chains; a chain that cannot progress stops itself; and the job template checks
DONE/STOP before loading a model and resubmits through the guard without conda's libraries."""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from kit import chain
from kit.chain import (MARKER, deadline, end_time, is_complete, latest_complete, mark_complete, mark_done,
                       publish_latest, request_stop, run_units, should_stop, stop_file, unit_dir)

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "jobs" / "chained_template.sbatch"
QUIET = {"log": lambda msg: None}


@pytest.fixture(autouse=True)
def no_slurm(monkeypatch):
    """The suite may run inside a SLURM job (jobs/smoke_cpu.sbatch): never read that job's end time."""
    for k in list(os.environ):
        if k.startswith("SLURM_"):
            monkeypatch.delenv(k)


def _stub(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class Clock:
    def __init__(self, t: float):
        self.t = t

    def __call__(self) -> float:
        return self.t


# ---------------------------------------------------------------- the deadline
def test_fixed_margin_regression_a_long_unit_is_not_started():
    """HIGH (first project's review): a fixed 30-minute margin let SLURM kill a long unit mid-way."""
    now = 1_000_000.0
    assert not should_stop(600.0, now + 1800, now)      # 600 s x 1.25 = 750 s fits in 30 min
    assert should_stop(1500.0, now + 1800, now)         # 1500 s x 1.25 = 1875 s does not


@pytest.mark.parametrize("last, left, stop", [
    (0.0, 121.0, False), (0.0, 119.0, True),            # no wall time known yet: at least 120 s
    (96.0, 121.0, False), (96.0, 119.0, True),          # 1.25 x 96 = 120 s: the floor still rules
    (100.0, 126.0, False), (100.0, 124.0, True),        # 1.25 x 100 = 125 s
    (3600.0, 4501.0, False), (3600.0, 4499.0, True),    # an hour-long unit needs 75 minutes
    (-5.0, 121.0, False),                               # a clock glitch counts as 0
])
def test_adaptive_margin(last, left, stop):
    now = 5000.0
    assert should_stop(last, now + left, now) is stop


def test_no_deadline_never_stops():
    assert should_stop(1e9, None, 0.0) is False


def test_deadline_keeps_a_reserve_for_teardown_and_resubmission():
    assert deadline(600, end=10_000.0) == 9_400.0
    assert deadline(600, end=None) is None
    assert deadline() is None                            # outside SLURM


def test_end_time_prefers_slurm_job_end_time(monkeypatch):
    t = int(time.time()) + 3600
    monkeypatch.setenv("SLURM_JOB_END_TIME", str(t))
    assert end_time() == float(t)


@pytest.fixture
def scontrol(tmp_path, monkeypatch):
    """make(end_field) installs a stub scontrol for job 4242; returns the file where it records its
    arguments and whether it saw conda's LD_LIBRARY_PATH."""
    bins = tmp_path / "bin"
    bins.mkdir()
    seen = tmp_path / "scontrol_seen.txt"

    def make(end_field: str) -> Path:
        _stub(bins / "scontrol", f'#!/bin/sh\necho "args=$* LD=${{LD_LIBRARY_PATH-unset}}" > "{seen}"\n'
                                 f'echo "JobId=$4 JobName=p-chain JobState=RUNNING StartTime=2026-10-27T07:35:12 '
                                 f'{end_field} Deadline=N/A"\n')
        monkeypatch.setenv("PATH", f"{bins}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("SLURM_JOB_ID", "4242")
        monkeypatch.setenv("LD_LIBRARY_PATH", "/conda/env/lib")
        return seen

    return make


def test_end_time_falls_back_to_scontrol_without_condas_libraries(scontrol):
    seen = scontrol("EndTime=2026-10-27T11:35:12")
    assert end_time() == time.mktime(time.strptime("2026-10-27T11:35:12", "%Y-%m-%dT%H:%M:%S"))
    assert seen.read_text().strip() == "args=show job -o 4242 LD=unset"


def test_a_stale_slurm_job_end_time_is_ignored(scontrol, monkeypatch):
    scontrol("EndTime=2026-10-27T11:35:12")
    monkeypatch.setenv("SLURM_JOB_END_TIME", str(int(time.time()) - 60))     # in the past: not this job's
    assert end_time() == time.mktime(time.strptime("2026-10-27T11:35:12", "%Y-%m-%dT%H:%M:%S"))


def test_end_time_unknown_or_unavailable_is_none(scontrol, monkeypatch, tmp_path):
    scontrol("EndTime=Unknown")
    assert end_time() is None
    monkeypatch.setenv("PATH", str(tmp_path / "no_such_dir"))                 # no scontrol at all
    assert end_time() is None
    monkeypatch.delenv("SLURM_JOB_ID")
    assert end_time() is None


# ---------------------------------------------------------------- markers, resume, the pointer
def _units(run: Path, n: int, walls: dict | None = None) -> None:
    for k in range(n):
        d = unit_dir(run, k)
        d.mkdir(parents=True)
        (d / "data.txt").write_text(str(k))
        mark_complete(d, {"wall_s": (walls or {}).get(k, 1.0)})


def test_mark_complete_is_atomic_and_records_stats(tmp_path):
    d = tmp_path / "unit_0000"
    d.mkdir()
    assert is_complete(d) is None
    rec = mark_complete(d, {"wall_s": 12.5, "items": 3})
    assert rec["complete"] is True and is_complete(d)["items"] == 3 and is_complete(d)["wall_s"] == 12.5
    assert [p.name for p in d.iterdir()] == [MARKER]               # no temporary file left behind
    with pytest.raises(FileNotFoundError):
        mark_complete(tmp_path / "unit_0001")


@pytest.mark.parametrize("text", ['{"complete": tr', '{"complete": false}', "[1, 2]", ""])
def test_half_written_or_foreign_markers_do_not_count(tmp_path, text):
    d = tmp_path / "unit_0000"
    d.mkdir()
    (d / MARKER).write_text(text)
    assert is_complete(d) is None and latest_complete(tmp_path) is None


def test_resume_skips_an_incomplete_newest_unit(tmp_path):
    _units(tmp_path, 3)
    (tmp_path / "unit_0003").mkdir()                                # a job was killed in unit 3
    (tmp_path / "unit_0003" / "data.txt").write_text("partial")
    (tmp_path / "unit_0007.partial-20261027T000000-1").mkdir()      # set aside earlier: ignored
    (tmp_path / "unit_x").mkdir()
    (tmp_path / "notes.txt").write_text("x")
    os.symlink("unit_0002", tmp_path / "unit_0009")                 # a symlink is never a unit
    assert latest_complete(tmp_path) == 2
    assert latest_complete(tmp_path, prefix="gen") is None
    assert latest_complete(tmp_path / "missing") is None


def test_latest_pointer_is_never_missing_while_it_moves(tmp_path):
    _units(tmp_path, 3)
    publish_latest(tmp_path, unit_dir(tmp_path, 0))
    stop, misses = threading.Event(), []

    def reader():
        while not stop.is_set():
            try:
                os.readlink(tmp_path / "latest")
            except FileNotFoundError:
                misses.append(1)

    t = threading.Thread(target=reader)
    t.start()
    try:
        for i in range(300):
            publish_latest(tmp_path, unit_dir(tmp_path, i % 3))
    finally:
        stop.set()
        t.join()
    assert not misses, f"the pointer was missing {len(misses)} times"
    assert os.readlink(tmp_path / "latest") == "unit_0002"         # relative: the run directory can move
    assert (tmp_path / "latest" / "data.txt").read_text() == "2"
    assert not list(tmp_path.glob(".latest.tmp*"))


def test_a_failed_pointer_update_leaves_the_old_pointer(tmp_path, monkeypatch):
    _units(tmp_path, 2)
    publish_latest(tmp_path, unit_dir(tmp_path, 0))

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(chain.os, "replace", boom)
    with pytest.raises(OSError):
        publish_latest(tmp_path, unit_dir(tmp_path, 1))
    monkeypatch.undo()
    assert os.readlink(tmp_path / "latest") == "unit_0000"
    assert not list(tmp_path.glob(".latest.tmp*"))


def test_the_pointer_never_names_an_incomplete_unit(tmp_path):
    (tmp_path / "unit_0000").mkdir()
    with pytest.raises(ValueError):
        publish_latest(tmp_path, tmp_path / "unit_0000")
    assert not (tmp_path / "latest").is_symlink()


def test_done_and_stop_files(tmp_path):
    assert stop_file(tmp_path) is None
    request_stop(tmp_path, "pause for review")
    assert stop_file(tmp_path) == "STOP" and (tmp_path / "STOP").read_text() == "pause for review\n"
    mark_done(tmp_path, "max_units=3 reached")
    assert stop_file(tmp_path) == "DONE"                                # DONE wins


# ---------------------------------------------------------------- run_units
def _recording_work(seen: list):
    def work(k, out, prev):
        assert out.is_dir() and not list(out.iterdir())                 # every unit gets a fresh directory
        (out / "data.txt").write_text(f"{k} after {prev.name if prev else None}")
        seen.append(k)
        return {"items": k * 10}
    return work


def test_a_run_resumes_and_ends_with_done(tmp_path):
    seen = []
    assert run_units(tmp_path, _recording_work(seen), 3, end=None, **QUIET) == "max_units"
    assert seen == [0, 1, 2] and latest_complete(tmp_path) == 2
    assert (tmp_path / "DONE").read_text().startswith("max_units=3")
    assert os.readlink(tmp_path / "latest") == "unit_0002"
    assert (tmp_path / "unit_0002" / "data.txt").read_text() == "2 after unit_0001"
    rec = is_complete(tmp_path / "unit_0001")
    assert rec["items"] == 10 and rec["unit"] == 1 and "wall_s" in rec
    again = []
    assert run_units(tmp_path, _recording_work(again), 3, end=None, **QUIET) == "DONE" and again == []


def test_a_bounded_smoke_run_writes_done_so_it_never_chains(tmp_path):
    """HIGH (first project's review): a 5-generation smoke run never wrote DONE and would have
    chained 23.5-hour GPU jobs all the way to the full run's length."""
    assert run_units(tmp_path, lambda k, o, p: None, 2, end=time.time() + 7200, **QUIET) == "max_units"
    assert stop_file(tmp_path) == "DONE"
    with pytest.raises(ValueError):
        run_units(tmp_path / "unbounded", lambda k, o, p: None, 0, end=None, **QUIET)


def test_a_unit_killed_midway_is_redone_and_its_partial_files_are_kept(tmp_path):
    def crashy(k, out, prev):
        (out / "data.txt").write_text("partial")
        if k == 2:
            raise RuntimeError("killed")

    with pytest.raises(RuntimeError):
        run_units(tmp_path, crashy, 4, end=None, **QUIET)
    assert latest_complete(tmp_path) == 1 and os.readlink(tmp_path / "latest") == "unit_0001"
    assert is_complete(tmp_path / "unit_0002") is None and stop_file(tmp_path) is None
    seen = []
    assert run_units(tmp_path, _recording_work(seen), 4, end=None, **QUIET) == "max_units"
    assert seen == [2, 3]
    aside = list(tmp_path.glob("unit_0002.partial-*"))
    assert len(aside) == 1 and (aside[0] / "data.txt").read_text() == "partial"
    assert (tmp_path / "unit_0002" / "data.txt").read_text() == "2 after unit_0001"


def test_time_budget_returns_for_the_next_link_without_done(tmp_path):
    clk = Clock(1_000_000.0)

    def work(k, out, prev):
        clk.t += 600.0                                   # every unit takes 10 minutes

    end = clk.t + 600.0 + 2000.0                         # 2,000 s usable after the 600 s reserve
    why = run_units(tmp_path, work, 100, end=end, reserve_s=600.0, clock=clk, **QUIET)
    # unit 0 needs 120 s; units 1 and 2 need 750 s (1.25 x 600) and fit; unit 3 would end past the deadline
    assert why == "time_budget" and latest_complete(tmp_path) == 2
    assert stop_file(tmp_path) is None                   # the job script resubmits
    assert is_complete(unit_dir(tmp_path, 2))["wall_s"] == 600.0


def test_a_resumed_link_sizes_its_first_unit_from_the_marker(tmp_path):
    """1,250 s needed (1.25 x the marker's 1,000 s), 1,300 s left: unit 1 runs, unit 2 does not.
    With 1,000 s left the same marker stops the link before any unit (the no_progress test)."""
    _units(tmp_path, 1, walls={0: 1000.0})
    clk, called = Clock(2_000_000.0), []

    def work(k, out, prev):
        called.append(k)
        clk.t += 1000.0

    why = run_units(tmp_path, work, 10, end=clk.t + 600.0 + 1300.0, clock=clk, **QUIET)
    assert why == "time_budget" and called == [1] and latest_complete(tmp_path) == 1


def test_no_progress_writes_stop_so_a_chain_cannot_loop_forever(tmp_path):
    _units(tmp_path, 1, walls={0: 1000.0})                # this run's units take ~1,000 s
    clk, called = Clock(2_000_000.0), []
    why = run_units(tmp_path, lambda k, o, p: called.append(k), 10, end=clk.t + 600.0 + 1000.0, clock=clk, **QUIET)
    assert why == "no_progress" and not called
    assert stop_file(tmp_path) == "STOP" and "no_progress" in (tmp_path / "STOP").read_text()
    assert latest_complete(tmp_path) == 0


def test_stop_pauses_before_the_next_unit(tmp_path):
    request_stop(tmp_path, "human review")
    called = []
    assert run_units(tmp_path, lambda k, o, p: called.append(k), 5, end=None, **QUIET) == "STOP"
    assert not called and not (tmp_path / "DONE").exists()          # STOP is a pause, not DONE


def test_a_stop_touched_during_a_unit_lets_that_unit_finish(tmp_path):
    def work(k, out, prev):
        if k == 1:
            (tmp_path / "STOP").write_text("human\n")

    assert run_units(tmp_path, work, 5, end=None, **QUIET) == "STOP"
    assert latest_complete(tmp_path) == 1 and not (tmp_path / "DONE").exists()


def test_units_can_be_named_for_the_project(tmp_path):
    run_units(tmp_path, lambda k, o, p: None, 2, end=None, prefix="gen", **QUIET)
    assert (tmp_path / "gen_0001" / MARKER).exists() and latest_complete(tmp_path, prefix="gen") == 1
    assert latest_complete(tmp_path) is None


def test_demo_controller(tmp_path, capsys):
    assert chain.main(["--run-dir", str(tmp_path / "r"), "--max-units", "2", "--unit-seconds", "0",
                       "--server", "http://127.0.0.1:9", "--model", "m"]) == 0
    assert "chain demo stopped: max_units" in capsys.readouterr().out
    assert json.loads((tmp_path / "r" / "unit_0001" / "unit.json").read_text()) == {"unit": 1, "after": "unit_0000"}


# ---------------------------------------------------------------- jobs/chained_template.sbatch
def test_template_checks_done_and_stop_before_it_loads_a_model():
    s = TEMPLATE.read_text()
    assert s.index("if why=$(stopped)") < s.index("MODE=serve source scripts/job_env.sh") \
        < s.index("source scripts/serve_vllm.sh")
    m = re.search(r"^SELF=(\S+)$", s, re.M)
    assert m and (ROOT / m.group(1)).resolve() == TEMPLATE.resolve(), "SELF must name this file"
    resubmit = [line for line in s.splitlines() if "sbatch_guard.sh" in line and not line.lstrip().startswith("#")]
    assert len(resubmit) == 1 and resubmit[0].lstrip().startswith("slurm scripts/sbatch_guard.sh ")
    assert "--dependency=afterany:" in resubmit[0]
    assert "--job-name" not in resubmit[0] and " -J" not in resubmit[0], "the guard requires the project prefix"
    assert re.search(r"^#SBATCH --job-name=\S+-chain$", s, re.M)
    assert "/scratch1" not in "\n".join(line for line in s.splitlines() if not line.startswith("#")), \
        "paths come from kit.env"


@pytest.fixture
def fake_clone(tmp_path):
    """run(*args, **env) runs the real template in a clone holding the real kit.env loader and the real
    `slurm` helper, with fakes for job_env.sh, serve_vllm.sh, the guard, squeue and the controller."""
    clone, scratch, calls = tmp_path / "clone", tmp_path / "scratch", tmp_path / "calls.txt"
    (clone / "jobs").mkdir(parents=True)
    (clone / "scripts").mkdir()
    shutil.copy(TEMPLATE, clone / "jobs" / TEMPLATE.name)
    shutil.copy(ROOT / "scripts" / "_kit_env.sh", clone / "scripts" / "_kit_env.sh")
    (clone / "kit.env").write_text(f"KIT_PROJECT=demo\nKIT_CLUSTER_USER=tester\nKIT_ACCOUNT=acct\n"
                                   f"KIT_CLUSTER_PATH={clone}\nKIT_CLUSTER_SCRATCH={scratch}\n")
    slurm_helper = next(line for line in (ROOT / "scripts" / "job_env.sh").read_text().splitlines()
                        if line.startswith("slurm()"))
    (clone / "scripts" / "job_env.sh").write_text(
        '. "$(dirname "${BASH_SOURCE[0]}")/_kit_env.sh"\n'
        f'echo "job_env MODE=$MODE" >> "{calls}"\n'
        f'PY="{tmp_path / "fakepy"}"\n'
        "model_rev() { echo rev0; }\n"
        f'stop_vllm() {{ echo stop_vllm >> "{calls}"; }}\n' + slurm_helper + "\n")
    (clone / "scripts" / "serve_vllm.sh").write_text(
        f'echo "serve $1 tp=$TP" >> "{calls}"\nexport VLLM_URL=http://127.0.0.1:9\n')
    _stub(clone / "scripts" / "sbatch_guard.sh",
          f'#!/bin/sh\necho "guard LD=${{LD_LIBRARY_PATH-unset}} $*" >> "{calls}"\nexit ${{FAKE_GUARD_RC:-0}}\n')
    bins = tmp_path / "bin"
    bins.mkdir()
    _stub(bins / "squeue", f'#!/bin/sh\necho "squeue LD=${{LD_LIBRARY_PATH-unset}} $*" >> "{calls}"\necho 4:00:00\n')
    _stub(tmp_path / "fakepy", f"""#!/bin/sh
echo "py $*" >> "{calls}"
while [ $# -gt 0 ]; do [ "$1" = --run-dir ] && RUN="$2"; shift; done
case "$FAKE_CONTROLLER" in
  done) echo "max_units reached" > "$RUN/DONE";;
  stop) echo "paused" > "$RUN/STOP";;
  crash) exit 3;;
esac
exit 0
""")

    def run(*args, **env):
        e = dict(os.environ, SLURM_SUBMIT_DIR=str(clone), SLURM_JOB_ID="4242", MODULE="mypkg.controller",
                 LD_LIBRARY_PATH="/conda/env/lib", PATH=f"{bins}{os.pathsep}{os.environ['PATH']}")
        for k, v in env.items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        if calls.exists():
            calls.unlink()
        p = subprocess.run(["bash", str(clone / "jobs" / TEMPLATE.name), *args], cwd=clone, env=e,
                           capture_output=True, text=True, timeout=120)
        p.calls = calls.read_text().splitlines() if calls.exists() else []
        p.run_dir = scratch / "runs" / (args[0] if args else "")
        return p

    return run


def test_template_resubmits_through_the_guard_without_condas_libraries(fake_clone):
    p = fake_clone("run1", "--max-units", "3")
    assert p.returncode == 0, p.stdout + p.stderr
    assert "job_env MODE=serve" in p.calls and "serve Qwen/Qwen3-VL-8B-Instruct tp=1" in p.calls
    py = next(line for line in p.calls if line.startswith("py "))
    assert py == (f"py -m mypkg.controller --run-dir {p.run_dir} --server http://127.0.0.1:9 "
                  "--model Qwen/Qwen3-VL-8B-Instruct --max-units 3")
    assert "squeue LD=unset -h -j 4242 -o %l" in p.calls
    assert p.calls[-1] == ("guard LD=unset --dependency=afterany:4242 --time=4:00:00 "
                           "jobs/chained_template.sbatch run1 --max-units 3")
    assert "CHAIN_JOB_DONE" in p.stdout


@pytest.mark.parametrize("name", ["DONE", "STOP"])
def test_a_stopped_run_exits_before_loading_anything(fake_clone, tmp_path, name):
    run = tmp_path / "scratch" / "runs" / "run1"
    run.mkdir(parents=True)
    (run / name).write_text("finished\n")
    p = fake_clone("run1")
    assert p.returncode == 0 and "nothing to do" in p.stdout, p.stdout + p.stderr
    assert p.calls == []                     # no env, no model, no controller, no resubmission


@pytest.mark.parametrize("behaviour", ["done", "stop"])
def test_no_resubmission_after_done_or_stop(fake_clone, behaviour):
    p = fake_clone("run1", FAKE_CONTROLLER=behaviour)
    assert p.returncode == 0 and "not resubmitting" in p.stdout, p.stdout + p.stderr
    assert not any(line.startswith(("guard", "squeue")) for line in p.calls)


def test_a_crash_never_chains(fake_clone):
    p = fake_clone("run1", FAKE_CONTROLLER="crash")
    assert p.returncode != 0 and not any(line.startswith("guard") for line in p.calls)


def test_a_guard_refusal_ends_the_chain_loudly(fake_clone):
    p = fake_clone("run1", FAKE_GUARD_RC="1")
    assert p.returncode == 1 and "the chain stops here" in p.stdout


def test_the_template_refuses_bad_input_before_doing_anything(fake_clone):
    for bad in ("../escape", ".hidden", "a b"):
        p = fake_clone(bad)
        assert p.returncode == 2 and p.calls == [], bad
    p = fake_clone("run1", MODULE=None)
    assert p.returncode != 0 and p.calls == []


def test_the_demo_controller_runs_a_chain_end_to_end(fake_clone, tmp_path):
    """The real kit.chain demo as MODULE: it writes DONE at max_units, so the template stops."""
    _stub(tmp_path / "fakepy", f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    env = {"PYTHONPATH": str(ROOT / "src"), "MODULE": "kit.chain", "SLURM_JOB_END_TIME": str(int(time.time()) + 7200)}
    p = fake_clone("demo", "--max-units", "2", "--unit-seconds", "0", **env)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "chain demo stopped: max_units" in p.stdout and "not resubmitting" in p.stdout
    assert os.readlink(p.run_dir / "latest") == "unit_0001" and (p.run_dir / "DONE").exists()
    again = fake_clone("demo", "--max-units", "2", **env)
    assert again.returncode == 0 and "nothing to do" in again.stdout and again.calls == []


def test_the_real_guard_accepts_the_resubmission_and_costs_one_link(tmp_path):
    """The template's directives and resubmission line parse in scripts/sbatch_guard.sh, and its
    'Cost:' header matches the guard's projection: 28 SU/min x 240 min = 6,720 SU."""
    clone = tmp_path / "clone"
    (clone / "jobs").mkdir(parents=True)
    shutil.copytree(ROOT / "scripts", clone / "scripts")
    s = TEMPLATE.read_text().replace("/scratch1/%u/", f"{tmp_path}/scratch/%u/")     # a log dir it can create here
    (clone / "jobs" / TEMPLATE.name).write_text(s)
    job_name = re.search(r"^#SBATCH --job-name=(\S+)$", s, re.M).group(1)
    budget = tmp_path / "budget.yaml"
    budget.write_text("max_project_sus: 250000\nmax_concurrent_jobs: 8\nmax_gpu_nodes_per_job: 2\n"
                      "max_job_hours: 47.5\nwarn_at_fraction: 0.7\nproject_start_date: \"2026-10-26\"\n"
                      f"account: \"acct\"\njob_name_prefix: \"{job_name[:job_name.rindex('-') + 1]}\"\n")
    bins = tmp_path / "bin"
    bins.mkdir()
    submitted = tmp_path / "submitted.txt"
    for tool in ("sacct", "squeue"):
        _stub(bins / tool, "#!/bin/sh\nexit 0\n")                   # nothing used, nothing queued
    _stub(bins / "sbatch", f'#!/bin/sh\necho "$@" > "{submitted}"\necho "Submitted batch job 4243"\n')
    env = dict(os.environ, BUDGET_FILE=str(budget), GUARD_LOG=str(tmp_path / "submissions.log"),
               SACCT_BIN=str(bins / "sacct"), SQUEUE_BIN=str(bins / "squeue"), SBATCH_BIN=str(bins / "sbatch"),
               PYTHON_BIN=sys.executable, USER="tester", TMPDIR=str(tmp_path))
    p = subprocess.run(["bash", "scripts/sbatch_guard.sh", "--dependency=afterany:4242", "--time=4:00:00",
                        "jobs/chained_template.sbatch", "run1", "--max-units", "3"],
                       cwd=clone, env=env, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "projected_max=6720.0 SU" in p.stdout
    assert submitted.read_text().split() == ["--account=acct", "--dependency=afterany:4242", "--time=4:00:00",
                                             "jobs/chained_template.sbatch", "run1", "--max-units", "3"]
