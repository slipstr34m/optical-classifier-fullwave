"""GPU-throughput benchmark: N chat calls against G vLLM replicas (one per GPU) at a fixed concurrency.

    python -m kit.bench_vllm --servers "$VLLM_URLS" --model Qwen/Qwen3-VL-8B-Instruct --n 400 \
        --out $KIT_CLUSTER_SCRATCH/bench/<job>/vllm_g2          # jobs/bench_vllm.sbatch runs this

The scaled resource is G = the number of servers (scripts/serve_vllm_multi.sh starts one per GPU).
Calls go round-robin through kit.vllm_client.make_client from CONCURRENCY threads: by default 32 per
server, so every replica stays saturated as G grows, while N stays fixed (strong scaling). 32 per GPU
is the load under which 2 x A40 gave 1.99x one A40 with an 8B vision model (2026-10-25). Every call
has the same shape: --prompt, the --image files (cycled, up to 2 per call), --max-tokens, temperature 0.
A per-call number leads the text, so vLLM's prefix cache cannot turn the run into a cache benchmark
(--no-vary allows it). Repeated images can still hit vLLM's multimodal cache: give at least N
distinct images for a fully uncached run. Warm-up calls (2 per server) are not timed.

stats.json: gpus, n, ok, errors, concurrency, wall_s, calls_per_min (also as throughput_per_min),
latency percentiles, finish reasons, model, gpu_name and SLURM info. Turn several into a table with
    python scripts/scaling_study.py --glob 'artifacts/scaling/vllm_<job>_g*.json' --x gpus --metric calls_per_min
The exit status is 1 when any timed call failed after the client's retries. A point with errors is
not a measurement.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from kit.vllm_client import image_part, make_client, text_part


def messages_for(i: int, prompt: str, images: list[dict], per_call: int, vary: bool = True) -> list[dict]:
    """Call i's request: the prompt (led by the call's number unless vary=False), then per_call images."""
    parts = [text_part(f"[{i}] {prompt}" if vary else prompt)]
    for j in range(per_call if images else 0):
        parts.append(images[(i * per_call + j) % len(images)])
    return [{"role": "user", "content": parts}]


def _pct(xs: list[float], q: float) -> float | None:
    """Nearest-rank percentile of an ascending list."""
    if not xs:
        return None
    return xs[min(len(xs) - 1, max(0, math.ceil(q / 100 * len(xs)) - 1))]


def run(servers: str, model: str, n: int, out: Path, concurrency: int | None = None, per_server: int = 32,
        prompt: str | None = None, image_paths=(), images_per_call: int = 1, max_tokens: int = 32,
        warmup_per_server: int = 2, vary: bool = True, timeout: float = 300.0, retries: int = 6,
        gpu_name: str | None = None) -> dict:
    if n < 1:
        raise ValueError("n must be >= 1")
    client = make_client(servers, model, timeout=timeout, retries=retries)
    urls = list(getattr(client, "urls", None) or [client.base_url])
    g = len(urls)
    conc = concurrency or per_server * g
    images = [image_part(p) for p in image_paths]
    k = max(0, min(int(images_per_call), 2)) if images else 0      # serve_vllm*.sh allow 2 images per prompt
    prompt = prompt or ("Describe this image in one short sentence." if k else "Write one short sentence about the sea.")

    def call(i: int):
        t0 = time.perf_counter()
        try:
            text, finish = client.chat_full(messages_for(i, prompt, images, k, vary), max_tokens=max_tokens,
                                            temperature=0.0)
            return time.perf_counter() - t0, finish, len(text), None
        except Exception as e:  # noqa: BLE001 - every failure is counted, the run then exits 1
            return time.perf_counter() - t0, None, 0, f"{type(e).__name__}: {e}"

    w = max(0, warmup_per_server) * g
    warm = []
    if w:
        with ThreadPoolExecutor(max_workers=min(conc, w)) as ex:
            warm = list(ex.map(call, range(-w, 0)))
    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=conc) as ex:
        res = list(ex.map(call, range(n)))
    wall = time.perf_counter() - t0

    ok = [r for r in res if r[3] is None]
    errors = [r[3] for r in res if r[3] is not None]
    lat = sorted(r[0] for r in ok)
    cpm = round(60 * len(ok) / wall, 2) if wall > 0 else None
    stats = {
        "bench": "vllm", "model": model, "gpus": g, "servers": urls, "gpu_name": gpu_name or None,
        "n": n, "ok": len(ok), "errors": len(errors), "error_examples": sorted(set(errors))[:3],
        "concurrency": conc, "concurrency_per_server": round(conc / g, 2), "max_tokens": max_tokens,
        "images_per_call": k, "image_pool": len(images), "vary_prompt": vary,
        "warmup_calls": w, "warmup_errors": sum(1 for r in warm if r[3] is not None),
        "wall_s": round(wall, 3), "calls_per_min": cpm, "throughput_per_min": cpm,
        "latency_s": {"mean": round(sum(lat) / len(lat), 4) if lat else None,
                      **{f"p{q}": (round(_pct(lat, q), 4) if lat else None) for q in (50, 90, 99)},
                      "max": round(lat[-1], 4) if lat else None},
        "finish_reasons": dict(Counter(r[1] for r in ok)),
        "completion_chars_mean": round(sum(r[2] for r in ok) / len(ok), 1) if ok else None,
        "host": os.uname().nodename, "slurm_job": os.environ.get("SLURM_JOB_ID"),
        "slurm_gpus_on_node": os.environ.get("SLURM_GPUS_ON_NODE"),
        "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
    }
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "stats.json").write_text(json.dumps(stats, indent=1))
    return stats


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Chat-call throughput against one or more vLLM servers.")
    ap.add_argument("--servers", required=True, help="comma-separated base URLs (VLLM_URLS)")
    ap.add_argument("--model", required=True, help="the served model name")
    ap.add_argument("--n", type=int, default=400, help="timed calls (fixed across GPU counts: strong scaling)")
    ap.add_argument("--concurrency", type=int, default=None, help="total concurrent calls (default: per-server x servers)")
    ap.add_argument("--concurrency-per-server", type=int, default=32)
    ap.add_argument("--prompt", default=None)
    ap.add_argument("--image", action="append", default=[], help="image file to attach (repeatable; cycled)")
    ap.add_argument("--images-per-call", type=int, default=1, help="0-2 images per call when --image is given")
    ap.add_argument("--max-tokens", type=int, default=32)
    ap.add_argument("--warmup-per-server", type=int, default=2)
    ap.add_argument("--no-vary", action="store_true", help="identical prompts (lets the prefix cache help)")
    ap.add_argument("--timeout", type=float, default=300.0)
    ap.add_argument("--retries", type=int, default=6)
    ap.add_argument("--gpu-name", default=None, help="recorded in stats.json (e.g. nvidia-smi's name)")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    s = run(a.servers, a.model, a.n, a.out, concurrency=a.concurrency, per_server=a.concurrency_per_server,
            prompt=a.prompt, image_paths=a.image, images_per_call=a.images_per_call, max_tokens=a.max_tokens,
            warmup_per_server=a.warmup_per_server, vary=not a.no_vary, timeout=a.timeout, retries=a.retries,
            gpu_name=a.gpu_name)
    print(json.dumps(s))
    if s["errors"] or not s["ok"]:
        print(f"bench_vllm: {s['errors']} of {s['n']} calls failed, e.g. {s['error_examples'][:1]}: not a measurement")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
