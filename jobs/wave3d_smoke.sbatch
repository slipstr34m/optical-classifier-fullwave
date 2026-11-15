#!/bin/bash
#SBATCH --job-name=carved-light-wave3d-smoke
#SBATCH --partition=debug
#SBATCH --nodes=1
#SBATCH --ntasks=8
#SBATCH --cpus-per-task=1
#SBATCH --mem=8G
#SBATCH --time=00:10:00
#SBATCH --output=/scratch1/%u/carved-light/logs/%x-%j.out
# Does solver/wave3d build and run on the cluster, with which launcher, and is it bit-identical across ranks?
# Cost: 8 CPU + 2 (8 GB) = 10 SU/min -> at most 100 SU.
#   scripts/remote.sh 'scripts/sbatch_guard.sh jobs/wave3d_smoke.sbatch'
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
. scripts/_kit_env.sh
module purge; module load usc
BUILD=$KIT_CLUSTER_SCRATCH/build/$(git rev-parse --short HEAD); mkdir -p "$BUILD"
mpicc -O3 -march=native -ffast-math -fno-finite-math-only -std=c11 -o "$BUILD/wave3d" solver/wave3d.c -lm || exit 1
lscpu | grep -E "Model name|^CPU\(s\)|Thread|Socket"; mpicc --version | head -1; mpirun --version | head -1
OUT=$KIT_CLUSTER_SCRATCH/smoke/$SLURM_JOB_ID; mkdir -p "$OUT"
ARGS="--dev devices/a0.bin --pixel 97 --r 4 --settle 4 --volume 0"
echo "=== mpirun 8 ==="; mpirun -np 8 "$BUILD/wave3d" $ARGS --out "$OUT/mpirun8" || echo "FAILED exit $?"
echo "=== srun 8 ===";   srun -n 8 "$BUILD/wave3d" $ARGS --out "$OUT/srun8" || echo "FAILED exit $?"
echo "=== srun pmix 8 ==="; srun --mpi=pmix -n 8 "$BUILD/wave3d" $ARGS --out "$OUT/pmix8" || echo "FAILED exit $?"
echo "=== mpirun 1 ==="; mpirun -np 1 "$BUILD/wave3d" $ARGS --out "$OUT/mpirun1" || echo "FAILED exit $?"
echo "=== two solves side by side, 4 ranks each (srun --exact) ==="
srun --exact -n 4 "$BUILD/wave3d" $ARGS --out "$OUT/sideA" & srun --exact -n 4 "$BUILD/wave3d" $ARGS --out "$OUT/sideB" & wait || echo "FAILED side by side"
if cmp "$OUT/mpirun8.field" "$OUT/mpirun1.field"; then echo "BIT_IDENTICAL_1_VS_8"; fi
for f in srun8 pmix8 sideA sideB; do if [ -f "$OUT/$f.field" ] && cmp "$OUT/mpirun8.field" "$OUT/$f.field"; then echo "same: $f"; fi; done
md5sum "$OUT"/*.field; cat "$OUT"/*.json
echo "SMOKE_DONE"
