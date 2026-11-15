#!/bin/bash
#SBATCH --job-name=optical-classifier-fullwave-fetch
#SBATCH --partition=main
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --mem=32G
#SBATCH --time=01:00:00
#SBATCH --output=/scratch1/%u/optical-classifier-fullwave/logs/%x-%j.out
# Download ungated model repos ANONYMOUSLY into $KIT_CLUSTER_HF_HOME (the cluster holds no token, ever).
# Download only — no conda/pip work. Pins the fetched commit (refs/main -> sha) so offline jobs load by
# repo id too, and prints revision + licence + size per repo for the CHANGELOG. Partial downloads
# resume on a rerun. 32 GB: the xet downloader was OOM-killed at 8 GB on a 66 GB model.
# Cost: 4 CPU + 8 (32 GB) = 12 SU/min -> at most 720 SU.
#   scripts/remote.sh 'scripts/sbatch_guard.sh jobs/fetch_weights.sbatch <org/repo>[@rev][#configs] ...'
#   '#configs' fetches only json/txt/tokenizer files (e.g. a processor-only repo).
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
MODE=cpu source scripts/job_env.sh
unset HF_HUB_OFFLINE
"$PY" - "$@" <<'PYEOF'
import os, sys, time
from pathlib import Path
from huggingface_hub import get_token, model_info, snapshot_download

assert get_token() is None, "a Hugging Face token exists on the cluster - forbidden"
hub = Path(os.environ["HF_HOME"]) / "hub"
for spec in sys.argv[1:]:
    spec, _, mode = spec.partition("#")
    repo, _, rev = spec.partition("@")
    info = model_info(repo, revision=rev or None)
    if info.gated:
        print(f"SKIP {repo}: gated repos are not allowed"); continue
    names = [s.rfilename for s in info.siblings]
    if mode == "configs":
        allow = ["*.json", "*.txt", "*.model", "*.jinja"]
    else:
        has_st = any(n.endswith(".safetensors") for n in names)
        allow = ["*.json", "*.txt", "*.model", "*.jinja", "*.py"] + (["*.safetensors"] if has_st else ["*.bin"])
    t0 = time.time()
    path = snapshot_download(repo, revision=info.sha, allow_patterns=allow, max_workers=4)
    ref = hub / ("models--" + repo.replace("/", "--")) / "refs" / "main"
    ref.parent.mkdir(parents=True, exist_ok=True)
    ref.write_text(info.sha)
    size = sum(f.stat().st_size for f in Path(path).rglob("*") if f.is_file())
    lic = (info.card_data or {}).get("license") if info.card_data else None
    print(f"MODEL {repo} revision {info.sha} gated {info.gated} license {lic} size_gb {size/1e9:.1f} "
          f"time_s {time.time()-t0:.0f} path {path}", flush=True)
PYEOF
du -sh "$HF_HOME"
echo "FETCH_DONE"
