#!/usr/bin/env bash
# build_wave3d.sh <dest dir> [extra compiler flags] — compile solver/wave3d.c for the machine this runs on.
#
# Jobs build into their OWN directory ($KIT_CLUSTER_SCRATCH/build/$SLURM_JOB_ID): -march=native code is only right
# for the node type it was built on, and a shared binary could be replaced while another job is launching it.
# Flags: no -ffast-math and no fused multiply-add, so the output is bit-identical for every domain decomposition.
set -euo pipefail
DEST=${1:?usage: scripts/build_wave3d.sh <dest dir> [extra compiler flags]}
shift
HERE="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$DEST"
REV=$(git -C "$HERE" rev-parse --short HEAD 2>/dev/null || echo unknown)
NAME=${WAVE3D_NAME:-wave3d}
mpicc -O3 -march=native -ffp-contract=off -std=c11 -DGIT_REV="\"$REV\"" "$@" -o "$DEST/$NAME.tmp.$$" "$HERE/solver/wave3d.c" -lm
mv "$DEST/$NAME.tmp.$$" "$DEST/$NAME"
echo "built $DEST/$NAME rev=$REV md5=$( (md5sum "$DEST/$NAME" 2>/dev/null || md5 -q "$DEST/$NAME") | cut -d' ' -f1) cc=$(mpicc --version | head -1) flags: -O3 -march=native -ffp-contract=off $*"
