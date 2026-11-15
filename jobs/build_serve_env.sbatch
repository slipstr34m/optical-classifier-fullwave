#!/bin/bash
#SBATCH --job-name=optical-classifier-fullwave-serve-env
#SBATCH --partition=main
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=32G
#SBATCH --time=01:30:00
#SBATCH --output=/scratch1/%u/optical-classifier-fullwave/logs/%x-%j.out
# Builds THIS project's vLLM serving env at $KIT_CLUSTER_SERVE_ENV (python 3.12 + vllm + torch wheels,
# which bundle their own CUDA runtime: no cuda module needed; the node driver must be new enough).
# Known-good on 2026-10-25: vllm 0.32.0, torch 2.13.0+cu130, driver 580 (Discovery A40/A100); that
# build plus one 17 GB model fetch took 1,317 s (351 SU, first project's job 13455457).
# GPU jobs run ONLY in this env (MODE=serve), so it gets the project installed WITH its declared
# dependencies (held to the versions vLLM pinned), and the build ends by importing every module of the
# project package and finding every $KIT_SERVE_BINARIES executable: a missing dependency fails here,
# in a CPU job, not in a GPU job after hours in the queue (job 13456023). One env per project: two
# projects editable-installed into one env shadow each other's `kit` package (LESSONS "serve env").
# No model downloads here (jobs/fetch_weights.sbatch does that) and no conda installs of extras:
# a conda step inside a job once hung and left a node drained. Every step has a timeout.
# Cost: 8 CPU + 8 (32 GB) = 16 SU/min -> at most 1,440 SU.
#   scripts/remote.sh 'scripts/sbatch_guard.sh jobs/build_serve_env.sbatch [vllm_version] [extra pip pkgs...]'
# Rebuild after adding a dependency to pyproject.toml (it is idempotent: existing pins are kept).
set -euo pipefail
export PYTHONUNBUFFERED=1
VLLM_VERSION=${1:-0.32.0}; shift || true
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
. scripts/_kit_env.sh
export CONDA_PKGS_DIRS=$KIT_CLUSTER_SCRATCH_ROOT/conda_pkgs PIP_CACHE_DIR=$KIT_CLUSTER_SCRATCH_ROOT/pip_cache
module purge; module load usc >/dev/null 2>&1 || true; module load "$KIT_CONDA_MODULE"
eval "$(conda shell.bash hook)"
echo "job=$SLURM_JOB_ID node=$(hostname) repo=$(git rev-parse --short HEAD) env=$KIT_CLUSTER_SERVE_ENV vllm=$VLLM_VERSION extras=$*"
mkdir -p "$(dirname "$KIT_CLUSTER_SERVE_ENV")" "$KIT_CLUSTER_SCRATCH/logs"
[ -x "$KIT_CLUSTER_SERVE_ENV/bin/python" ] || timeout 20m conda create -y -p "$KIT_CLUSTER_SERVE_ENV" python=3.12 pip
conda activate "$KIT_CLUSTER_SERVE_ENV"
PY="$CONDA_PREFIX/bin/python"
timeout 45m "$PY" -m pip install "vllm==$VLLM_VERSION" "huggingface_hub[hf_xet]" pyyaml "$@" 2>&1 | grep -vE "^\s*$|Downloading|━" | tail -15
# Prebuilt FlashInfer kernels must match flashinfer-python EXACTLY (vLLM refuses to start otherwise);
# install only an exact match, else run without them (the fallback attention backend is fine).
FI_VER=$("$PY" -c "import flashinfer; print(flashinfer.__version__)" 2>/dev/null || echo none)
timeout 10m "$PY" -m pip install "flashinfer-cubin==$FI_VER" 2>&1 | tail -1 || echo "no flashinfer-cubin==$FI_VER; continuing without"
# The project WITH its runtime dependencies (pyproject.toml), constrained to what vLLM installed so
# torch/numpy/... never move; a conflict fails the build loudly, which is the point.
CONSTRAINTS="$KIT_CLUSTER_SCRATCH/logs/serve-constraints-$SLURM_JOB_ID.txt"
"$PY" -m pip list --format=freeze | grep -E '^[A-Za-z0-9_.-]+==' | grep -viE "^${KIT_PROJECT//-/[-_]}==" > "$CONSTRAINTS"
timeout 20m "$PY" -m pip install -e . -c "$CONSTRAINTS" 2>&1 | grep -vE "^\s*$|Downloading|━" | tail -5
"$PY" -c "import torch, vllm, huggingface_hub; print('PINS vllm', vllm.__version__, 'torch', torch.__version__, 'cuda', torch.version.cuda, 'hf_hub', huggingface_hub.__version__)"
# Import check: every module of the project package and of kit/, and every binary GPU jobs call (on the
# PATH GPU jobs get: this env, then the CPU env's bin/). Import errors are collected, then the job fails.
[ -d "$KIT_CLUSTER_CPU_ENV/bin" ] && export PATH="$PATH:$KIT_CLUSTER_CPU_ENV/bin"
"$PY" - "${KIT_PROJECT//-/_}" ${KIT_SERVE_BINARIES:-} <<'PYCHK'
import importlib, pkgutil, shutil, sys
bad, n = [], 0
for top in (sys.argv[1], "kit"):
    pkg = importlib.import_module(top)
    for info in pkgutil.walk_packages(pkg.__path__, top + ".", onerror=lambda name: bad.append(f"{name}: walk failed")):
        try:
            importlib.import_module(info.name); n += 1
        except Exception as e:  # noqa: BLE001 — report every failure, not just the first
            bad.append(f"{info.name}: {type(e).__name__}: {e}")
missing = [b for b in sys.argv[2:] if not shutil.which(b)]
if bad or missing:
    print("IMPORTS_FAILED", *bad, *(f"binary not on PATH: {b}" for b in missing), sep="\n  ")
    raise SystemExit(1)
print(f"IMPORTS_OK {n} modules of {sys.argv[1]} + kit;", "binaries:", *(shutil.which(b) for b in sys.argv[2:]))
PYCHK
"$PY" -m pip list --format=freeze | sort > "$KIT_CLUSTER_SCRATCH/logs/pins-serve-$SLURM_JOB_ID.txt"
echo "pins: $KIT_CLUSTER_SCRATCH/logs/pins-serve-$SLURM_JOB_ID.txt"; du -sh "$KIT_CLUSTER_SERVE_ENV"
echo "SERVE_ENV_OK"
