#!/bin/bash
#SBATCH --job-name=optical-classifier-fullwave-bench
#SBATCH --partition=main
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=64
#SBATCH --mem=64G
#SBATCH --time=00:20:00
#SBATCH --output=/scratch1/%u/optical-classifier-fullwave/logs/%x-%j.out
# Strong-scaling sweep for the CSCI 596 "concepts applied" section: the same task at WORKERS = 64..1 in
# ONE allocation (same node for every point). Stats land in $KIT_CLUSTER_ARTIFACTS/scaling/ for
# scripts/pull_artifacts.sh all, then scripts/scaling_study.py makes the CSV + plot.
# TASK = module:function called as f(i) (default: a toy CPU task). Low worker counts use a tenth of N.
# Cost: 64 CPU + 16 (64 GB) = 80 SU/min -> at most 1,600 SU. Size N so the sweep fits (it is 2^k long).
#   scripts/remote.sh 'TASK=mypkg.tasks:work scripts/sbatch_guard.sh jobs/bench_scaling.sbatch 1000'
set -euo pipefail
N=${1:-1000}; TASK=${TASK:-kit.bench:demo_task}; WORKERS=${WORKERS:-"64 32 16 8 4 2 1"}
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
MODE=cpu source scripts/job_env.sh
OUT=$KIT_CLUSTER_SCRATCH/bench/$SLURM_JOB_ID
mkdir -p "$KIT_CLUSTER_ARTIFACTS/scaling"
lscpu | grep -E "Model name|^CPU\(s\)|Thread" || true
for W in $WORKERS; do
  [ "$W" -le "${SLURM_CPUS_PER_TASK:-64}" ] || continue
  n=$N; [ "$W" -le 2 ] && n=$(( N / 10 ))
  echo "=== workers=$W n=$n ==="
  "$PY" -m kit.bench --task "$TASK" --n "$n" --workers "$W" --out "$OUT/w$W"
  cp "$OUT/w$W/stats.json" "$KIT_CLUSTER_ARTIFACTS/scaling/bench_${SLURM_JOB_ID}_w$W.json"
done
echo "BENCH_DONE"
