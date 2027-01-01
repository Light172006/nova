"""Windows desktop lifecycle worker. The native host owns all child processes."""
import ctypes as c
import hashlib
import json
import os
import re
import shutil
import socket
import struct
import sys
import time
from contextlib import ExitStack
from ctypes import wintypes as w
from pathlib import Path

import httpx

from .ollama import LocalChat, ModelError, _check_local, _local_tls_context, _owned_endpoint, embed
from .settings import load_settings

LIBRARY = Path("manifests/registry.ollama.ai/library")
MODELS = ("gemma2/2b", "all-minilm/latest")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def snapshot(source, dest):
    """Copy only local manifests and verified blobs. Publish manifests last."""
    source, dest = source.resolve(), dest.resolve()
    if source.is_relative_to(dest) or dest.is_relative_to(source):
        raise ModelError("The installed and owned model stores must be separate.")
    for tag in MODELS:
        manifest = source / LIBRARY / tag
        if not manifest.is_file() and tag.startswith("all-minilm/"):
            (dest / LIBRARY / tag).unlink(missing_ok=True)
            continue
        raw = manifest.read_bytes()
        spec = json.loads(raw)
        items = [spec["config"], *spec["layers"]]
        for item in items:
            key = item["digest"]
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", key):
                raise ModelError("Invalid installed model blob digest.")
            name = key.replace(":", "-")
            target = dest / "blobs" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_file() and digest(target) == key[7:]:
                continue
            temp = target.with_suffix(".partial")
            try:
                shutil.copyfile(source / "blobs" / name, temp)
                if digest(temp) != key[7:]:
                    raise ModelError("Installed model blob failed integrity verification.")
                temp.replace(target)
            finally:
                temp.unlink(missing_ok=True)
        target = dest / LIBRARY / tag
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(".partial")
        temp.write_bytes(raw)
        temp.replace(target)


class OwnedListener:
    def __init__(self, pid, port):
        if not 49152 <= port <= 65535:
            raise ModelError("Invalid dedicated loopback port.")
        self.pid, self.port = pid, port
        self.kernel = c.WinDLL("kernel32", use_last_error=True)
        self.kernel.OpenProcess.restype = w.HANDLE
        self.kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
        self.kernel.CloseHandle.argtypes = [w.HANDLE]
        self.handle = self.kernel.OpenProcess(0x100000, False, pid)
        if not self.handle:
            raise ModelError("Cannot hold the owned server process.")
        self.tcp_table = c.WinDLL("iphlpapi").GetExtendedTcpTable

    def close(self):
        self.kernel.CloseHandle(self.handle)

    def __call__(self):
        if self.kernel.WaitForSingleObject(self.handle, 0) != 258:
            raise ModelError("Owned Ollama exited.")
        size = w.DWORD()
        self.tcp_table(None, c.byref(size), False, 2, 3, 0)
        for _ in range(3):
            buf = c.create_string_buffer(size.value)
            result = self.tcp_table(buf, c.byref(size), False, 2, 3, 0)
            if result != 122:
                break
        if result:
            raise ModelError("Cannot verify the Ollama listener.")
        count = struct.unpack_from("<I", buf)[0]
        rows = struct.iter_unpack("<6I", buf.raw[4:4 + count * 24])
        owners = [(addr, pid) for _, addr, port, _, _, pid in rows
                  if socket.ntohs(port & 0xffff) == self.port]
        # Require the actual server PID, a stronger check than job membership alone.
        if owners != [(0x0100007f, self.pid)]:
            raise ModelError("Expected owned Ollama loopback listener is unavailable.")
        return f"http://127.0.0.1:{self.port}"


def request(client, listener, path, payload=None):
    url = listener() + "/api/" + path
    response = client.get(url) if payload is None else client.post(url, json=payload)
    data = response.raise_for_status().json()
    if not isinstance(data, dict) or "error" in data:
        raise ModelError("Unexpected owned Ollama response.")
    return data


def resident(client, listener):
    models = request(client, listener, "ps")["models"]
    if not isinstance(models, list):
        raise ModelError("Invalid running-model inventory.")
    return models


def unload(client, listener):
    deadline = time.monotonic() + 5
    last_error = None
    sent = set()
    while time.monotonic() < deadline:
        try:
            models = resident(client, listener)
            if not models:
                return
            for item in models:
                name = item["name"]
                if name in sent or time.monotonic() >= deadline:
                    continue
                try:
                    request(client, listener, "generate",
                            {"model": name, "prompt": "", "keep_alive": 0, "stream": False})
                    sent.add(name)
                except httpx.HTTPError as exc:
                    # Keep attempting other residents even if one runner is busy.
                    last_error = exc
        except httpx.HTTPError as exc:
            last_error = exc
        time.sleep(.1)
    if last_error is not None:
        raise last_error
    raise ModelError("Timed out waiting for empty owned residency.")


def worker(client, listener, status, smoke):
    settings = load_settings()
    model = "gemma2:2b"
    settings = settings.model_copy(update={"local_model": model})
    deadline = time.monotonic() + 10
    while True:
        try:
            version = request(client, listener, "version")["version"]
            break
        except (httpx.TransportError, ModelError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(.1)
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        version = "unrecognized"
    items = request(client, listener, "tags")["models"]
    installed = next((item for item in items if item.get("name") == model), None)
    if not installed or not re.fullmatch(r"[a-f0-9]{64}", installed.get("digest", "")):
        raise ModelError("Installed Gemma 2 2B was not verified.")
    _check_local(model)
    request(client, listener, "generate",
            {"model": model, "prompt": "", "stream": False,
             "keep_alive": -1, "options": {"num_ctx": settings.context_tokens}})
    placement = next((item for item in resident(client, listener)
                      if item.get("name") == model), None)
    if not placement or placement["digest"] != installed["digest"]:
        raise ModelError("Warmed model identity or placement could not be verified.")
    size, vram = placement["size"], placement["size_vram"]
    if not isinstance(size, int) or not isinstance(vram, int) or not 0 <= vram <= size or not size:
        raise ModelError("Invalid model placement.")
    proof = {"state": "ready", "version": version, "digest": placement["digest"],
             "context": settings.context_tokens, "size": size, "size_vram": vram,
             "worker_pid": os.getpid(), "server_pid": listener.pid, "port": listener.port}
    if smoke:
        chat = LocalChat(settings)
        proof["chat"] = bool(chat.generate([{"role": "user", "content": "Say hello in one word."}]))
        proof["embedding_dimensions"] = len(embed("Synthetic embedding verification"))
    temp = status.with_suffix(".tmp")
    temp.write_text(json.dumps(proof), encoding="utf-8")
    temp.replace(status)
    return settings


def main():
    action, *args = sys.argv[1:]
    if action == "prepare":
        snapshot(*(Path(arg) for arg in args))
        return
    pid, port, result, smoke, *handles = args
    listener = OwnedListener(int(pid), int(port))
    scope = _owned_endpoint.set(listener)
    try:
        with httpx.Client(verify=_local_tls_context(), trust_env=False, follow_redirects=False,
                          timeout=1.5 if action == "unload" else 90) as client:
            if action == "unload":
                try:
                    unload(client, listener)
                except Exception as exc:
                    diagnostic = {"error": type(exc).__name__}
                    if isinstance(exc, httpx.HTTPStatusError):
                        diagnostic["status"] = exc.response.status_code
                    Path(result).with_name("owned-unload.json").write_text(
                        json.dumps(diagnostic), encoding="utf-8")
                    raise
            else:
                from desktop.worker.auth import connect
                from desktop.worker.runtime import Runtime
                from .session import desktop_session

                with ExitStack() as stack:
                    session, reader, writer = connect(stack, handles)

                    def initialize(runtime):
                        settings = worker(client, listener, Path(result), smoke == "1")
                        return desktop_session(settings, runtime.await_review, synthetic=smoke == "synthetic-text")

                    Runtime(session).serve(reader, writer, initialize, health=listener)
    finally:
        _owned_endpoint.reset(scope)
        listener.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # No prompts, environment details or provider response bodies go into logs.
        print(f"Owned Ollama worker failed ({type(exc).__name__}).", file=sys.stderr)
        raise SystemExit(1)
