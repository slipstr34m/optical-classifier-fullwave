#!/bin/bash
#SBATCH --job-name=optical-classifier-fullwave-scaling2
#SBATCH --partition=main
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=64
#SBATCH --cpus-per-task=1
#SBATCH --mem=48G
#SBATCH --constraint=epyc-7513
#SBATCH --time=00:25:00
#SBATCH --output=/scratch1/%u/optical-classifier-fullwave/logs/%x-%j.out
# The two-node points of the scaling study (submit after jobs/wave3d_scaling.sbatch has run cleanly):
#   correct   128 ranks across two nodes give the same bytes as 1 rank
#   strong    r = 6 on 128 ranks, and on 64 ranks spread 32 + 32 over the two nodes (meant as the same rank count
#             with twice the memory channels; with this placement eight ranks still share each memory domain, so
#             it does not separate memory bandwidth from communication: the "spread" series below does)
#   weak      r = 20 on 125 ranks (2.05e7 cells per rank, the fifth point of the weak series)
#   spread    2, 4 and 8 ranks placed one per memory (NUMA) domain instead of packed into one: the one-node
#             job showed that 8 packed ranks saturate a single domain's memory channels
# It also shows what the network between nodes costs: the MPI share of the time is printed for every point.
# Cost: 128 CPU + 24 (2 x 48 GB) = 152 SU/min -> at most 3,800 SU.
#   scripts/remote.sh 'scripts/sbatch_guard.sh jobs/wave3d_scaling_2node.sbatch'
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
. scripts/_kit_env.sh
module purge; module load usc
BUILD=$KIT_CLUSTER_SCRATCH/build/$SLURM_JOB_ID
scripts/build_wave3d.sh "$BUILD"
echo "nodes: $SLURM_JOB_NODELIST"; lscpu | grep -E "Model name" || true
OUT=$KIT_CLUSTER_SCRATCH/scaling/$SLURM_JOB_ID; mkdir -p "$OUT"
ART=$KIT_CLUSTER_ARTIFACTS/scaling/$SLURM_JOB_ID; mkdir -p "$ART"
W=$BUILD/wave3d
DEV="--dev devices/b_nlo1.00.bin --pixel 97 --volume 0"
point() {   # point <repeats> <tag> <ranks> <mapping> <solver arguments...>
  local reps=$1 tag=$2 np=$3 map=$4 rep; shift 4
  for rep in $(seq 1 "$reps"); do
    if mpirun --bind-to core --map-by "$map" -np "$np" "$W" "$@" --out "$OUT/${tag}_rep$rep" > "$OUT/${tag}_rep$rep.log" 2>&1; then
      cp "$OUT/${tag}_rep$rep.json" "$ART/"; echo "$tag rep $rep: $(tail -1 "$OUT/${tag}_rep$rep.log" | cut -c1-150)"
    else
      echo "POINT_FAILED $tag rep $rep: $(tail -2 "$OUT/${tag}_rep$rep.log" | tr '\n' ' ' | cut -c1-200)"
    fi
  done
}
nonzero() { [ "$(tail -c +9 "$1" | tr -d '\000' | wc -c)" -gt 0 ]; }
echo "=== correct ==="
ODD="--dev devices/odd9.bin --amp devices/odd9.amp --r 4 --volume 1"
mpirun --bind-to core -np 1 "$W" $ODD --out "$OUT/odd_np1" > /dev/null || echo "CORRECT_FAILED odd np1"
mpirun --bind-to core --map-by core -np 128 "$W" $ODD --out "$OUT/odd_np128" > /dev/null || echo "CORRECT_FAILED odd np128"
if cmp -s "$OUT/odd_np1.field" "$OUT/odd_np128.field" && nonzero "$OUT/odd_np1.field"; then echo "CORRECT odd block np=128 on two nodes"; else echo "CORRECT_FAILED odd block np=128"; fi
echo "=== strong, r = 6 ==="
point 3 "strong2_r6_np128" 128 core $DEV --r 6 --window 1 --settle 384
point 3 "strong2_r6_np64_spread" 64 ppr:32:node $DEV --r 6 --window 1 --settle 192
point 1 "barrier2_np128" 128 core $DEV --r 6 --window 1 --settle 384 --barrier 1
echo "=== spread: 2, 4 and 8 processes on separate memory domains (one node), r = 6 ==="
for NP in 8 4 2; do point 3 "spread_r6_np$NP" "$NP" numa $DEV --r 6 --window 1 --settle $((3 * NP)); done
echo "=== strong, r = 8 ==="
point 1 "strong2_r8_np128" 128 core $DEV --r 8 --window 1 --settle 128
echo "=== weak, r = 20 on 125 ranks ==="
point 3 "weak2_r20_np125" 125 core $DEV --r 20 --window 1 --settle 3
echo "SCALING2_DONE $(ls "$ART" | wc -l) result files in $ART"
