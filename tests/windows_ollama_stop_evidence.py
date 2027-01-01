"""Observe one disposable Ollama slot across Stop and a subsequent NOVA turn."""

import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from threading import Thread
from time import perf_counter_ns, sleep
from uuid import uuid4

import httpx
import psutil


ROOT = Path(__file__).resolve().parents[1]


def run():
    sys.path.insert(0, str(ROOT))
    from desktop.worker.runtime import Runtime
    from nova.ollama import _owned_endpoint
    from nova.owned_worker import OwnedListener, request, unload
    from nova.session import desktop_session
    from nova.settings import Settings

    # This service only reads the previously prepared NOVA model snapshot.
    models = ROOT / "desktop/.cache/owned-models"
    assert models.is_dir()
    exe = shutil.which("ollama.exe")
    assert exe, "Ollama must already be installed"
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        port = reserve.getsockname()[1]
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("OLLAMA_")}
    env.update(OLLAMA_HOST=f"127.0.0.1:{port}", OLLAMA_MODELS=str(models), OLLAMA_DEBUG="1",
               OLLAMA_NUM_PARALLEL="1", OLLAMA_MAX_LOADED_MODELS="1", OLLAMA_NO_CLOUD="1", OLLAMA_NOPRUNE="1")
    server = psutil.Popen([exe, "serve"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
    messages = []

    def read_logs():
        markers = {"context for request finished": "scheduler_context_finished", "context canceled": "context_cancelled",
                   "client closing the connection": "client_closed", "sequence removed": "sequence_removed",
                   "sequence processing completed": "sequence_processing_completed", "slot released": "slot_released",
                   "runner.parallel=1": "single_slot", '"/api/chat"': "chat_handler_completed"}
        for line in server.stdout:
            lower = line.lower()
            found = [marker for term, marker in markers.items() if term in lower]
            if found:
                messages.append(dict(ns=perf_counter_ns(), markers=found))

    reader = Thread(target=read_logs, daemon=True)
    reader.start()
    listener = None
    descendants = []
    try:
        listener = OwnedListener(server.pid, port)
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=30) as client:
            for _ in range(150):
                try:
                    version = request(client, listener, "version")["version"]
                    break
                except (httpx.TransportError, RuntimeError):
                    sleep(0.1)
            else:
                raise AssertionError("The disposable Ollama server failed to start")
            request(client, listener, "generate", {"model": "gemma2:2b", "prompt": "", "keep_alive": -1,
                                                  "stream": False, "options": {"num_ctx": 8192}})
            descendants = server.children(recursive=True)
            session = str(uuid4())
            rt = Runtime(session)
            rt.ready(desktop_session(Settings(max_new_tokens=768), rt.await_review))

            def command(name, turn, **payload):
                rt.control(dict(version=1, sessionId=session, id=str(uuid4()), kind="command",
                                name=name, turnId=turn, payload=payload))

            def seen(name, turn):
                return any(row["name"] == name and row.get("turnId") == turn for row in rt.queue)

            def wait(name, turn):
                with rt.changed:
                    assert rt.changed.wait_for(lambda: seen(name, turn), timeout=12), name

            first = str(uuid4())
            scope = _owned_endpoint.set(listener)
            try:
                command("submit", first, text="List and describe 120 fictional ocean creatures.", mode="chat", origin="desktop")
                wait("reply.delta", first)
                sleep(0.1)
                stopped = perf_counter_ns()
                command("turn.cancel", first)
                wait("turn.ended", first)
                first_terminal = perf_counter_ns()
                assert not seen("reply.final", first) and not rt.controller.runtime.session.history
                assert next(row for row in rt.queue if row["name"] == "turn.ended")["payload"]["outcome"] == "cancelled"

                second = str(uuid4())
                resumed = perf_counter_ns()
                command("submit", second, text="Reply with just the word blue.", mode="chat", origin="desktop")
                wait("reply.delta", second)
                second_first = perf_counter_ns()
                wait("turn.ended", second)
                second_terminal = perf_counter_ns()
                second_result = next(row["payload"] for row in rt.queue if row["name"] == "reply.final" and row["turnId"] == second)
                assert second_result["status"] == "success"
            finally:
                _owned_endpoint.reset(scope)
            same_runners = {process.pid for process in descendants} == {process.pid for process in server.children(recursive=True)}
            unload(client, listener)
            assert not request(client, listener, "ps")["models"]
            sleep(0.1)
            return dict(version=version, single_slot_override=True, same_runner_processes=same_runners,
                        first_terminal_ms=(first_terminal - stopped)/1e6,
                        subsequent_first_delta_ms=(second_first - resumed)/1e6,
                        subsequent_terminal_ms=(second_terminal - resumed)/1e6,
                        log_observations=[dict(ms=round((row["ns"] - stopped)/1e6, 3), markers=row["markers"])
                                          for row in messages if row["ns"] >= stopped - 20_000_000], unloaded=True)
    finally:
        if listener:
            listener.close()
        if server.poll() is None:
            descendants = server.children(recursive=True)
            server.terminate()
            server.wait(10)
        _, alive = psutil.wait_procs(descendants, timeout=3)
        for process in alive:
            process.terminate()
        assert not psutil.wait_procs(alive, timeout=5)[1]
        reader.join(5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    result = json.dumps(run(), indent=2)
    (args.output / "ollama-stop.json").write_text(result + "\n", encoding="utf-8")
    print(result)
