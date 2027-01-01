"""Exercise synthetic turns in the packaged Windows release and real owned Ollama."""

import argparse
import ctypes as ct
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import time
from threading import Thread

import psutil
import win32api
import win32con
import win32gui
import win32process

from windows_event_horizon import capture, EXE, resize, ROOT, USER
from windows_owned_service import await_value, read
from windows_release import start_release


class Automation:
    def __init__(self, window):
        self.worker = sp.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", f"""
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$window = [Windows.Automation.AutomationElement]::FromHandle([IntPtr]{window})
while ($null -ne ($line = [Console]::ReadLine())) {{
    $rows = foreach ($item in $window.FindAll('Descendants', [Windows.Automation.Condition]::TrueCondition)) {{
        $info = $item.Current
        if (!$info.Name -or $info.IsOffscreen -or $info.BoundingRectangle.Width -le 0) {{ continue }}
        if ($line.StartsWith('set:') -and $info.ControlType -eq [Windows.Automation.ControlType]::Edit -and $info.Name -eq 'Ask NOVA') {{
            $pattern = $item.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern)
            $pattern.SetValue([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($line.Substring(4))))
        }} elseif ($line.StartsWith('click:') -and $info.Name -eq $line.Substring(6) -and $info.ControlType -eq [Windows.Automation.ControlType]::Button) {{
            $item.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
        }} elseif ($line -eq 'scroll' -and $info.Name -eq 'Response content') {{
            $pattern = $item.GetCurrentPattern([Windows.Automation.ScrollPattern]::Pattern)
            $before = $pattern.Current.VerticalScrollPercent
            $pattern.SetScrollPercent(-1, 100)
            @{{ before = $before; after = $pattern.Current.VerticalScrollPercent }}
        }} else {{
            $r = $info.BoundingRectangle
            @{{ name=$info.Name; enabled=$info.IsEnabled; focused=$info.HasKeyboardFocus;
               type=$info.ControlType.ProgrammaticName; x=[int]($r.X + $r.Width/2); y=[int]($r.Y + $r.Height/2) }}
        }}
    }}
    ConvertTo-Json -InputObject @($rows) -Compress
}}
"""], stdin=sp.PIPE, stdout=sp.PIPE, text=True, encoding="utf-8", creationflags=sp.CREATE_NO_WINDOW)
        self.window = window

    def query(self, command="read"):
        self.worker.stdin.write(command + "\n")
        self.worker.stdin.flush()
        return json.loads(self.worker.stdout.readline())

    def element(self, name, *, enabled=None, focused=None, kind=None, timeout=20):
        def find():
            return next((row for row in self.query() if row["name"].strip().casefold() == name.casefold()
                         and (enabled is None or row["enabled"] == enabled)
                         and (focused is None or row["focused"] == focused)
                         and (kind is None or row["type"] == "ControlType." + kind)), None)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if row := find():
                return row
            time.sleep(.01)
        names = [row["name"] for row in self.query()[:24]]
        raise AssertionError(f"Expected UI Automation element {name!r}. Observed {names!r}")

    def click(self, item):
        assert item["enabled"]
        if win32gui.GetForegroundWindow() != self.window and item["type"] == "ControlType.Button":
            self.query("click:" + item["name"])
            return
        point = item["x"], item["y"]
        assert win32gui.GetForegroundWindow() == self.window
        assert win32gui.GetAncestor(win32gui.WindowFromPoint(point), 2) == self.window
        win32api.SetCursorPos(point)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)

    def key(self, code):
        assert win32gui.GetForegroundWindow() == self.window
        win32api.keybd_event(code, 0, 0, 0)
        win32api.keybd_event(code, 0, win32con.KEYEVENTF_KEYUP, 0)

    def submit(self, text):
        from base64 import b64encode

        field = self.element("Ask NOVA", enabled=True, kind="Edit")
        foreground = win32gui.GetForegroundWindow() == self.window
        if foreground:
            self.click(field)
        self.query("set:" + b64encode(text.encode()).decode())
        submit = self.element("Submit", enabled=True, kind="Button")
        start = time.perf_counter()
        if foreground:
            self.key(win32con.VK_RETURN)
        else:
            self.click(submit)
        return start

    def close(self):
        self.worker.stdin.close()
        self.worker.wait(10)


def ready_after(host, pid):
    state = read("owned-status.json")
    if state.get("state") == "ready" and state["worker_pid"] != pid:
        if any(child.pid == state["worker_pid"] for child in host.children(recursive=True)):
            return state
    return None


def sockets(proof):
    worker = psutil.Process(proof["worker_pid"])
    return {entry.laddr.port for entry in worker.net_connections("tcp4")
            if entry.raddr and entry.raddr.port == proof["port"] and entry.status == "ESTABLISHED"}


def millis(start):
    return round((time.perf_counter() - start) * 1000, 2)


def run(output, trials):
    assert not any(process.info["name"] == EXE.name for process in psutil.process_iter(["name"]))
    env = dict(os.environ, GEMINI_API_KEY="synthetic-credential-canary", TAVILY_API_KEY="synthetic-credential-canary")
    host = start_release([str(EXE), "--synthetic-text"], cwd=ROOT, env=env)
    output.mkdir(parents=True, exist_ok=True)
    evidence = output / "windows-results.jsonl"

    def record(**row):
        line = json.dumps(row)
        print(line, flush=True)
        with evidence.open("a", encoding="utf-8") as file:
            file.write(line + "\n")

    def find():
        window = win32gui.FindWindow("Tauri Window", "NOVA")
        return window if window and win32process.GetWindowThreadProcessId(window)[1] == host.pid else None

    ui = None
    try:
        window = await_value(find, 20)
        foreground = win32gui.GetForegroundWindow() == window
        ui = Automation(window)
        proof = await_value(lambda: ready_after(host, 0), 100)
        ui.element("Local worker ready")
        record(release_sha256=hashlib.sha256(EXE.read_bytes()).hexdigest(), model_digest=proof["digest"],
               ollama_version=proof["version"], size_vram=proof["size_vram"], foreground=foreground)
        prompts = json.loads((ROOT / "desktop/protocol/synthetic-prompts.json").read_bytes())
        start = ui.submit(prompts[0])
        ui.element("Copy response", enabled=True, kind="Button")
        ui.element("Local worker ready")
        record(short_final_observed_ms=millis(start))
        start = ui.submit(prompts[2])
        ui.element("Streaming response")
        first = millis(start)
        ui.element("Copy response", enabled=True, kind="Button")
        record(early_stream_observed_ms=first, final_observed_ms=millis(start))
        resize(window, 960, 640)
        ui.click(ui.element("Expand response", kind="Button"))
        if win32gui.GetForegroundWindow() == window:
            record(**capture(window, output, "native-text-expanded"))
            ui.key(win32con.VK_TAB)
            ui.element("Response content", focused=True)
            ui.key(win32con.VK_END)
            time.sleep(.15)
            record(**capture(window, output, "native-text-scrolled"))
            assert (output / "native-text-expanded.png").read_bytes() != (output / "native-text-scrolled.png").read_bytes()
        else:
            progress = next(row for row in ui.query("scroll") if "after" in row)
            assert progress["after"] > progress["before"]
            record(response_scroll_percent=progress)

        ui.submit("synthetic-credential-canary")
        ui.element("Use one of the documented synthetic verification prompts.")
        ui.element("Copy response", enabled=True, kind="Button")
        record(rejected_input_preserved_response=True)

        for _ in range(trials):
            baseline = sockets(proof)
            ui.submit(prompts[1])
            ui.element("Streaming response")
            stop = ui.element("Stop", enabled=True, kind="Button")
            assert not ui.element("Submit", enabled=False, kind="Button")["enabled"]
            generation = sockets(proof) - baseline
            assert generation, "No active owned generation socket"
            terminated = []

            def observe_socket():
                await_value(lambda: not (sockets(proof) & generation), 5)
                terminated.append(time.perf_counter())

            observer = Thread(target=observe_socket, daemon=True)
            stop_at = time.perf_counter()
            observer.start()
            ui.click(stop)
            ui.element("Stop", enabled=False, kind="Button")
            feedback = millis(stop_at)
            ui.element("Turn cancelled")
            terminal = millis(stop_at)
            observer.join(6)
            assert terminated
            record(stop_feedback_observed_ms=feedback, socket_closed_observed_ms=round(1000*(terminated[0]-stop_at), 2),
                   terminal_observed_ms=terminal, duplicate_submit_disabled=True)

        ui.submit(prompts[3])
        ui.element("Deny", enabled=True, focused=True if foreground else None, kind="Button")
        ui.element("Confirm", enabled=False, kind="Button")
        if win32gui.GetForegroundWindow() == window:
            record(**capture(window, output, "native-text-review"))
        stop = ui.element("Stop", enabled=True, kind="Button")
        start = time.perf_counter()
        ui.click(stop)
        ui.element("Turn cancelled")
        record(approval_stop_terminal_observed_ms=millis(start), confirmation_disabled=True)
        ui.submit(prompts[3])
        deny = ui.element("Deny", enabled=True, focused=True if foreground else None, kind="Button")
        ui.click(deny)
        ui.element("Ask NOVA", enabled=True, kind="Edit")

        owned = set(host.children(recursive=True))
        ui.submit(prompts[1])
        ui.element("Streaming response")
        crashed = time.perf_counter()
        psutil.Process(proof["worker_pid"]).kill()
        replacement = await_value(lambda: ready_after(host, proof["worker_pid"]), 60)
        ui.element("Turn outcome unknown. Check any effects before retrying.")
        ui.element("Ask NOVA", enabled=True, kind="Edit")
        record(recovery_observed_ms=millis(crashed), session_replaced=True)
        ui.submit(prompts[4])
        ui.element("Copy response", enabled=True, kind="Button")
        owned.update(host.children(recursive=True))
        win32gui.PostMessage(window, win32con.WM_CLOSE, 0, 0)
        assert host.wait(15) == 0 and not psutil.wait_procs(owned, timeout=8)[1]
        ports = {proof["port"], replacement["port"]}
        assert not any(row.status == "LISTEN" and row.laddr.port in ports for row in psutil.net_connections("tcp4"))
        cleanup = read("owned-cleanup.json")
        assert cleanup == {"unloaded": True, "job_empty": True}, cleanup
        assert all(b"synthetic-credential-canary" not in path.read_bytes() for path in (ROOT / "desktop/.cache").iterdir()
                   if path.is_file())
        record(cleanup=cleanup, listeners_remaining=0, surviving_descendants=0)
    finally:
        if ui and host.poll() is None and win32gui.GetForegroundWindow() == window:
            capture(window, output, "native-text-last-frame")
        if ui:
            ui.close()
        if host.poll() is None:
            window = find()
            if window:
                win32gui.PostMessage(window, win32con.WM_CLOSE, 0, 0)
            try:
                host.wait(10)
            except psutil.TimeoutExpired:
                host.kill()
                host.wait(10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--trials", type=int, default=5)
    args = parser.parse_args()
    USER.SetProcessDpiAwarenessContext(ct.c_void_p(-4))
    run(args.output, args.trials)
