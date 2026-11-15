#!/bin/bash
#SBATCH --job-name=optical-classifier-fullwave-gpu
#SBATCH --partition=gpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --gres=gpu:1
#SBATCH --constraint=a40|a100|l40s
#SBATCH --time=00:20:00
#SBATCH --output=/scratch1/%u/optical-classifier-fullwave/logs/%x-%j.out
# Template: serve a model with vLLM on this node, run a python module of the project against it, stop.
#   MODEL     org/name of a pre-fetched, ungated repo          (default below)
#   TP        tensor-parallel degree; with TP=2 also pass --gres=gpu:2 --mem=96G -c 16
#   MODULE    python module to run; it receives --server <url> --model <id> plus this job's arguments
# bf16 needs A40/A100/L40S (sm80+): V100/P100 are excluded by the constraint. On a busy partition short,
# accurately timed 1-GPU jobs start in backfill gaps far sooner than long ones: older jobs' AGE priority
# holds the queue, not our fair share (LESSONS #3; `squeue --start -j <id>` shows SLURM's estimate).
# Cost: 8 CPU + 12 (48 GB) + 8 (1 GPU) = 28 SU/min -> at most 560 SU for 20 minutes.
#   scripts/remote.sh 'MODEL=Qwen/Qwen3-VL-8B-Instruct MODULE=mypkg.run scripts/sbatch_guard.sh jobs/gpu_vllm_template.sbatch --out x'
set -euo pipefail
MODEL=${MODEL:-Qwen/Qwen3-VL-8B-Instruct}; TP=${TP:-1}; MODULE=${MODULE:?set MODULE=<python module>}
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
MODE=serve source scripts/job_env.sh
echo "model=$MODEL rev=$(model_rev "$MODEL") tp=$TP module=$MODULE args=$*"
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader || true
TP=$TP source scripts/serve_vllm.sh "$MODEL"
"$PY" -m "$MODULE" --server "$VLLM_URL" --model "$MODEL" "$@"
stop_vllm
echo "GPU_JOB_DONE"
