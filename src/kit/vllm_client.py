"""Minimal OpenAI-compatible chat clients for local vLLM servers (no SDK dependency).

    c = ChatClient("http://127.0.0.1:8000", model="Qwen/Qwen3-VL-8B-Instruct")
    text = c.chat([{"role": "user", "content": [text_part("hi"), image_part(png_path)]}])
    text, finish = c.chat_full(...)          # finish_reason: "stop", "length", ...

    many = make_client(os.environ["VLLM_URLS"], model)        # round-robin over serve_vllm_multi.sh instances

Images travel as base64 data URIs. Requests retry on connection errors (the server may still be
loading) and on HTTP 5xx; 4xx is a caller error and raises immediately. The server does the
batching; call these from a thread pool — every method is thread-safe (no shared mutable state
except the round-robin counter, which is locked).

Each job's vLLM server is started with a random `--api-key` (scripts/serve_vllm*.sh exports it as
VLLM_API_KEY), and clients send it, so a sibling job's server on the same node can never answer
our requests. This is a per-job localhost token, not a credential.
"""
from __future__ import annotations

import base64
import itertools
import json
import mimetypes
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path


def text_part(text: str) -> dict:
    return {"type": "text", "text": text}


def image_part(path: Path | str) -> dict:
    p = Path(path)
    mime = mimetypes.guess_type(p.name)[0] or "image/png"
    data = base64.b64encode(p.read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}}


class ChatClient:
    def __init__(self, base_url: str, model: str, timeout: float = 300.0, retries: int = 6, api_key: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.retries = retries
        self.api_key = api_key if api_key is not None else os.environ.get("VLLM_API_KEY") or None

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def health(self) -> bool:
        """True when OUR server answers: /health is up and /v1/models lists our model (with our key)."""
        try:
            with urllib.request.urlopen(f"{self.base_url}/health", timeout=5) as r:
                if r.status != 200:
                    return False
            req = urllib.request.Request(f"{self.base_url}/v1/models", headers=self._headers())
            with urllib.request.urlopen(req, timeout=5) as r:
                ids = [m["id"] for m in json.loads(r.read())["data"]]
            return self.model in ids
        except (urllib.error.URLError, OSError, ValueError, KeyError):
            return False

    def wait_healthy(self, max_wait_s: float = 1800, every_s: float = 10) -> bool:
        t0 = time.time()
        while time.time() - t0 < max_wait_s:
            if self.health():
                return True
            time.sleep(every_s)
        return False

    def chat_full(self, messages: list[dict], max_tokens: int = 512, temperature: float = 0.7, seed: int | None = None,
                  **extra) -> tuple[str, str]:
        body = {"model": self.model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature}
        if seed is not None:
            body["seed"] = seed
        body.update(extra)
        data = json.dumps(body).encode()
        last = None
        for attempt in range(self.retries):
            req = urllib.request.Request(f"{self.base_url}/v1/chat/completions", data=data, headers=self._headers(),
                                         method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    out = json.loads(r.read())
                choice = out["choices"][0]
                return choice["message"]["content"] or "", choice.get("finish_reason") or ""
            except urllib.error.HTTPError as e:
                last = e
                if e.code < 500:
                    raise
            except (urllib.error.URLError, OSError, TimeoutError) as e:
                last = e
            time.sleep(min(2 ** attempt, 30))
        raise RuntimeError(f"chat failed after {self.retries} attempts against {self.base_url}: {last}")

    def chat(self, messages: list[dict], **kw) -> str:
        return self.chat_full(messages, **kw)[0]


class MultiClient:
    """Round-robin over several ChatClients (one vLLM instance per GPU). Each call picks the next
    server under a lock and keeps it for its retries, so concurrent threads spread evenly."""

    def __init__(self, clients: list[ChatClient]):
        if not clients:
            raise ValueError("MultiClient needs at least one client")
        self.clients = clients
        self.model = clients[0].model
        self._cycle = itertools.cycle(range(len(clients)))
        self._lock = threading.Lock()

    @property
    def urls(self) -> list[str]:
        return [c.base_url for c in self.clients]

    def _next(self) -> ChatClient:
        with self._lock:
            return self.clients[next(self._cycle)]

    def health(self) -> bool:
        return all(c.health() for c in self.clients)

    def wait_healthy(self, max_wait_s: float = 1800, every_s: float = 10) -> bool:
        return all(c.wait_healthy(max_wait_s, every_s) for c in self.clients)

    def chat_full(self, messages: list[dict], **kw) -> tuple[str, str]:
        return self._next().chat_full(messages, **kw)

    def chat(self, messages: list[dict], **kw) -> str:
        return self.chat_full(messages, **kw)[0]


def make_client(servers: str, model: str, **kw) -> ChatClient | MultiClient:
    """'url' -> ChatClient; 'url1,url2,...' -> MultiClient (round-robin)."""
    urls = [u.strip().rstrip("/") for u in servers.split(",") if u.strip()]
    if len(urls) == 1:
        return ChatClient(urls[0], model, **kw)
    return MultiClient([ChatClient(u, model, **kw) for u in urls])
