"""Time native Stop over the packaged UI and authenticated worker using disposable peers."""

import argparse
from contextlib import ExitStack
import ctypes as c
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import socket
import sys
import tempfile
from threading import Event, Thread
from time import perf_counter_ns

import psutil
import win32con
import win32gui

from windows_d2_reassessment import app_window
from windows_event_horizon import EXE, ROOT, USER, resize
from windows_owned_service import await_value
from windows_release import start_release
from windows_text_cancellation import Automation


def setup(root):
    for package in ("nova", "agents", "desktop/protocol", "desktop/worker"):
        shutil.copytree(ROOT / package, root / package, ignore=shutil.ignore_patterns("__pycache__"))
    for source, target in [
        ("fixtures/m05_windows_worker.py", "nova/m05_windows_worker.py"),
        ("offline/sitecustomize.py", "nova/m05_offline_guard.py"),
        ("fixtures/owned_ollama_stub.py", "serve"),
    ]:
        shutil.copyfile(ROOT / "tests" / source, root / target)
    worker = root / "nova/owned_worker.py"
    import_line = "                from .session import desktop_session\n"
    code = worker.read_text(encoding="utf-8")
    assert code.count(import_line) == 1
    worker.write_text(code.replace(import_line, "                from .m05_windows_worker import install\n"
                                   "                install()\n" + import_line), encoding="utf-8")
    source = root / "source"
    manifest = source / "manifests/registry.ollama.ai/library/gemma2/2b"
    manifest.parent.mkdir(parents=True)
    model = b"Disposable M05.01 test model"
    digest = hashlib.sha256(model).hexdigest()
    manifest.write_text(json.dumps({"config": {"digest": "sha256:" + digest}, "layers": []}), encoding="utf-8")
    (source / "blobs").mkdir()
    (source / "blobs" / ("sha256-" + digest)).write_bytes(model)
    return dict(os.environ, NOVA_TEST_SCENARIO="m05-native", NOVA_MODEL_SOURCE=str(source),
                NOVA_OLLAMA_EXE=sys._base_executable)


def events(root, case):
    try:
        raw = (root / "m05-worker.jsonl").read_bytes()
    except FileNotFoundError:
        return []
    return [row for row in map(json.loads, raw.split(b"\n")[:-1]) if row["case"] == case]


def run_case(ui, root, prompt, case):
    dns = case.startswith("dns")
    connect = case.startswith("connect")
    received = []
    idle = Event()
    with ExitStack() as stack:
        peer = stack.enter_context(socket.socket(type=socket.SOCK_DGRAM if dns else socket.SOCK_STREAM))
        peer.bind(("127.0.0.1", 0))
        address = peer.getsockname()
        if not dns:
            peer.listen(1 if connect else 4)
        if connect:
            # Fill a single-entry Windows listener backlog with a held connection.
            stack.enter_context(socket.create_connection(address, timeout=2))

        def hold():
            while not idle.is_set():
                if not select.select([peer], [], [], 0.05)[0]:
                    continue
                if dns:
                    packet, _ = peer.recvfrom(512)
                    if b"m05-nova-fixture" in packet:
                        received.append(perf_counter_ns())
                    continue
                with peer.accept()[0] as client:
                    client.settimeout(2)
                    # Read only the synthetic request header. Send no response.
                    message = client.recv(4096)
                    if message.startswith((b"GET /fixture ", b"POST /fixture ")):
                        received.append(perf_counter_ns())
                    if case == "body":
                        client.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 12\r\nConnection: close\r\n\r\n")
                    idle.wait(2)

        if not connect:
            server = Thread(target=hold, daemon=True)
            server.start()
        (root / "m05-case.json").write_text(json.dumps(dict(case=case, port=address[1])), encoding="utf-8")
        try:
            ui.submit(prompt)
            stop = ui.element("Stop", enabled=True, kind="Button")
            if connect:
                await_value(lambda: any(row["event"] == "connect_pending" for row in events(root, case)), 4)
            else:
                await_value(lambda: received, 5)
            requested = perf_counter_ns()
            ui.click(stop)
            ui.element("Stop", enabled=False, kind="Button")
            ui_ack = perf_counter_ns()
            ui.element("Turn outcome unknown. Check any effects before retrying.")
            terminal_ui = perf_counter_ns()
            await_value(lambda: any(row["event"] == "terminal_frame_written" for row in events(root, case)), 3)
            rows = events(root, case)
            assert [row["event"] for row in rows].count("terminal_frame_written") == 1
            assert [row["event"] for row in rows].count("fixture_authorized") == 1
            stamps = {row["event"]: row for row in rows}
            assert stamps["worker_ack_written"]["accepted"]
            assert not {"unexpected_followup"} & stamps.keys() and "followup_refused" in stamps
            assert stamps["finish"]["disclosed"] and not stamps["finish"]["committed"]
            assert stamps["finish"]["history_count"] == 0 and not stamps["finish"]["pending"]
            assert stamps["terminal_frame_written"]["outcome"] == "unknown"
            assert stamps["terminal_frame_written"]["reason"] == "dispatched"
            operation = "dns_closed" if dns else {"read": "read_returned", "body": "body_read_returned",
                                                   "sdk": "sdk_returned"}.get(case, "connect_closed")
            if not connect:
                assert len(received) == 1

            def elapsed(ns):
                return round((ns - requested) / 1_000_000, 3)

            return dict(case=case, request_ns=requested, ui_ack_ms=elapsed(ui_ack),
                        worker_receive_ms=elapsed(stamps["worker_cancel_received"]["ns"]),
                        worker_ack_ms=elapsed(stamps["worker_ack_written"]["ns"]),
                        operation_exit_ms=elapsed(stamps[operation]["ns"]),
                        terminal_frame_ms=elapsed(stamps["terminal_frame_written"]["ns"]),
                        terminal_ui_ms=elapsed(terminal_ui), peer_requests=len(received),
                        terminal="unknown/dispatched", followup_requests=0, committed_turns=0)
        finally:
            idle.set()
            if not connect:
                server.join(3)


def run(output, case):
    with tempfile.TemporaryDirectory(prefix="windows-m05-", dir=output, ignore_cleanup_errors=True) as directory:
        root = Path(directory)
        assert root.resolve().is_relative_to(output.resolve())
        env = setup(root)
        env["WEBVIEW2_USER_DATA_FOLDER"] = str(root / "profile")
        host = start_release([str(EXE), "--synthetic-text"], cwd=root, env=env)
        ui = None
        try:
            window = await_value(lambda: app_window(host), 20)
            resize(window, 960, 640)
            ui = Automation(window)
            ui.element("Local worker ready", timeout=30)
            prompt = json.loads((ROOT / "desktop/protocol/synthetic-prompts.json").read_bytes())[0]
            row = json.dumps(run_case(ui, root, prompt, case))
            print(row, flush=True)
            with (output / "interruption-results.jsonl").open("a", encoding="utf-8") as file:
                file.write(row + "\n")
            win32gui.PostMessage(window, win32con.WM_CLOSE, 0, 0)
            assert host.wait(15) == 0
            assert json.loads((root / "desktop/.cache/owned-cleanup.json").read_bytes()) == {"unloaded": True, "job_empty": True}
        finally:
            if (trace := root / "m05-worker.jsonl").is_file():
                shutil.copyfile(trace, output / (case + "-worker-timestamps.jsonl"))
            if ui:
                ui.close()
            if host.poll() is None:
                if window := app_window(host):
                    win32gui.PostMessage(window, win32con.WM_CLOSE, 0, 0)
                try:
                    host.wait(10)
                except psutil.TimeoutExpired:
                    host.kill()
                    host.wait(10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    choices = ["dns", "dns-cancel", "connect", "connect-cancel", "read", "body", "sdk"]
    parser.add_argument("--cases", nargs="+", default=choices, choices=choices)
    args = parser.parse_args()
    USER.SetProcessDpiAwarenessContext(c.c_void_p(-4))
    assert not any(p.info["name"] == EXE.name for p in psutil.process_iter(["name"]))
    args.output.mkdir(parents=True, exist_ok=True)
    for case in args.cases:
        run(args.output, case)
