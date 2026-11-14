# job_env.sh — source at the top of EVERY job, after `set -euo pipefail` and `cd` to the clone:
#
#   cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
#   MODE=serve source scripts/job_env.sh     # MODE=cpu (default) -> $KIT_CLUSTER_CPU_ENV, MODE=serve -> the
#                                            # project's vLLM env (+ the CPU env's bin/ last on PATH for binaries)
#
# Gives the job: modules + the conda env, $PY = that env's own interpreter (never a bare `python`: one
# job once ran miniforge's base interpreter), an offline Hugging Face cache, unbuffered logs, bounded
# BLAS threads, the scratch/artifact dirs, and helpers:
#   model_rev <repo>   the cached revision of a model (log it next to every result)
#   stop_vllm          kill the server(s) started by serve_vllm*.sh
#   slurm <cmd...>     run SLURM tools / system binaries WITHOUT conda's LD_LIBRARY_PATH (conda's libcurl
#                      broke /usr/bin/curl inside jobs; the same can bite squeue/sbatch)
. "$(dirname "${BASH_SOURCE[0]}")/_kit_env.sh"
export PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=${OPENBLAS_NUM_THREADS:-4}
export HF_HOME=$KIT_CLUSTER_HF_HOME HF_HUB_OFFLINE=${HF_HUB_OFFLINE:-1} HF_HUB_DISABLE_TELEMETRY=1
export CONDA_PKGS_DIRS=$KIT_CLUSTER_SCRATCH_ROOT/conda_pkgs PIP_CACHE_DIR=$KIT_CLUSTER_SCRATCH_ROOT/pip_cache
module purge; module load usc >/dev/null 2>&1 || true; module load "$KIT_CONDA_MODULE"
eval "$(conda shell.bash hook)"
if [ "${MODE:-cpu}" = "serve" ]; then _ENV=$KIT_CLUSTER_SERVE_ENV; else _ENV=$KIT_CLUSTER_CPU_ENV; fi
conda activate "$_ENV"
PY="$CONDA_PREFIX/bin/python"; [ -x "$PY" ] || { echo "env python missing at $PY (build the env first)"; exit 3; }
# serve mode: executables the vLLM env lacks (ffmpeg, resvg, ...) come from the CPU env, LAST on PATH so
# the serve env's python/pip always win (conda binaries carry their own RPATH: no activation needed)
if [ "${MODE:-cpu}" = "serve" ] && [ -d "$KIT_CLUSTER_CPU_ENV/bin" ]; then export PATH="$PATH:$KIT_CLUSTER_CPU_ENV/bin"; fi
mkdir -p "$KIT_CLUSTER_SCRATCH/logs" "$KIT_CLUSTER_ARTIFACTS"
echo "interpreter: $PY ($("$PY" -c "import sys; print(sys.version.split()[0])")) | job=${SLURM_JOB_ID:-} node=$(hostname) repo=$(git rev-parse --short HEAD)"
model_rev() { local b="$HF_HOME/hub/models--${1//\//--}"; [ -f "$b/refs/main" ] && cat "$b/refs/main" || basename "$(ls -d "$b"/snapshots/* 2>/dev/null | head -1)"; }
stop_vllm() { for p in ${VLLM_PID:-} ${VLLM_PIDS:-}; do kill "$p" 2>/dev/null || true; done; sleep 5; }
slurm() { env -u LD_LIBRARY_PATH "$@"; }
