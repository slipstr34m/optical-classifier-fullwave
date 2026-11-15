#!/bin/bash
#SBATCH --job-name=carved-light-basis
#SBATCH --partition=main
#SBATCH --nodes=1
#SBATCH --ntasks=32
#SBATCH --cpus-per-task=1
#SBATCH --mem=24G
#SBATCH --time=02:30:00
#SBATCH --output=/scratch1/%u/carved-light/logs/%x-%j.out
# One full-wave solve per input pixel (196) for a device: by linearity these give the exact full-wave score
# on all 10,000 test digits (python -m carved_light.basis score, on the laptop).  Four solves run side by
# side, 8 ranks each.  Resumable: finished pixels are skipped, so a second submission continues.
# Cost: 32 CPU + 6 (24 GB) = 38 SU/min -> at most 5,700 SU.
#   scripts/remote.sh 'scripts/sbatch_guard.sh jobs/wave3d_basis.sbatch <device name> <n_low> [r]'
set -euo pipefail
NAME=${1:?device name (devices/<name>.bin)}; NLOW=${2:?index of the 0-cells}; R=${3:-6}
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
. scripts/_kit_env.sh
module purge; module load usc
BUILD=$KIT_CLUSTER_SCRATCH/build/$(git rev-parse --short HEAD); mkdir -p "$BUILD"
mpicc -O3 -march=native -ffast-math -fno-finite-math-only -std=c11 -o "$BUILD/wave3d" solver/wave3d.c -lm
OUT=$KIT_CLUSTER_ARTIFACTS/basis/${NAME}_r$R; mkdir -p "$OUT"
one() {
  local p=$1 pre; pre=$OUT/$(printf 'pix%03d' "$p")
  [ -f "$pre.json" ] && return 0
  # --mem on each step is required: without it the first step takes all of the job's memory and the other
  # three wait their turn (jobs 14246623/24/26 ran one solve at a time for that reason)
  srun --exact -n 8 --mem=5G "$BUILD/wave3d" --dev "devices/$NAME.bin" --pixel "$p" --pixn 14 --pixsize 2 --r "$R" --volume 0 \
       --nlow "$NLOW" --out "$pre.part" > /dev/null
  mv "$pre.part.field" "$pre.field"; mv "$pre.part.json" "$pre.json"
}
for start in $(seq 0 4 195); do
  for p in $start $((start + 1)) $((start + 2)) $((start + 3)); do one "$p" & done
  wait
done
echo "BASIS_DONE $(ls "$OUT"/pix*.json | wc -l) of 196"
