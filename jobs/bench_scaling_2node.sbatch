#!/bin/bash
#SBATCH --job-name=optical-classifier-fullwave-bench2n
#SBATCH --partition=main
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=64
#SBATCH --mem=64G
#SBATCH --time=00:10:00
#SBATCH --output=/scratch1/%u/optical-classifier-fullwave/logs/%x-%j.out
# Two-node point of the strong-scaling study (jobs/bench_scaling.sbatch is the one-node sweep). The same
# TASK on N items, twice in ONE allocation: on one of its nodes (the same-hardware reference, nodes=1),
# then split over both (srun, one task per node with all its CPUs; node k = SLURM_PROCID takes items
# k*N/2 .. (k+1)*N/2-1). Each step's wall is measured around the whole srun step: launch, start-up and
# the slowest node all count. Writes bench_<job>_w64.json (nodes=1) and bench_<job>_w128.json (nodes=2,
# workers = 64 x 2) to $KIT_CLUSTER_ARTIFACTS/scaling/; pull them (scripts/pull_artifacts.sh all), then
#   python scripts/scaling_study.py --glob 'artifacts/scaling/bench_<job>_w*.json' --x nodes --tag nodes_v1
# Nodes of one partition differ in CPU model (one 2-node run got EPYC 7513s while the sweep ran on a
# 7542): the stats record every node's model, and the speed-up uses the reference from THIS allocation.
# Size N so the reference step (all N items on one node) takes about a minute. REF=0 skips it.
# Cost: 2 nodes x (64 CPU + 16 (64 GB)) = 160 SU/min -> at most 1,600 SU for 10 minutes.
#   scripts/remote.sh 'TASK=mypkg.tasks:work scripts/sbatch_guard.sh jobs/bench_scaling_2node.sbatch 2000'
set -euo pipefail
N=${1:-2000}; TASK=${TASK:-kit.bench:demo_task}; REF=${REF:-1}
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
MODE=cpu source scripts/job_env.sh
NODES=${SLURM_JOB_NUM_NODES:-2}; W=${SLURM_CPUS_PER_TASK:-64}
OUT=$KIT_CLUSTER_SCRATCH/bench/$SLURM_JOB_ID
mkdir -p "$OUT" "$KIT_CLUSTER_ARTIFACTS/scaling"
echo "job=$SLURM_JOB_ID nodes=${SLURM_JOB_NODELIST:-?} ($NODES) n=$N workers/node=$W task=$TASK"
# kit.bench calls TASK(i) for i in range(n). This wrapper (in scratch, on PYTHONPATH) adds BENCH_OFFSET,
# so the nodes split the N items instead of each repeating the first N/2.
cat > "$OUT/_bench_offset.py" <<'PY'
import os
from kit.bench import load_task
_task, _offset = load_task(os.environ["BENCH_TASK"]), int(os.environ.get("BENCH_OFFSET", "0"))
def task(i):
    return _task(i + _offset)
PY
export BENCH_TASK=$TASK PYTHONPATH="$OUT${PYTHONPATH:+:$PYTHONPATH}"
now() { date +%s.%N | grep -E '^[0-9]+\.[0-9]+$' || "$PY" -c 'import time; print(time.time())'; }
step() {  # step <name> <nodes>: N items over <nodes> nodes (one kit.bench each), then ONE stats file
  local d="$OUT/$1" k="$2" per=$(( N / $2 )) t0 t1
  echo "=== $1: $k node(s) x $W workers, $per items each ==="
  t0=$(now)
  srun --nodes="$k" --ntasks="$k" --ntasks-per-node=1 --cpus-per-task="$W" bash -c '
    d=$1/node$SLURM_PROCID; mkdir -p "$d"
    lscpu 2>/dev/null | sed -n "s/^Model name: *//p" > "$d/cpu_model.txt"
    BENCH_OFFSET=$(( SLURM_PROCID * $2 )) exec "$4" -m kit.bench --task _bench_offset:task --n "$2" --workers "$3" --out "$d"
  ' step "$d" "$per" "$W" "$PY"
  t1=$(now)
  "$PY" - "$d" "$k" "$t0" "$t1" "$KIT_CLUSTER_ARTIFACTS/scaling" <<'PY'
import json, os, sys
from pathlib import Path
sys.path.insert(0, "scripts")
from scaling_study import merge_node_stats
d, k, t0, t1, dest = Path(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4]), Path(sys.argv[5])
parts = []
for f in sorted(d.glob("node*/stats.json")):
    p = json.loads(f.read_text())
    m = f.parent / "cpu_model.txt"
    p["cpu_model"] = (m.read_text().strip() or None) if m.exists() else None
    parts.append(p)
if len(parts) != k:
    sys.exit(f"{d}: {len(parts)} per-node stats files, expected {k}")
s = merge_node_stats(parts, wall_s=t1 - t0)
s.update(task=os.environ["BENCH_TASK"], slurm_job=os.environ["SLURM_JOB_ID"],   # the real task, not the offset wrapper
         alloc_nodes=int(os.environ.get("SLURM_JOB_NUM_NODES", k)))
out = dest / f"bench_{s['slurm_job']}_w{s['workers']}.json"
out.write_text(json.dumps(s, indent=1))
print(out, json.dumps(s))
PY
}
[ "$REF" = 0 ] || step ref 1
step split "$NODES"
echo "BENCH_2NODE_DONE"
