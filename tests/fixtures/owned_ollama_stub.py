"""Synthetic Ollama process for Windows lifecycle tests. Listens only on loopback."""
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

MODE = os.environ["NOVA_TEST_SCENARIO"]
ROOT = Path.cwd()
host, port = os.environ["OLLAMA_HOST"].split(":")
assert host == "127.0.0.1"
port = int(port)
first_attempt = not (ROOT / "offered-port").exists()
if first_attempt:
    (ROOT / "offered-port").write_text(str(port))
if MODE == "startup":
    sys.exit(17)
if MODE == "collision" and first_attempt:
    # The test driver binds the released port instead of this process.
    time.sleep(60)
    sys.exit(18)


class Handler(BaseHTTPRequestHandler):
    active = False
    model = {"name": "gemma2:2b", "digest": "a" * 64, "size": 1, "size_vram": 0}

    def send(self, status, data):
        with (ROOT / "requests").open("a", encoding="utf-8") as log:
            log.write(self.path + "\n")
        payload = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path == "/api/version":
            self.send(200, {"version": "test-fixture"})
        elif self.path == "/api/tags":
            self.send(200, {"models": [self.model]})
        elif self.path == "/api/ps":
            self.send(200, {"models": [self.model] if Handler.active else []})
        else:
            self.send(404, {})

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/chat":
            self.send(200, {"message": {"content": "Synthetic"}, "done": True})
        elif self.path == "/api/embed":
            self.send(200, {"embeddings": [[1.0]]})
        elif self.path == "/api/show":
            self.send(200, {"details": {"family": "fixture"}})
        elif self.path == "/api/generate" and data.get("keep_alive") == 0:
            Handler.active = False
            self.send(200, {"done": True})
        elif self.path == "/api/generate" and MODE == "warm":
            self.send(500, {"error": "synthetic warm failure"})
        elif self.path == "/api/generate":
            Handler.active = True
            self.send(200, {"done": True})
        else:
            self.send(404, {})


with HTTPServer((host, port), Handler) as server:
    server.serve_forever()
