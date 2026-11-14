# _vllm_common.sh — sourced by serve_vllm.sh and serve_vllm_multi.sh (inside jobs, after job_env.sh).
# Every line here is a lesson from a failed job; see LESSONS.md before changing any of it.
export HF_HOME=${HF_HOME:?source scripts/job_env.sh first} HF_HUB_OFFLINE=${HF_HUB_OFFLINE:-1} HF_HUB_DISABLE_TELEMETRY=1
export VLLM_LOGGING_LEVEL=${VLLM_LOGGING_LEVEL:-WARNING}
# Compute nodes have no nvcc: never let FlashInfer JIT-compile its sampler (the first request crashed).
export VLLM_USE_FLASHINFER_SAMPLER=${VLLM_USE_FLASHINFER_SAMPLER:-0}
VLLM_PY="${CONDA_PREFIX:+$CONDA_PREFIX/bin/}python"
VLLM_BIN="${CONDA_PREFIX:+$CONDA_PREFIX/bin/}vllm"
# A random per-job key: vLLM then requires it on /v1/*, so a sibling job's server on the same node (same
# model, nearby port) can never answer our requests. A localhost token, not a credential.
export VLLM_API_KEY=${VLLM_API_KEY:-$("$VLLM_PY" -c "import secrets; print(secrets.token_hex(16))")}
# Ports: a block of 8 per job id, so a multi-GPU job (base+0..7) never overlaps the next job's base.
VLLM_BASE_PORT=$(( 20000 + ${SLURM_JOB_ID:-0} % 5000 * 8 ))
LOGD=${KIT_CLUSTER_SCRATCH:-/tmp}/logs
# Offline: serve the LOCAL snapshot directory (refs/main preferred) under the public id. Loading by repo
# id offline fails when the cache has no refs/main (weights fetched by commit sha).
resolve_snapshot() {
  local base="$HF_HOME/hub/models--${1//\//--}"
  if [ -f "$base/refs/main" ] && [ -d "$base/snapshots/$(cat "$base/refs/main")" ]; then
    echo "$base/snapshots/$(cat "$base/refs/main")"; return
  fi
  local s; s=$(ls -d "$base"/snapshots/* 2>/dev/null | head -1)
  [ -n "$s" ] && echo "$s" || echo "$1"
}
# Healthy = /health up AND /v1/models (authenticated with OUR key) lists our model.
# Python, not curl: under `module load conda` the system curl loads conda's libcurl and exits 4.
vllm_healthy() { "$VLLM_PY" - "$1" "$2" <<'PYEOF'
import json, os, sys, urllib.request
try:
    if urllib.request.urlopen(sys.argv[1] + "/health", timeout=5).status != 200:
        sys.exit(1)
    req = urllib.request.Request(sys.argv[1] + "/v1/models", headers={"Authorization": "Bearer " + os.environ["VLLM_API_KEY"]})
    ids = [m["id"] for m in json.load(urllib.request.urlopen(req, timeout=5))["data"]]
    sys.exit(0 if sys.argv[2] in ids else 2)
except Exception:
    sys.exit(1)
PYEOF
}
