#!/usr/bin/env bash
# serve_vllm.sh — start ONE vLLM OpenAI-compatible server inside a job and wait until it is healthy.
#   MODE=serve source scripts/job_env.sh
#   TP=2 source scripts/serve_vllm.sh <org/model> [port] [extra vllm args...]
# Exports VLLM_PID, VLLM_URL, VLLM_API_KEY (clients in the same job pick the key up from the env).
# TP = tensor-parallel degree (a 32B bf16 model needs 2 x 46-48 GB GPUs or one 80 GB GPU).
# MAX_MODEL_LEN (default 8192) and GPU_UTIL (default 0.90) tune memory. Weights must be pre-fetched
# (jobs/fetch_weights.sbatch): jobs run with HF_HUB_OFFLINE=1.
MODEL="$1"; PORT="${2:-}"; shift 2 2>/dev/null || shift $# 2>/dev/null || true
. "$(dirname "${BASH_SOURCE[0]}")/_vllm_common.sh"
[ -n "$PORT" ] || PORT=$VLLM_BASE_PORT
MODEL_PATH=$(resolve_snapshot "$MODEL")
echo "model $MODEL -> $MODEL_PATH"
LOGF=$LOGD/vllm-${SLURM_JOB_ID:-local}.log
TP=${TP:-1}
"$VLLM_BIN" serve "$MODEL_PATH" --served-model-name "$MODEL" --port "$PORT" --host 127.0.0.1 --dtype bfloat16 \
  --max-model-len "${MAX_MODEL_LEN:-8192}" --tensor-parallel-size "$TP" --api-key "$VLLM_API_KEY" \
  --limit-mm-per-prompt '{"image":2}' --gpu-memory-utilization "${GPU_UTIL:-0.90}" "$@" > "$LOGF" 2>&1 &
export VLLM_PID=$!
export VLLM_URL="http://127.0.0.1:$PORT"
echo "vllm pid=$VLLM_PID url=$VLLM_URL tp=$TP log=$LOGF"
for i in $(seq 1 180); do
  if vllm_healthy "$VLLM_URL" "$MODEL"; then echo "vllm healthy after $((i*10))s"; return 0 2>/dev/null || exit 0; fi
  if ! kill -0 "$VLLM_PID" 2>/dev/null; then echo "vllm died; tail of log:"; tail -40 "$LOGF"; return 1 2>/dev/null || exit 1; fi
  sleep 10
done
echo "vllm not healthy after 30 min"; tail -40 "$LOGF"; return 1 2>/dev/null || exit 1
