#!/bin/bash
#SBATCH --job-name=optical-classifier-fullwave-smoke
#SBATCH --partition=debug
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --mem=8G
#SBATCH --time=00:15:00
#SBATCH --output=/scratch1/%u/optical-classifier-fullwave/logs/%x-%j.out
# Phase-0 oracle: the project's own test suite passes on a compute node, in the cluster env.
# Cost: 4 CPU + 2 (8 GB) = 6 SU/min -> at most 90 SU.
#   scripts/remote.sh 'scripts/sbatch_guard.sh jobs/smoke_cpu.sbatch'
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
MODE=cpu source scripts/job_env.sh
echo "== compute-node network (for the record) =="
"$PY" -c "import urllib.request as u; print('huggingface.co', u.urlopen('https://huggingface.co', timeout=20).status)" || echo "no outbound network"
"$PY" -m pytest tests/ -x -q -p no:cacheprovider
echo "SMOKE_OK"
