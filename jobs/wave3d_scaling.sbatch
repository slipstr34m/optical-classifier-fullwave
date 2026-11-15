#!/bin/bash
#SBATCH --job-name=carved-light-scaling
#SBATCH --partition=main
#SBATCH --nodes=1
#SBATCH --ntasks=64
#SBATCH --cpus-per-task=1
#SBATCH --mem=48G
#SBATCH --constraint=epyc-7513
#SBATCH --time=00:30:00
#SBATCH --output=/scratch1/%u/carved-light/logs/%x-%j.out
# Strong and weak scaling of solver/wave3d on one node (all points in ONE allocation, same node).
#   strong: the same problem (device a0, r=6, 6.9e7 cells) on 1..64 ranks
#   weak:   r = 4, 8, 16 on 1, 8, 64 ranks: 8x the cells for 8x the ranks
# Cost: 64 CPU + 12 (48 GB) = 76 SU/min -> at most 2,280 SU.
#   scripts/remote.sh 'scripts/sbatch_guard.sh jobs/wave3d_scaling.sbatch'
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
. scripts/_kit_env.sh
module purge; module load usc
BUILD=$KIT_CLUSTER_SCRATCH/build/$(git rev-parse --short HEAD); mkdir -p "$BUILD" "$KIT_CLUSTER_ARTIFACTS/scaling"
mpicc -O3 -march=native -ffast-math -fno-finite-math-only -std=c11 -o "$BUILD/wave3d" solver/wave3d.c -lm
lscpu | grep -E "Model name|^CPU\(s\)|Thread|Socket" || true
mpicc --version | head -1; mpirun --version | head -1
OUT=$KIT_CLUSTER_SCRATCH/scaling/$SLURM_JOB_ID; mkdir -p "$OUT"
DEV=devices/a0.bin
LAUNCH=${LAUNCH:-"mpirun -np"}
for NP in 64 32 16 8 4 2 1; do
  echo "=== strong np=$NP ==="
  $LAUNCH $NP "$BUILD/wave3d" --dev $DEV --pixel 97 --r 6 --settle 4 --volume 0 --out "$OUT/strong_np$NP"
  cp "$OUT/strong_np$NP.json" "$KIT_CLUSTER_ARTIFACTS/scaling/strong_${SLURM_JOB_ID}_np$NP.json"
done
for PAIR in "4 1" "8 8" "16 64"; do
  set -- $PAIR
  echo "=== weak r=$1 np=$2 ==="
  $LAUNCH $2 "$BUILD/wave3d" --dev $DEV --pixel 97 --r $1 --settle 1 --window 1 --volume 0 --out "$OUT/weak_r$1_np$2"
  cp "$OUT/weak_r$1_np$2.json" "$KIT_CLUSTER_ARTIFACTS/scaling/weak_${SLURM_JOB_ID}_r$1_np$2.json"
done
echo "SCALING_DONE"
