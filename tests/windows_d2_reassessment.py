"""Observe only disposable NOVA WebView2 profiles and synthetic desktop turns."""

import argparse
from collections import Counter
import ctypes as ct
import ipaddress
import json
import os
from pathlib import Path
import socketserver
from threading import Event, Thread
import time
from urllib.parse import urlsplit

import psutil
import win32con
import win32gui
import win32process

from windows_event_horizon import EXE, ROOT, USER
from windows_owned_service import await_value, read
from windows_release import start_release
from windows_text_cancellation import Automation, millis, ready_after, sockets


class RejectProxy(socketserver.StreamRequestHandler):
    """Record only CONNECT authorities. This proxy never opens an upstream socket."""

    def handle(self):
        self.request.settimeout(2)
        parts = self.rfile.readline(4096).decode("ascii", errors="replace").strip().split()
        if len(parts) == 3 and parts[0] == "CONNECT":
            host = urlsplit("//" + parts[1]).hostname
            if host:
                self.server.authorities[host] += 1
        self.wfile.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")


def observe(root, profile, done, result):
    start = time.perf_counter()
    children = {}
    sockets = {}
    while not done.is_set():
        try:
            for process in root.children(recursive=True):
                if process.pid in children:
                    continue
                if process.name().lower() != "msedgewebview2.exe":
                    continue
                args = process.cmdline()
                role = next((arg.removeprefix("--type=") for arg in args if arg.startswith("--type=")), "browser")
                if "--utility-sub-type=network.mojom.NetworkService" in args:
                    role = "network-service"
                isolated = any(arg.startswith("--user-data-dir=") and
                               Path(arg.split("=", 1)[1]).resolve().is_relative_to(profile) for arg in args)
                children[process.pid] = role
                result["processes"].append(dict(pid=process.pid, parent=process.ppid(), role=role, isolated_profile=isolated))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            result["process_sample_races"] += 1
        try:
            for conn in psutil.net_connections("tcp"):
                if conn.pid not in children or not conn.raddr:
                    continue
                if not ipaddress.ip_address(conn.raddr.ip).is_global:
                    continue
                key = (conn.pid, conn.laddr.port, conn.raddr.ip, conn.raddr.port)
                if key not in sockets:
                    sockets[key] = dict(key=key, role=children[conn.pid], states=[], first_ms=millis(start))
                    result["external_sockets"].append(sockets[key])
                if conn.status not in sockets[key]["states"]:
                    sockets[key]["states"].append(conn.status)
        except psutil.AccessDenied:
            result["socket_sample_errors"] += 1
        done.wait(.025)


def summarize_netlog(path):
    if not path.is_file():
        return {"available": False}
    log = json.loads(path.read_text(encoding="utf-8"))
    event_types = log["constants"]["logEventTypes"]
    requests = Counter()
    for event in log["events"]:
        if event["type"] != event_types.get("URL_REQUEST_START_JOB"):
            continue
        params = event.get("params", {})
        url = urlsplit(params.get("url", ""))
        if url.scheme in ("http", "https") and url.hostname:
            requests[(params.get("method", "unknown"), url.hostname)] += 1
    return {"available": True, "url_requests": [dict(method=method, host=host, count=count)
                                                  for (method, host), count in sorted(requests.items())]}


def app_window(host):
    window = win32gui.FindWindow("Tauri Window", "NOVA")
    return window if window and win32process.GetWindowThreadProcessId(window)[1] == host.pid else None


def run(output, mode, profile, proxy=None, hold=5):
    target = output / mode
    target.mkdir()
    log = target / "netlog.json"
    flags = [f'--log-net-log="{log}"', "--net-log-capture-mode=Default"]
    if proxy:
        flags.extend([f"--proxy-server=http://127.0.0.1:{proxy.server_address[1]}",
                      "--proxy-bypass-list=tauri.localhost;ipc.localhost;localhost;127.0.0.1"])
    env = dict(os.environ, WEBVIEW2_USER_DATA_FOLDER=str(profile),
               WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=" ".join(flags))
    host = start_release([str(EXE), "--synthetic-text"], cwd=ROOT, env=env)
    result = dict(mode=mode, host_pid=host.pid, processes=[], external_sockets=[],
                  process_sample_races=0, socket_sample_errors=0)
    done = Event()
    observer = Thread(target=observe, args=(host, profile, done, result), daemon=True)
    observer.start()
    ui = None
    try:
        window = await_value(lambda: app_window(host), 20)
        ui = Automation(window)
        proof = await_value(lambda: ready_after(host, 0), 90)
        ui.element("Local worker ready")
        prompts = json.loads((ROOT / "desktop/protocol/synthetic-prompts.json").read_bytes())
        start = ui.submit(prompts[0])
        ui.element("Copy response", enabled=True, kind="Button")
        result["synthetic_final_ms"] = millis(start)
        if mode == "warm":
            baseline = sockets(proof)
            ui.submit(prompts[1])
            ui.element("Streaming response")
            active = sockets(proof) - baseline
            assert active, "Expected new owned generation socket"
            stop = ui.element("Stop", enabled=True, kind="Button")
            stop_at = time.perf_counter()
            ui.click(stop)
            ui.element("Turn cancelled")
            result["cancel_display_ms"] = millis(stop_at)
            assert not sockets(proof) & active
            started = ui.submit(prompts[0])
            ui.element("Copy response", enabled=True, kind="Button")
            result["subsequent_local_final_ms"] = millis(started)
        # Observe the warmed profile after the last synthetic request too.
        time.sleep(hold)
        win32gui.PostMessage(window, win32con.WM_CLOSE, 0, 0)
        assert host.wait(15) == 0
        result["cleanup"] = read("owned-cleanup.json")
        assert result["cleanup"] == {"unloaded": True, "job_empty": True}
    finally:
        done.set()
        observer.join(5)
        if ui:
            ui.close()
        if host.poll() is None:
            host.kill()
            host.wait(10)
        result["netlog"] = summarize_netlog(log)
        if proxy:
            result["rejected_proxy_authorities"] = dict(proxy.authorities)
        report = json.dumps(result, indent=2)
        (target / "summary.json").write_text(report + "\n", encoding="utf-8")
        print(report, flush=True)
        assert any(row["role"] == "browser" and row["isolated_profile"] for row in result["processes"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--warm-recheck", type=Path, help="Reuse a prior disposable direct profile")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True)
    USER.SetProcessDpiAwarenessContext(ct.c_void_p(-4))
    assert not any(p.info["name"] == EXE.name for p in psutil.process_iter(["name"]))
    if args.warm_recheck:
        existing = args.warm_recheck.resolve()
        assert (existing / "direct-profile/EBWebView").is_dir() and (existing / "warm/summary.json").is_file()
        for trial in range(1, 4):
            run(output, f"warm-recheck-{trial}", existing / "direct-profile", hold=15)
        raise SystemExit(0)
    profile = output / "direct-profile"
    run(output, "fresh", profile)
    run(output, "warm", profile)
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), RejectProxy) as proxy:
        proxy.authorities = Counter()
        server = Thread(target=proxy.serve_forever, daemon=True)
        server.start()
        try:
            run(output, "rejecting-proxy", output / "proxy-profile", proxy)
        finally:
            proxy.shutdown()
            server.join()
