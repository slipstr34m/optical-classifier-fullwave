#!/usr/bin/env bash
# serve_vllm_multi.sh — one vLLM instance per visible GPU (data parallel by process), ports BASE+i.
#   MODE=serve source scripts/job_env.sh
#   source scripts/serve_vllm_multi.sh <org/model> <n_gpus> [extra vllm args...]
# Exports VLLM_PIDS (space-separated), VLLM_URLS (comma-separated) and VLLM_API_KEY. Pass VLLM_URLS to
# kit.vllm_client.make_client() for thread-safe round-robin. Measured on 2 x A40 with an 8B model:
# throughput scaled 1.99x (recognizer-style calls) and 2.01x (two-image comparisons).
MODEL="$1"; NGPU="${2:-1}"; shift 2 2>/dev/null || shift $# 2>/dev/null || true
. "$(dirname "${BASH_SOURCE[0]}")/_vllm_common.sh"
MODEL_PATH=$(resolve_snapshot "$MODEL")
echo "model $MODEL -> $MODEL_PATH"
VLLM_PIDS=""; VLLM_URLS=""
for i in $(seq 0 $((NGPU - 1))); do
  CUDA_VISIBLE_DEVICES=$i "$VLLM_BIN" serve "$MODEL_PATH" --served-model-name "$MODEL" --port $((VLLM_BASE_PORT + i)) \
    --host 127.0.0.1 --dtype bfloat16 --max-model-len "${MAX_MODEL_LEN:-8192}" --api-key "$VLLM_API_KEY" \
    --limit-mm-per-prompt '{"image":2}' --gpu-memory-utilization "${GPU_UTIL:-0.90}" "$@" \
    > "$LOGD/vllm-${SLURM_JOB_ID:-local}-gpu$i.log" 2>&1 &
  VLLM_PIDS="$VLLM_PIDS $!"
  VLLM_URLS="${VLLM_URLS:+$VLLM_URLS,}http://127.0.0.1:$((VLLM_BASE_PORT + i))"
done
export VLLM_PIDS VLLM_URLS
echo "vllm instances: pids=$VLLM_PIDS urls=$VLLM_URLS"
for t in $(seq 1 180); do
  ok=0
  for u in ${VLLM_URLS//,/ }; do vllm_healthy "$u" "$MODEL" && ok=$((ok + 1)); done
  [ "$ok" -eq "$NGPU" ] && { echo "all $NGPU vllm instances healthy after $((t*10))s"; return 0 2>/dev/null || exit 0; }
  for p in $VLLM_PIDS; do kill -0 "$p" 2>/dev/null || { echo "vllm pid $p died"; tail -30 "$LOGD"/vllm-${SLURM_JOB_ID:-local}-gpu*.log; return 1 2>/dev/null || exit 1; }; done
  sleep 10
done
echo "vllm instances not healthy after 30 min"; return 1 2>/dev/null || exit 1
