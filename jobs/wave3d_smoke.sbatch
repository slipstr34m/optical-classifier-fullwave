#!/bin/bash
#SBATCH --job-name=optical-classifier-fullwave-wave3d-smoke
#SBATCH --partition=debug
#SBATCH --nodes=1
#SBATCH --ntasks=8
#SBATCH --cpus-per-task=1
#SBATCH --mem=8G
#SBATCH --time=00:12:00
#SBATCH --output=/scratch1/%u/optical-classifier-fullwave/logs/%x-%j.out
# Does solver/wave3d build and run correctly on the cluster?  Every check compares real (non-zero) data and the
# job exits 1 if any check fails:
#   1. byte-identical output for 1, 4 and 8 ranks and several ways of splitting an odd-sized block
#   2. byte-identical output for 1 and 8 ranks on the real device (light reaches the detectors)
#   3. the three launchers (mpirun, srun, srun --mpi=pmix) give the same bytes
#   4. four solves side by side really overlap in time (each step needs its own --mem)
#   5. for the record: is the kernel vectorised, and the speed of this build against two others
# Cost: 8 CPU + 2 (8 GB) = 10 SU/min -> at most 120 SU.
#   scripts/remote.sh 'scripts/sbatch_guard.sh jobs/wave3d_smoke.sbatch'
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
. scripts/_kit_env.sh
module purge; module load usc
BUILD=$KIT_CLUSTER_SCRATCH/build/$SLURM_JOB_ID
OUT=$KIT_CLUSTER_SCRATCH/smoke/$SLURM_JOB_ID; mkdir -p "$OUT"
lscpu | grep -E "Model name|^CPU\(s\)|Thread|Socket" || true
scripts/build_wave3d.sh "$BUILD" -fopt-info-vec-optimized 2> "$OUT/vectorised.txt"
echo "vectorised loops reported by the compiler in the update kernel (row_free / row_damped):"
KERNEL=$(grep -n "for (int i = i0; i < i1; i++)" solver/wave3d.c | cut -d: -f1 | tr '\n' '|' | sed 's/|$//')
grep -E "wave3d.c:($KERNEL):" "$OUT/vectorised.txt" | head -8 || echo "  none reported for lines $KERNEL"
W=$BUILD/wave3d
FAIL=0
bad() { echo "CHECK_FAILED: $*"; FAIL=1; }
nonzero() { [ "$(tail -c +9 "$1" | tr -d '\000' | wc -c)" -gt 0 ]; }
same() { if cmp -s "$1" "$2" && nonzero "$1"; then echo "  same bytes, non-zero: $(basename "$2")"; else bad "$(basename "$1") vs $(basename "$2")"; fi; }

echo "=== 1. odd-sized block (36 x 36 x 89 cells), every plane written ==="
ODD="--dev devices/odd9.bin --amp devices/odd9.amp --r 4 --volume 1"
mpirun -np 1 "$W" $ODD --out "$OUT/odd_np1" | tail -1
for CFG in "2 0,0,0" "4 1,1,4" "4 2,2,1" "8 0,0,0" "8 2,1,4" "8 0,0,1"; do
  set -- $CFG
  mpirun -np "$1" "$W" $ODD --dims "$2" --out "$OUT/odd_np$1_$2" > /dev/null || bad "run np=$1 dims=$2"
  same "$OUT/odd_np1.field" "$OUT/odd_np$1_$2.field"
done

echo "=== 2. real device, one input pixel, r = 4, light reaches the detectors ==="
REAL="--dev devices/b_nlo1.00.bin --pixel 97 --r 4 --settle 60 --volume 0 --nlow 1.0"
mpirun -np 8 "$W" $REAL --out "$OUT/real_np8" | tail -1
mpirun -np 1 "$W" $REAL --out "$OUT/real_np1" | tail -1
same "$OUT/real_np1.field" "$OUT/real_np8.field"

echo "=== 3. launchers ==="
srun -n 8 "$W" $ODD --out "$OUT/odd_srun8" > /dev/null || bad "srun"
same "$OUT/odd_np1.field" "$OUT/odd_srun8.field"
srun --mpi=pmix -n 8 "$W" $ODD --out "$OUT/odd_pmix8" > /dev/null || bad "srun --mpi=pmix"
same "$OUT/odd_np1.field" "$OUT/odd_pmix8.field"
mpirun --bind-to core --map-by core -np 8 "$W" $ODD --out "$OUT/odd_bound8" > /dev/null || bad "mpirun --bind-to core --map-by core"
same "$OUT/odd_np1.field" "$OUT/odd_bound8.field"
mpirun --bind-to core --map-by core --display bindings -np 2 hostname 2>&1 | head -4 || echo "  (--display bindings not accepted)"

echo "=== 4. four solves side by side, 2 ranks each (srun --exact --mem per step) ==="
LONG="--dev devices/b_nlo1.00.bin --pixel 97 --r 4 --settle 30 --window 1 --volume 0"
T0=$(date +%s.%N); PIDS=()
for s in A B C D; do srun --exact -n 2 --mem=1500M "$W" $LONG --out "$OUT/side$s" > /dev/null & PIDS+=($!); done
for pid in "${PIDS[@]}"; do wait "$pid" || bad "side-by-side solve"; done
T1=$(date +%s.%N)
SUM=$(cat "$OUT"/side?.json | grep -o '"wall_s": [0-9.]*' | awk '{s += $2} END {print s}')
if awk -v t0="$T0" -v t1="$T1" -v sum="$SUM" 'BEGIN { el = t1 - t0; printf "  elapsed %.1f s, sum of the four solves %.1f s\n", el, sum; exit !(el < 0.4 * sum) }'; then
  echo "  SIDE_BY_SIDE_CONCURRENT"; else bad "the four solves did not all overlap"; fi
for s in B C D; do same "$OUT/sideA.field" "$OUT/side$s.field"; done

echo "=== 5. speed of three builds, 1 rank, r = 4 (cell updates per second) ==="
WAVE3D_NAME=wave3d_novec scripts/build_wave3d.sh "$BUILD" -fno-tree-vectorize > /dev/null
WAVE3D_NAME=wave3d_fast scripts/build_wave3d.sh "$BUILD" -ffast-math -fno-finite-math-only -ffp-contract=fast > /dev/null
SHORT="--dev devices/b_nlo1.00.bin --pixel 97 --r 4 --settle 5 --window 1 --volume 0"
for B in wave3d wave3d_novec wave3d_fast; do
  mpirun -np 1 "$BUILD/$B" $SHORT --out "$OUT/speed_$B" > /dev/null || bad "speed run $B"
  echo "  $B: $(grep -o '"cell_updates_per_s": [0-9.e+]*' "$OUT/speed_$B.json")"
done
mpirun -np 8 "$W" $SHORT --out "$OUT/speed_np8" | tail -1
cat "$OUT/real_np8.json"
if [ "$FAIL" = 0 ]; then echo "SMOKE_OK"; else echo "SMOKE_FAILED"; exit 1; fi
