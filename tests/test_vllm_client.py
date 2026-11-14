"""kit.vllm_client against a fake OpenAI-compatible server: health means OUR model behind OUR key,
thread-safe round-robin, finish_reason surfaced, 4xx not retried."""
import json
import threading
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from kit.vllm_client import ChatClient, MultiClient, image_part, make_client, text_part


class _Fake(BaseHTTPRequestHandler):
    calls: list = []
    key = "k123"

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {})
        if self.headers.get("Authorization") != f"Bearer {_Fake.key}":
            return self._send(401, {"error": "bad key"})
        self._send(200, {"data": [{"id": "fake"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Fake.calls.append((self.server.server_address[1], body))
        if body.get("max_tokens", 1) < 0:
            return self._send(400, {"error": "bad request"})
        finish = "length" if body.get("max_tokens") == 3 else "stop"
        self._send(200, {"choices": [{"message": {"content": "ok"}, "finish_reason": finish}]})


@pytest.fixture
def servers():
    out = []
    for _ in range(2):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _Fake)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        out.append(srv)
    _Fake.calls = []
    yield [f"http://127.0.0.1:{s.server_address[1]}" for s in out]
    for s in out:
        s.shutdown()


def test_health_requires_our_key_and_model(servers, monkeypatch):
    monkeypatch.setenv("VLLM_API_KEY", "k123")
    assert ChatClient(servers[0], "fake").health()
    assert not ChatClient(servers[0], "other-model").health()        # a sibling job's server is not ours
    assert not ChatClient(servers[0], "fake", api_key="wrong").health()


def test_chat_full_returns_finish_reason_and_4xx_is_not_retried(servers):
    c = ChatClient(servers[0], "fake", retries=3)
    assert c.chat_full([{"role": "user", "content": "x"}], max_tokens=3) == ("ok", "length")
    assert c.chat([{"role": "user", "content": "x"}]) == "ok"
    n = len(_Fake.calls)
    with pytest.raises(urllib.error.HTTPError):
        c.chat([{"role": "user", "content": "x"}], max_tokens=-1)
    assert len(_Fake.calls) == n + 1


def test_multiclient_round_robins_evenly_from_threads(servers, monkeypatch):
    monkeypatch.setenv("VLLM_API_KEY", "k123")
    c = make_client(",".join(servers) + "/", "fake")
    assert isinstance(c, MultiClient) and c.health() and len(c.urls) == 2
    with ThreadPoolExecutor(16) as ex:
        list(ex.map(lambda _: c.chat([{"role": "user", "content": "x"}]), range(100)))
    ports = [p for p, _ in _Fake.calls]
    assert sorted(set(ports)) and abs(ports.count(ports[0]) - 50) == 0
    assert isinstance(make_client(servers[0], "fake"), ChatClient)


def test_message_parts(tmp_path):
    assert text_part("x") == {"type": "text", "text": "x"}
    p = tmp_path / "a.png"
    p.write_bytes(b"\x89PNG")
    assert image_part(p)["image_url"]["url"].startswith("data:image/png;base64,")
