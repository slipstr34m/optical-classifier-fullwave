#!/bin/bash
#SBATCH --job-name=optical-classifier-fullwave-basis
#SBATCH --partition=main
#SBATCH --nodes=1
#SBATCH --ntasks=32
#SBATCH --cpus-per-task=1
#SBATCH --mem=13G
#SBATCH --time=02:30:00
#SBATCH --output=/scratch1/%u/optical-classifier-fullwave/logs/%x-%j.out
# One full-wave solve per input pixel (196) for a device: by linearity these give the full-wave score on all
# 10,000 test digits (python -m optical_classifier.basis score, on the laptop).  Four solves run side by side, 8 ranks
# each.  The materials come from devices/<name>.json, never from the command line.
# Resumable: finished pixels are skipped, and only missing ones are scheduled.  One job per output directory
# (a lock refuses a second one).  The job fails if a solve fails, if pixels are missing at the end, or if the
# first four solves did not run at the same time.
# Memory: one 8-rank r = 6 solve peaks at 254 MB per rank (sacct MaxRSS of job 14246745), 2 GB per solve.
# Cost: 32 CPU + 3.25 (13 GB) = 35.25 SU/min -> at most 5,290 SU; 2,100 to 2,700 SU for r = 6 with 90 settling periods
# (61 to 76 minutes; docs/cluster/sacct_2026-11-15_0914.txt).
# With a fourth argument of 1 every solve writes the field on all coarse planes (2 MB per pixel, for pictures and
# the interactive page) into scratch, to be fetched with scripts/pull_artifacts.sh path basisvol/<name>_r<r>_s<settle>.
#   scripts/remote.sh 'scripts/sbatch_guard.sh jobs/wave3d_basis.sbatch <device name> [r=6] [settling periods=90] [all planes=0]'
set -euo pipefail
NAME=${1:?device name (devices/<name>.bin and devices/<name>.json)}; R=${2:-6}; SETTLE=${3:-90}; VOLUME=${4:-0}
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
. scripts/_kit_env.sh
module purge; module load usc
NLOW=$(sed -n 's/.*"n_lo": *\([0-9.]*\).*/\1/p' "devices/$NAME.json")
[ -n "$NLOW" ] || { echo "devices/$NAME.json does not give n_lo"; exit 1; }
BUILD=$KIT_CLUSTER_SCRATCH/build/$SLURM_JOB_ID
scripts/build_wave3d.sh "$BUILD"
OUT=$KIT_CLUSTER_ARTIFACTS/basis/${NAME}_r${R}_s$SETTLE
if [ "$VOLUME" = 1 ]; then OUT=$KIT_CLUSTER_SCRATCH/basisvol/${NAME}_r${R}_s$SETTLE; fi
mkdir -p "$OUT"
if ! mkdir "$OUT/.lock" 2> /dev/null; then echo "job $(cat "$OUT/.lock/job" 2> /dev/null) holds $OUT/.lock; remove the lock if that job is gone"; exit 1; fi
echo "$SLURM_JOB_ID" > "$OUT/.lock/job"
trap 'rm -rf "$OUT/.lock"' EXIT
trap 'exit 143' TERM
echo "device $NAME, second material n = $NLOW, r = $R, $SETTLE settling periods, output $OUT"
one() {
  local pre tmp; pre=$OUT/$(printf 'pix%03d' "$1"); tmp=$pre.part$SLURM_JOB_ID
  srun --exact -n 8 --mem=2800M "$BUILD/wave3d" --dev "devices/$NAME.bin" --pixel "$1" --pixn 14 --pixsize 2 --r "$R" \
       --settle "$SETTLE" --volume "$VOLUME" --nlow "$NLOW" --out "$tmp" > /dev/null
  mv "$tmp.field" "$pre.field"; mv "$tmp.json" "$pre.json"
}
MISSING=()
for p in $(seq 0 195); do [ -f "$OUT/$(printf 'pix%03d' "$p").json" ] || MISSING+=("$p"); done
echo "${#MISSING[@]} pixels to solve"
FAIL=0; FIRST=1
for ((i = 0; i < ${#MISSING[@]}; i += 4)); do
  T0=$(date +%s.%N); PIDS=(); GROUP=("${MISSING[@]:i:4}")
  for p in "${GROUP[@]}"; do one "$p" & PIDS+=($!); done
  for pid in "${PIDS[@]}"; do wait "$pid" || FAIL=1; done
  if [ "$FIRST" = 1 ] && [ "${#GROUP[@]}" = 4 ] && [ "$FAIL" = 0 ]; then
    FIRST=0
    SUM=$(for p in "${GROUP[@]}"; do grep -o '"wall_s": [0-9.]*' "$OUT/$(printf 'pix%03d' "$p").json"; done | awk '{s += $2} END {print s}')
    if ! awk -v t0="$T0" -v t1="$(date +%s.%N)" -v sum="$SUM" 'BEGIN { el = t1 - t0; printf "first group: elapsed %.0f s, sum of its four solves %.0f s\n", el, sum; exit !(el < 0.5 * sum) }'; then
      echo "the four solves did not run at the same time: stopping"; exit 1
    fi
  fi
done
N=$(ls "$OUT" | grep -c '^pix[0-9][0-9][0-9]\.json$' || true)
echo "BASIS_DONE $N of 196 (failed groups: $FAIL)"
[ "$N" = 196 ] && [ "$FAIL" = 0 ]
