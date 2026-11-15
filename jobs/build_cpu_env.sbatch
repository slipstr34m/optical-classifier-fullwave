#!/bin/bash
#SBATCH --job-name=optical-classifier-fullwave-cpu-env
#SBATCH --partition=main
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --mem=16G
#SBATCH --time=00:45:00
#SBATCH --output=/scratch1/%u/optical-classifier-fullwave/logs/%x-%j.out
# Builds (or updates) the project's CPU conda env from environment.yml at $KIT_CLUSTER_CPU_ENV.
# Env building is real work: never on a login node. Package caches go to scratch.
# Cost: 4 CPU + 4 (16 GB) = 8 SU/min -> at most 360 SU.
#   scripts/remote.sh 'scripts/sbatch_guard.sh jobs/build_cpu_env.sbatch'
set -euo pipefail
export PYTHONUNBUFFERED=1
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
. scripts/_kit_env.sh
export CONDA_PKGS_DIRS=$KIT_CLUSTER_SCRATCH_ROOT/conda_pkgs PIP_CACHE_DIR=$KIT_CLUSTER_SCRATCH_ROOT/pip_cache
module purge; module load usc >/dev/null 2>&1 || true; module load "$KIT_CONDA_MODULE"
eval "$(conda shell.bash hook)"
mkdir -p "$(dirname "$KIT_CLUSTER_CPU_ENV")" "$KIT_CLUSTER_SCRATCH/logs" "$KIT_CLUSTER_ARTIFACTS"
echo "job=$SLURM_JOB_ID node=$(hostname) repo=$(git rev-parse --short HEAD) env=$KIT_CLUSTER_CPU_ENV"
if [ -x "$KIT_CLUSTER_CPU_ENV/bin/python" ]; then
  timeout 40m conda env update -p "$KIT_CLUSTER_CPU_ENV" -f environment.yml --prune
else
  timeout 40m conda env create -y -p "$KIT_CLUSTER_CPU_ENV" -f environment.yml
fi
conda activate "$KIT_CLUSTER_CPU_ENV"
"$CONDA_PREFIX/bin/python" -m pip list --format=freeze | grep -viE "^(pip|setuptools|wheel)=" | sort > "$KIT_CLUSTER_SCRATCH/logs/pins-cpu-$SLURM_JOB_ID.txt"
echo "pins: $KIT_CLUSTER_SCRATCH/logs/pins-cpu-$SLURM_JOB_ID.txt"; du -sh "$KIT_CLUSTER_CPU_ENV"
echo "CPU_ENV_OK"
