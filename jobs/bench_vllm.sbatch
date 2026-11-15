#!/bin/bash
#SBATCH --job-name=optical-classifier-fullwave-bench-vllm
#SBATCH --partition=gpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --gres=gpu:1
#SBATCH --constraint=a40|a100|l40s
#SBATCH --time=00:20:00
#SBATCH --output=/scratch1/%u/optical-classifier-fullwave/logs/%x-%j.out
# GPU-throughput points of the scaling study: one vLLM replica per GPU of this allocation
# (scripts/serve_vllm_multi.sh), then kit.bench_vllm sends N calls round-robin (kit.vllm_client) to the
# first g replicas, for g = 1..G, with 32 concurrent calls per replica: the whole series on the same GPUs,
# and the model loads once. Writes $KIT_CLUSTER_ARTIFACTS/scaling/vllm_<job>_g<g>.json; after
# scripts/pull_artifacts.sh all:
#   python scripts/scaling_study.py --glob 'artifacts/scaling/vllm_<job>_g*.json' --x gpus --metric calls_per_min --tag gpu_v1
# G = the GPUs SLURM gave the job (--gres on the guard's command line overrides the header). Keep ONE
# GPU type for a series (--constraint): a series that mixes A40 and A100 measures the hardware. The
# stats record gpu_name.
#   N (arg 1, default 400)  MODEL (pre-fetched, ungated)  GS ("1 2": only these g)  CONC (32 per replica)
#   MAX_TOKENS (32 per call)  IMAGES (image files or a glob to attach, cycled: use the project's own inputs)
# Cost: 1 GPU: 8 CPU + 12 (48 GB) + 8 (GPU) = 28 SU/min -> at most 560 SU for 20 minutes;
#       2 GPUs (-c 16 --mem=96G): 16 + 24 + 16 = 56 SU/min -> at most 1,120 SU.
#   scripts/remote.sh 'scripts/sbatch_guard.sh --constraint=a40 --gres=gpu:2 -c 16 --mem=96G jobs/bench_vllm.sbatch 400'
set -euo pipefail
N=${1:-400}; MODEL=${MODEL:-Qwen/Qwen3-VL-8B-Instruct}
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
MODE=serve source scripts/job_env.sh
G=$(echo "${CUDA_VISIBLE_DEVICES:-}" | tr ',' '\n' | grep -c . || true)
[ "$G" -ge 1 ] || { echo "no GPU visible (CUDA_VISIBLE_DEVICES='${CUDA_VISIBLE_DEVICES:-}')"; exit 3; }
GPU_NAME=$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | sort | uniq -c | sed 's/^ *//' | paste -sd, - || true)
echo "model=$MODEL rev=$(model_rev "$MODEL") gpus=$G (${GPU_NAME:-?}) n=$N slurm_gpus=${SLURM_GPUS_ON_NODE:-?}"
source scripts/serve_vllm_multi.sh "$MODEL" "$G"
trap stop_vllm EXIT
IMG=(); for f in ${IMAGES:-}; do IMG+=(--image "$f"); done
mkdir -p "$KIT_CLUSTER_ARTIFACTS/scaling"
for g in ${GS:-$(seq 1 "$G")}; do
  [ "$g" -le "$G" ] || { echo "skip g=$g: only $G GPU(s) in this allocation"; continue; }
  OUT=$KIT_CLUSTER_SCRATCH/bench/$SLURM_JOB_ID/vllm_g$g
  echo "=== g=$g replica(s), $N calls ==="
  "$PY" -m kit.bench_vllm --servers "$(echo "$VLLM_URLS" | cut -d, -f1-"$g")" --model "$MODEL" --n "$N" \
    --concurrency-per-server "${CONC:-32}" --max-tokens "${MAX_TOKENS:-32}" --gpu-name "$GPU_NAME" \
    ${IMG[@]+"${IMG[@]}"} --out "$OUT"
  cp "$OUT/stats.json" "$KIT_CLUSTER_ARTIFACTS/scaling/vllm_${SLURM_JOB_ID}_g$g.json"
done
echo "BENCH_VLLM_DONE"
