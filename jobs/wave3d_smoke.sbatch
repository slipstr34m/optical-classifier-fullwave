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
echo "=== four solves side by side, 2 ranks each (srun --exact --mem per step) ==="
# Each step needs its own --mem: without it the first step takes all of the job's memory and the others wait
# their turn.  Concurrent means the elapsed time is well under the sum of the four solves.
LONG="--dev devices/a0.bin --pixel 97 --r 4 --settle 30 --volume 0"
T0=$(date +%s.%N)
for s in A B C D; do srun --exact -n 2 --mem=1500M "$BUILD/wave3d" $LONG --out "$OUT/side$s" & done
wait || echo "FAILED side by side"
T1=$(date +%s.%N)
SUM=$(cat "$OUT"/side?.json | grep -o '"wall_s": [0-9.]*' | awk '{s += $2} END {print s}')
awk -v t0="$T0" -v t1="$T1" -v sum="$SUM" 'BEGIN { el = t1 - t0; printf "side by side: elapsed %.1f s, sum of the four solves %.1f s\n", el, sum;
  if (el < 0.6 * sum) print "SIDE_BY_SIDE_CONCURRENT"; else print "SIDE_BY_SIDE_SEQUENTIAL" }'
if cmp "$OUT/mpirun8.field" "$OUT/mpirun1.field"; then echo "BIT_IDENTICAL_1_VS_8"; fi
for f in srun8 pmix8; do if [ -f "$OUT/$f.field" ] && cmp "$OUT/mpirun8.field" "$OUT/$f.field"; then echo "same: $f"; fi; done
for s in B C D; do if [ -f "$OUT/side$s.field" ] && cmp "$OUT/sideA.field" "$OUT/side$s.field"; then echo "same: side$s"; fi; done
md5sum "$OUT"/*.field; cat "$OUT"/*.json
echo "SMOKE_DONE"
