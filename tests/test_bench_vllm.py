"""kit.bench_vllm against fake OpenAI-compatible servers (no network, no GPU): round-robin over the
replicas, bounded concurrency, distinct prompts, images cycled, failures make the point fail; and
jobs/bench_vllm.sbatch end to end with a stub `vllm` that starts one fake server per GPU."""
import json
import os
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from kit.bench_vllm import main, messages_for, run

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import scaling_study  # noqa: E402


class _Fake(BaseHTTPRequestHandler):
    key = "k-bench"
    calls: list = []
    lock = threading.Lock()
    inflight = 0
    max_inflight = 0
    delay = 0.0
    fail_every = 0

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers.get("Authorization") != f"Bearer {_Fake.key}":
            return self._send(401, {"error": "not our key"})
        with _Fake.lock:
            _Fake.calls.append((self.server.server_address[1], body))
            _Fake.inflight += 1
            _Fake.max_inflight = max(_Fake.max_inflight, _Fake.inflight)
        try:
            time.sleep(_Fake.delay)
            text = body["messages"][0]["content"][0]["text"]
            i = int(text[1:text.index("]")])
            if _Fake.fail_every and i >= 0 and i % _Fake.fail_every == 0:
                return self._send(500, {"error": "boom"})
            self._send(200, {"choices": [{"message": {"content": "a short answer"}, "finish_reason": "stop"}]})
        finally:
            with _Fake.lock:
                _Fake.inflight -= 1


@pytest.fixture
def servers(monkeypatch):
    monkeypatch.setenv("VLLM_API_KEY", _Fake.key)
    _Fake.calls, _Fake.inflight, _Fake.max_inflight, _Fake.delay, _Fake.fail_every = [], 0, 0, 0.0, 0
    srvs = [ThreadingHTTPServer(("127.0.0.1", 0), _Fake) for _ in range(2)]
    for s in srvs:
        threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    yield [f"http://127.0.0.1:{s.server_address[1]}" for s in srvs]
    for s in srvs:
        s.shutdown()


def test_round_robin_over_replicas_with_distinct_prompts(servers, tmp_path):
    s = run(",".join(servers), "fake", 40, tmp_path, per_server=3, warmup_per_server=1, retries=1)
    assert (s["gpus"], s["n"], s["ok"], s["errors"], s["concurrency"]) == (2, 40, 40, 0, 6)
    assert s["calls_per_min"] == s["throughput_per_min"] > 0 and s["finish_reasons"] == {"stop": 40}
    assert s["latency_s"]["p50"] <= s["latency_s"]["p99"] <= s["latency_s"]["max"]
    assert sorted(Counter(p for p, _ in _Fake.calls).values()) == [21, 21]      # 20 timed + 1 warm-up each
    texts = [b["messages"][0]["content"][0]["text"] for _, b in _Fake.calls]
    assert len(set(texts)) == 42                                               # no prefix-cache shortcut
    assert all(b["temperature"] == 0.0 and b["max_tokens"] == 32 and b["model"] == "fake" for _, b in _Fake.calls)
    assert json.loads((tmp_path / "stats.json").read_text())["servers"] == servers


def test_concurrency_is_bounded(servers, tmp_path):
    _Fake.delay = 0.05
    s = run(",".join(servers), "fake", 24, tmp_path, per_server=2, warmup_per_server=0, retries=1)
    assert s["ok"] == 24 and s["concurrency"] == 4 and 2 <= _Fake.max_inflight <= 4


def test_images_cycle_through_the_pool(servers, tmp_path):
    pool = []
    for name in "abc":
        f = tmp_path / f"{name}.png"
        f.write_bytes(b"\x89PNG" + name.encode())
        pool.append(f)
    s = run(servers[0], "fake", 6, tmp_path / "out", image_paths=pool, images_per_call=5, warmup_per_server=0, retries=1)
    assert s["images_per_call"] == 2 and s["image_pool"] == 3 and s["gpus"] == 1     # capped at the server's 2
    uri = {p.name: messages_for(0, "x", [__import__("kit.vllm_client").vllm_client.image_part(p)], 1)[0]["content"][1]
           ["image_url"]["url"] for p in pool}
    by_call = {}
    for _, b in _Fake.calls:
        parts = b["messages"][0]["content"]
        i = int(parts[0]["text"][1:parts[0]["text"].index("]")])
        assert "image" in parts[0]["text"]                                     # the default prompt asks about it
        by_call[i] = [next(k for k, v in uri.items() if v == q["image_url"]["url"]) for q in parts[1:]]
    names = [p.name for p in pool]
    assert by_call == {i: [names[(2 * i) % 3], names[(2 * i + 1) % 3]] for i in range(6)}


def test_failed_calls_make_the_point_fail(servers, tmp_path, capsys):
    _Fake.fail_every = 5                                                       # calls 0, 5, 10 fail
    rc = main(["--servers", servers[0], "--model", "fake", "--n", "12", "--retries", "1", "--warmup-per-server", "0",
               "--concurrency", "4", "--out", str(tmp_path)])
    s = json.loads((tmp_path / "stats.json").read_text())
    assert rc == 1 and (s["ok"], s["errors"]) == (9, 3) and "RuntimeError" in s["error_examples"][0]
    assert "not a measurement" in capsys.readouterr().out


def test_another_jobs_server_is_never_measured(servers, tmp_path, monkeypatch):
    monkeypatch.setenv("VLLM_API_KEY", "a-sibling-jobs-key")
    s = run(servers[0], "fake", 5, tmp_path, warmup_per_server=0, retries=1)
    assert (s["ok"], s["errors"]) == (0, 5) and "401" in s["error_examples"][0]
    with pytest.raises(ValueError):
        run(servers[0], "fake", 0, tmp_path)


# ---------- jobs/bench_vllm.sbatch on the laptop: stub module/conda, a fake `vllm` per GPU ----------
FAKE_VLLM = r'''
import os, socket, sys
args = sys.argv[1:]
if args == ["--version"]:
    sys.exit(print("fake-vllm 0"))
assert args[0] == "serve", args
opt = lambda name: args[args.index(name) + 1]
port, key, model = int(opt("--port")), opt("--api-key"), opt("--served-model-name")
sock = socket.socket()                     # listen BEFORE the slow imports: an early health probe then
sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)   # waits in the backlog instead of being
sock.bind((opt("--host"), port))           # refused (which would cost the loop's 10 s retry)
sock.listen(64)
import json, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
with open(os.environ["FAKE_VLLM_PIDS"], "a") as f:
    f.write(f"{os.getpid()}\n")
lock = threading.Lock()
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def _send(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def _ours(self):
        return self.headers.get("Authorization") == f"Bearer {key}"
    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {})
        self._send(200, {"data": [{"id": model}]}) if self._ours() else self._send(401, {})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if not self._ours() or body.get("model") != model:
            return self._send(401, {})
        with lock, open(os.environ["FAKE_VLLM_LOG"], "a") as f:
            f.write(f"{port} {os.environ.get('CUDA_VISIBLE_DEVICES')}\n")
        self._send(200, {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]})
srv = ThreadingHTTPServer(sock.getsockname(), H, bind_and_activate=False)
srv.socket.close()
srv.socket = sock
srv.serve_forever()
'''


def _exe(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _free_job_id() -> tuple[int, int]:
    """A SLURM_JOB_ID whose vLLM port block (_vllm_common.sh: 20000 + id % 5000 * 8) is free here."""
    start = os.getpid() % 5000
    for jid in range(start, start + 5000):
        base = 20000 + jid % 5000 * 8
        try:
            for port in (base, base + 1):
                with socket.socket() as s:
                    s.bind(("127.0.0.1", port))
            return jid, base
        except OSError:
            continue
    pytest.skip("no free port block for the fake vLLM servers")


def test_bench_vllm_job_measures_every_gpu_count_in_one_allocation(tmp_path):
    proj = tmp_path / "proj"
    for d in ("scripts", "jobs", "src", "config"):
        shutil.copytree(ROOT / d, proj / d, ignore=shutil.ignore_patterns("__pycache__"))
    env_text = next(p for p in (ROOT / "kit.env.example", ROOT / "kit.env") if p.exists()).read_text()   # a project has kit.env
    for k, v in {"optical-classifier-fullwave": "demo", "shresthr": "tester", "anakano_429": "acct", "slipstr34m": "me"}.items():
        env_text = env_text.replace(k, v)
    paths = {"KIT_CLUSTER_PROJECT_ROOT": tmp_path / "project", "KIT_CLUSTER_PATH": "/cluster/clone",
             "KIT_CLUSTER_ARTIFACTS": tmp_path / "artifacts", "KIT_CLUSTER_SCRATCH_ROOT": tmp_path / "scratch",
             "KIT_CLUSTER_SCRATCH": tmp_path / "scratch" / "demo", "KIT_CLUSTER_HF_HOME": tmp_path / "scratch" / "hf_home",
             "KIT_CLUSTER_CPU_ENV": tmp_path / "envs" / "cpu", "KIT_CLUSTER_SERVE_ENV": tmp_path / "envs" / "serve"}
    (proj / "kit.env").write_text(env_text + "\n" + "".join(f'{k}="{v}"\n' for k, v in paths.items()))
    serve_bin = tmp_path / "envs" / "serve" / "bin"
    serve_bin.mkdir(parents=True)
    _exe(serve_bin / "python", f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    (tmp_path / "fake_vllm.py").write_text(FAKE_VLLM)
    _exe(serve_bin / "vllm", f'#!/bin/sh\nexec "{sys.executable}" -S -E "{tmp_path / "fake_vllm.py"}" "$@"\n')
    # first exec of a new executable is slow on macOS (~0.1 s scan): warm it, or the first health probe
    # of serve_vllm_multi.sh beats the fake server and costs the loop's 10 s retry
    subprocess.run([str(serve_bin / "vllm"), "--version"], capture_output=True, check=True)
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    _exe(stubs / "module", "#!/bin/sh\nexit 0\n")
    _exe(stubs / "conda", "#!/bin/sh\necho 'conda() { [ \"$1\" = activate ] && export CONDA_PREFIX=\"$2\"; return 0; }'\n")
    jid, base = _free_job_id()
    pids, log = tmp_path / "pids.txt", tmp_path / "calls.txt"
    env = {k: v for k, v in os.environ.items() if k != "VLLM_API_KEY"}
    env.update(PATH=f"{stubs}:{os.environ['PATH']}", PYTHONPATH=str(proj / "src"), SLURM_SUBMIT_DIR=str(proj),
               SLURM_JOB_ID=str(jid), CUDA_VISIBLE_DEVICES="0,1", CONC="2", MAX_TOKENS="8",
               FAKE_VLLM_PIDS=str(pids), FAKE_VLLM_LOG=str(log))
    try:
        p = subprocess.run(["bash", str(proj / "jobs" / "bench_vllm.sbatch"), "12"], cwd=proj, env=env,
                           capture_output=True, text=True, timeout=300)
        assert p.returncode == 0, p.stdout + p.stderr
        assert "BENCH_VLLM_DONE" in p.stdout
        scaling = tmp_path / "artifacts" / "scaling"
        g1, g2 = (json.loads((scaling / f"vllm_{jid}_g{g}.json").read_text()) for g in (1, 2))
        assert (g1["gpus"], g1["ok"], g1["concurrency"], g1["servers"]) == (1, 12, 2, [f"http://127.0.0.1:{base}"])
        assert (g2["gpus"], g2["ok"], g2["concurrency"], g2["errors"]) == (2, 12, 4, 0)
        # g=1: 2 warm-up + 12 on GPU 0; g=2: 2 warm-up + 6 on each GPU
        assert Counter(log.read_text().split("\n")[:-1]) == {f"{base} 0": 22, f"{base + 1} 1": 8}
        t = scaling_study.scaling_table(scaling_study.load(str(scaling / f"vllm_{jid}_g*.json")), x="gpus",
                                        metric="calls_per_min", warn=pytest.fail)
        assert [r["gpus"] for r in t] == [1, 2]
        for pid in map(int, pids.read_text().split()):                         # stop_vllm ran on exit
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)
    finally:
        for pid in (map(int, pids.read_text().split()) if pids.exists() else ()):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
