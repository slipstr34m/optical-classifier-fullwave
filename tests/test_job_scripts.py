"""Static hygiene checks on the SLURM job scripts and shell helpers — each rule is a lesson from a
failed job (see LESSONS.md): logs go to scratch, every job goes through the budget guard, jobs never
write into the clone, GPU jobs serve pre-fetched weights offline, no credentials ever."""
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
JOBS = sorted((ROOT / "jobs").glob("*.sbatch"))
SHELL = sorted((ROOT / "scripts").glob("*.sh")) + [p for p in [ROOT / "bootstrap.sh"] if p.exists()]   # projects have no bootstrap.sh


@pytest.mark.parametrize("job", JOBS, ids=[j.name for j in JOBS])
def test_job_script_hygiene(job):
    s = job.read_text()
    assert s.startswith("#!/bin/bash")
    assert re.search(r"#SBATCH --output=/scratch1/%u/[^/]+/logs/%x-%j\.out", s), "logs go to scratch/<project>/logs"
    assert "set -euo pipefail" in s
    assert "sbatch_guard.sh" in s, "the header shows how to submit through the guard"
    assert re.search(r"Cost: .*SU", s), "the header states the job's worst-case SU cost"
    assert "scripts/job_env.sh" in s or "scripts/_kit_env.sh" in s, "paths come from kit.env"
    for m in re.finditer(r"[\"' ]artifacts/", s):
        line = s[s.rfind("\n", 0, m.start()) + 1: s.find("\n", m.end())]
        assert line.lstrip().startswith("#") or "KIT_CLUSTER_ARTIFACTS" in line, f"{job.name} writes into the clone: {line}"
    assert not re.search(r"(HF_TOKEN|hf auth login|OPENAI_API_KEY|GEMINI_API_KEY|ANTHROPIC_API_KEY)", s), "no credentials on the cluster"
    if "--gres=gpu" in s:
        assert "MODE=serve source scripts/job_env.sh" in s, "GPU jobs use the serving env (offline HF cache)"


def test_guard_is_the_only_sbatch_caller():
    offenders = []
    for p in list((ROOT / "scripts").glob("*.sh")) + JOBS:
        if p.name == "sbatch_guard.sh":
            continue
        for line in p.read_text().splitlines():
            # a bare `sbatch ` command; "x.sbatch " (a job file name in a usage string) is not one
            if re.search(r"(^|[^_a-zA-Z/.])sbatch\s", line) and "sbatch_guard" not in line and not line.strip().startswith("#"):
                offenders.append(f"{p.name}: {line.strip()}")
    assert not offenders, offenders


@pytest.mark.parametrize("sh", SHELL, ids=[p.name for p in SHELL])
def test_shell_syntax(sh):
    assert subprocess.run(["bash", "-n", str(sh)], capture_output=True).returncode == 0


def test_job_env_sets_offline_cache_and_explicit_interpreter():
    s = (ROOT / "scripts" / "job_env.sh").read_text()
    assert "HF_HUB_OFFLINE" in s and 'PY="$CONDA_PREFIX/bin/python"' in s and "env -u LD_LIBRARY_PATH" in s


def test_vllm_launch_has_the_hard_won_flags():
    s = (ROOT / "scripts" / "_vllm_common.sh").read_text() + (ROOT / "scripts" / "serve_vllm.sh").read_text()
    for needle in ("VLLM_USE_FLASHINFER_SAMPLER", "--api-key", "--served-model-name", "resolve_snapshot", "VLLM_BASE_PORT"):
        assert needle in s, needle
    assert "--disable-log-requests" not in s, "removed in vLLM 0.32: the server refuses to start"
    assert "curl" not in s.split("vllm_healthy()")[1], "health probe must not use the system curl inside conda"


def _kit_env_values():
    f = ROOT / "kit.env" if (ROOT / "kit.env").exists() else ROOT / "kit.env.example"
    return dict(re.findall(r"^(KIT_[A-Z_]+)=(\S*)", f.read_text(), re.M))


def test_job_log_dirs_agree_with_kit_env():
    # #SBATCH lines cannot expand variables, so each job spells out the scratch log dir: it must be the
    # one kit.env describes (cluster_setup.sh init creates it; watch_job.sh reads logs from it)
    v = _kit_env_values()
    root = v["KIT_CLUSTER_SCRATCH_ROOT"].replace(v["KIT_CLUSTER_USER"], "%u")
    want = f"{root}/{v['KIT_PROJECT']}/logs/%x-%j.out"
    for job in JOBS:
        m = re.search(r"^#SBATCH --output=(\S+)", job.read_text(), re.M)
        assert m and m.group(1) == want, f"{job.name}: --output={m.group(1) if m else None}, kit.env implies {want}"


def test_every_job_is_named_for_the_ledger():
    # the guard refuses jobs whose name lacks budget.yaml's job_name_prefix ("<project>-")
    for job in JOBS:
        assert re.search(r"^#SBATCH --job-name=optical-classifier-fullwave-\S+|^#SBATCH --job-name=" + re.escape(_kit_env_values()["KIT_PROJECT"]) + r"-\S+",
                         job.read_text(), re.M), job.name


def test_serve_env_is_per_project_with_deps_and_an_import_check():
    s = (ROOT / "jobs" / "build_serve_env.sbatch").read_text()
    code = "\n".join(l for l in s.splitlines() if not l.lstrip().startswith("#"))
    assert "--no-deps" not in code, "GPU jobs run only in the serve env, so the project's deps must be installed there"
    assert "pip install -e . -c" in code, "project deps held to the versions vLLM installed"
    assert "walk_packages" in code and "IMPORTS_OK" in code and "KIT_SERVE_BINARIES" in code
    assert re.search(r"^KIT_CLUSTER_SERVE_ENV=\S*\$KIT_PROJECT", "\n".join(f"{k}={v}" for k, v in _kit_env_values().items()), re.M), \
        "one serve env per project: editable installs into a shared env shadow each other's packages"
