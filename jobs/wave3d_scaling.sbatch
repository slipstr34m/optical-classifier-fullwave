#!/bin/bash
#SBATCH --job-name=optical-classifier-fullwave-scaling
#SBATCH --partition=main
#SBATCH --nodes=1
#SBATCH --ntasks=64
#SBATCH --cpus-per-task=1
#SBATCH --mem=48G
#SBATCH --constraint=epyc-7513
#SBATCH --time=01:00:00
#SBATCH --output=/scratch1/%u/optical-classifier-fullwave/logs/%x-%j.out
# Scaling study of solver/wave3d on one 64-core node.  Every point pins one rank per core, runs for about 20 s or
# more and is repeated (all repeats are kept); a failed point is reported and the series continues.
#   correct   the same case on 1, 8, 27 and 64 ranks must give the same bytes (real, non-zero data)
#   strong    one problem on 1..64 ranks: r = 6 (6.9e7 cells, 3 repeats), r = 4 and r = 8 (1 repeat)
#   weak      256 x 256 x 313 cells per rank: r = 4, 8, 12, 16 on 1, 8, 27, 64 ranks (3 repeats)
#   shapes    64 ranks at r = 6 cut as 4 x 4 x 4 blocks, 8 x 8 pencils and 64 slabs (3 repeats)
#   wait      --barrier 1 on 8 and 64 ranks: separates waiting for neighbours from moving data
#   alone     64 independent 1-rank runs at once: what the node gives per core when every core is busy and
#             nothing is exchanged (memory bandwidth), against which the 64-rank MPI run is judged
# Cost: 64 CPU + 12 (48 GB) = 76 SU/min -> at most 4,560 SU.
#   scripts/remote.sh 'scripts/sbatch_guard.sh jobs/wave3d_scaling.sbatch'
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
. scripts/_kit_env.sh
module purge; module load usc
BUILD=$KIT_CLUSTER_SCRATCH/build/$SLURM_JOB_ID
scripts/build_wave3d.sh "$BUILD"
lscpu | grep -E "Model name|^CPU\(s\)|Thread|Socket|NUMA|L3" || true
numactl -H 2> /dev/null | head -12 || true
OUT=$KIT_CLUSTER_SCRATCH/scaling/$SLURM_JOB_ID; mkdir -p "$OUT"
ART=$KIT_CLUSTER_ARTIFACTS/scaling/$SLURM_JOB_ID; mkdir -p "$ART"
W=$BUILD/wave3d
MPIRUN="mpirun --bind-to core --map-by core"
DEV="--dev devices/b_nlo1.00.bin --pixel 97 --volume 0"
point() {   # point <repeats> <tag> <ranks> <solver arguments...>
  local reps=$1 tag=$2 np=$3 rep; shift 3
  for rep in $(seq 1 "$reps"); do
    if $MPIRUN -np "$np" "$W" "$@" --out "$OUT/${tag}_rep$rep" > "$OUT/${tag}_rep$rep.log" 2>&1; then
      cp "$OUT/${tag}_rep$rep.json" "$ART/"; echo "$tag rep $rep: $(tail -1 "$OUT/${tag}_rep$rep.log" | cut -c1-150)"
    else
      echo "POINT_FAILED $tag rep $rep: $(tail -2 "$OUT/${tag}_rep$rep.log" | tr '\n' ' ' | cut -c1-200)"
    fi
  done
}
nonzero() { [ "$(tail -c +9 "$1" | tr -d '\000' | wc -c)" -gt 0 ]; }

echo "=== correct: same bytes for every rank count ==="
ODD="--dev devices/odd9.bin --amp devices/odd9.amp --r 4 --volume 1"
REAL="--dev devices/b_nlo1.00.bin --pixel 97 --r 4 --settle 60 --volume 0"
$MPIRUN -np 1 "$W" $ODD --out "$OUT/odd_np1" > /dev/null || echo "CORRECT_FAILED odd np1"
$MPIRUN -np 8 "$W" $REAL --out "$OUT/real_np8" > /dev/null || echo "CORRECT_FAILED real np8"
for CFG in "8 0,0,0" "27 0,0,0" "64 0,0,0" "64 8,8,1" "64 16,4,1"; do
  set -- $CFG
  $MPIRUN -np "$1" "$W" $ODD --dims "$2" --out "$OUT/odd_np$1_$2" > /dev/null || echo "CORRECT_FAILED odd np=$1 dims=$2"
  if cmp -s "$OUT/odd_np1.field" "$OUT/odd_np$1_$2.field" && nonzero "$OUT/odd_np1.field"; then echo "CORRECT odd block np=$1 dims=$2"; else echo "CORRECT_FAILED odd block np=$1 dims=$2"; fi
done
for CFG in "64 0,0,0" "64 8,8,1" "32 0,0,0"; do
  set -- $CFG
  $MPIRUN -np "$1" "$W" $REAL --dims "$2" --out "$OUT/real_np$1_$2" > /dev/null || echo "CORRECT_FAILED real np=$1 dims=$2"
  if cmp -s "$OUT/real_np8.field" "$OUT/real_np$1_$2.field" && nonzero "$OUT/real_np8.field"; then echo "CORRECT real device np=$1 dims=$2"; else echo "CORRECT_FAILED real device np=$1 dims=$2"; fi
done

echo "=== strong, r = 6 ==="
for NP in 64 32 16 8 4 2 1; do point 3 "strong_r6_np$NP" "$NP" $DEV --r 6 --window 1 --settle $((3 * NP)); done
echo "=== weak, 2.05e7 cells per rank ==="
for PAIR in "4 1" "8 8" "12 27" "16 64"; do set -- $PAIR; point 3 "weak_r$1_np$2" "$2" $DEV --r "$1" --window 1 --settle 3; done
echo "=== shapes, 64 ranks, r = 6 ==="
for D in 8,8,1 16,4,1 64,1,1; do point 3 "shape_${D//,/x}_np64" 64 $DEV --r 6 --window 1 --settle 192 --dims "$D"; done
echo "=== wait against transfer ==="
point 1 "barrier_np64" 64 $DEV --r 6 --window 1 --settle 192 --barrier 1
point 1 "barrier_np8" 8 $DEV --r 6 --window 1 --settle 24 --barrier 1
echo "=== strong, r = 4 and r = 8 ==="
for NP in 64 16 4 1; do point 1 "strong_r4_np$NP" "$NP" $DEV --r 4 --window 1 --settle $((8 * NP)); done
for NP in 64 32 16 8; do point 1 "strong_r8_np$NP" "$NP" $DEV --r 8 --window 1 --settle "$NP"; done
echo "=== alone: 64 independent 1-rank runs at once, r = 4 ==="
PIDS=()
for i in $(seq 1 64); do srun --exact -n 1 --mem=600M "$W" $DEV --r 4 --window 1 --settle 8 --out "$OUT/alone_$i" > /dev/null 2>&1 & PIDS+=($!); done
for pid in "${PIDS[@]}"; do wait "$pid" || echo "POINT_FAILED alone"; done
for i in $(seq 1 64); do [ -f "$OUT/alone_$i.json" ] && cp "$OUT/alone_$i.json" "$ART/"; done
cat "$OUT"/alone_*.json 2> /dev/null | grep -o '"cell_updates_per_s": [0-9.e+]*' | awk '{s += $2; n++} END {if (n) printf "alone: %d runs, mean %.3g cell updates per second per core, %.3g for the node\n", n, s / n, s}'
echo "SCALING_DONE $(ls "$ART" | wc -l) result files in $ART"
