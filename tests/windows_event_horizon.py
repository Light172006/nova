"""Capture the packaged Event Horizon through Windows UI Automation.

Run against the window opened by setup.bat. Requires psutil, pywin32 and Pillow.
The tool uses clicks and keys on the verified NOVA window and restores its size.
"""

import argparse
import ctypes as ct
import json
from pathlib import Path
import subprocess
import time

from PIL import Image, ImageGrab
import psutil
import win32api
import win32con
import win32gui
import win32process
import win32ui


ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "desktop/src-tauri/target/release/nova-desktop.exe"
USER = ct.windll.user32


def find_window():
    for _ in range(100):
        window = win32gui.FindWindow("Tauri Window", "NOVA")
        if window:
            _, pid = win32process.GetWindowThreadProcessId(window)
            if Path(psutil.Process(pid).exe()) == EXE:
                return window
        time.sleep(.15)
    raise RuntimeError("The prepared NOVA window was not found")


def controls(window):
    script = f"""
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$window = [Windows.Automation.AutomationElement]::FromHandle([IntPtr]{window})
$items = $window.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition)
$rows = foreach ($item in $items) {{
    $info = $item.Current
    $bounds = $info.BoundingRectangle
    if (!$info.IsOffscreen -and $info.Name -and $bounds.Width -gt 0) {{
        [PSCustomObject]@{{ name = $info.Name; x = [int]($bounds.X + $bounds.Width / 2);
          y = [int]($bounds.Y + $bounds.Height / 2); enabled = $info.IsEnabled;
          type = $info.ControlType.ProgrammaticName; focused = $info.HasKeyboardFocus }}
    }}
}}
ConvertTo-Json -Compress -InputObject @($rows)
"""
    raw = subprocess.check_output(["powershell.exe", "-NoProfile", "-Command", script], timeout=15)
    return json.loads(raw)


def wait_named(window, name, timeout=15, types=()):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        found = next((item for item in controls(window) if item["name"].casefold() == name.casefold()
                      and (not types or item["type"] in types)), None)
        if found:
            return found
        time.sleep(.15)
    raise RuntimeError(f"Could not find accessible control {name!r}")


def wait_focus(window, name, control_type, timeout=5):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        focused = [item for item in controls(window) if item["focused"]]
        if any(item["name"] == name and item["type"] == control_type for item in focused):
            return
    raise AssertionError(f"Expected focus on {name!r} ({control_type}), observed {focused!r}")


def click(window, name):
    item = wait_named(window, name, types=("ControlType.Button", "ControlType.ComboBox", "ControlType.Edit"))
    assert item["enabled"], name
    assert win32gui.GetForegroundWindow() == window, "NOVA must be in the foreground"
    point = (item["x"], item["y"])
    assert win32gui.GetAncestor(win32gui.WindowFromPoint(point), 2) == window, name
    win32api.SetCursorPos(point)
    assert win32api.GetCursorPos() == point, f"Windows clipped the pointer target for {name!r}: {point}"
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
    time.sleep(.28)


def key(window, code):
    assert win32gui.GetForegroundWindow() == window, "NOVA must be in the foreground"
    win32api.keybd_event(code, 0, 0, 0)
    win32api.keybd_event(code, 0, win32con.KEYEVENTF_KEYUP, 0)
    time.sleep(.1)


def phase(window, index, expected):
    click(window, "Review phase")
    key(window, win32con.VK_HOME)
    for _ in range(index):
        key(window, win32con.VK_DOWN)
    key(window, win32con.VK_RETURN)
    wait_named(window, expected)


def resize(window, width, height):
    dpi = USER.GetDpiForWindow(window)
    width, height = round(width * dpi / 96), round(height * dpi / 96)
    left, top, right, bottom = win32gui.GetWindowRect(window)
    _, _, old_width, old_height = win32gui.GetClientRect(window)
    win32gui.SetWindowPos(window, 0, 0, 0, width + right - left - old_width,
                         height + bottom - top - old_height, win32con.SWP_NOZORDER)
    time.sleep(.4)


def capture(window, output, name):
    assert win32gui.GetForegroundWindow() == window, "NOVA must be in the foreground"
    left, top, right, bottom = win32gui.GetWindowRect(window)
    width, height = right - left, bottom - top
    hwnd_dc = win32gui.GetWindowDC(window)
    target = win32ui.CreateDCFromHandle(hwnd_dc)
    memory = target.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    bitmap.CreateCompatibleBitmap(target, width, height)
    memory.SelectObject(bitmap)
    try:
        ok = USER.PrintWindow(window, memory.GetSafeHdc(), 2)
        pixels = bitmap.GetBitmapBits(True)
        image = Image.frombuffer("RGB", (width, height), pixels, "raw", "BGRX", 0, 1)
        if not ok or len(image.getcolors(64) or []) in range(1, 12):
            # A composited webview can refuse PrintWindow. Capture the foreground window
            # within the screen bounds, without capturing other desktop content.
            screen_right = win32api.GetSystemMetrics(0)
            screen_bottom = win32api.GetSystemMetrics(1)
            image = ImageGrab.grab(bbox=(max(0, left), max(0, top), min(right, screen_right), min(bottom, screen_bottom)))
        image.save(output / (name + ".png"))
        client = win32gui.GetClientRect(window)
        dpi = USER.GetDpiForWindow(window)
        return {"capture": name, "client_pixels": [client[2], client[3]], "image": list(image.size),
                "logical_client": [round(client[2] * 96 / dpi), round(client[3] * 96 / dpi)], "dpi": dpi}
    finally:
        memory.DeleteDC()
        win32gui.DeleteObject(bitmap.GetHandle())
        target.DeleteDC()
        win32gui.ReleaseDC(window, hwnd_dc)


def verify_scale(window, output, scale):
    dpi = USER.GetDpiForWindow(window)
    assert round(dpi * 100 / 96) == scale, (dpi, scale)
    monitor = win32api.GetMonitorInfo(win32api.MonitorFromWindow(window))["Work"]
    if 640 * dpi / 96 + 52 < monitor[3] - monitor[1]:
        resize(window, 960, 640)
    else:
        win32gui.ShowWindow(window, win32con.SW_MAXIMIZE)
        time.sleep(.5)
    click(window, "Enter review mode")
    try:
        wait_named(window, "Exit review mode")
        print(json.dumps(capture(window, output, f"native-scale-{scale}-review")), flush=True)
        click(window, "Ask NOVA")
        wait_focus(window, "Ask NOVA", "ControlType.Edit")
        for drawer in ("Customization", "Mission Control"):
            click(window, drawer)
            wait_named(window, f"Close {drawer}")
            key(window, win32con.VK_ESCAPE)
            wait_focus(window, drawer, "ControlType.Button")
        phase(window, 4, "Playback preview")
        click(window, "Expand response")
        key(window, win32con.VK_TAB)
        wait_focus(window, "Response content", "ControlType.Group")
        before = capture(window, output, f"native-scale-{scale}-response-top")
        key(window, win32con.VK_END)
        time.sleep(.4)
        after = capture(window, output, f"native-scale-{scale}-response-end")
        assert (output / (before["capture"] + ".png")).read_bytes() != (output / (after["capture"] + ".png")).read_bytes()
        phase(window, 6, "Review the operation below")
        wait_focus(window, "Deny", "ControlType.Button")
        deny = wait_named(window, "Deny", types=("ControlType.Button",))
        assert deny["enabled"] and monitor[1] <= deny["y"] <= monitor[3]
        assert not wait_named(window, "Confirm move")["enabled"]
        print(json.dumps(capture(window, output, f"native-scale-{scale}")), flush=True)
        key(window, win32con.VK_RETURN)
        wait_named(window, "Fixture request denied")
        wait_focus(window, "Review phase", "ControlType.ComboBox")
    finally:
        click(window, "Exit review mode")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--check-scale", choices=(100, 125, 150, 175, 200), type=int)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    USER.SetProcessDpiAwarenessContext(ct.c_void_p(-4))
    window = find_window()
    original = win32gui.GetWindowPlacement(window)
    shots = []

    def save(name):
        evidence = capture(window, args.output, name)
        print(json.dumps(evidence), flush=True)
        shots.append(evidence)

    try:
        wait_named(window, "Event Horizon")
        wait_named(window, "Local worker ready", timeout=90)
        if args.check_scale:
            verify_scale(window, args.output, args.check_scale)
            return
        resize(window, 1440, 900)
        save("native-default")
        click(window, "Enter review mode")
        save("native-review-idle")
        click(window, "Focus mode")
        save("native-focus")
        click(window, "Focus mode")
        resize(window, 960, 640)
        save("native-narrow")
        click(window, "Customization")
        save("native-customization")
        key(window, win32con.VK_ESCAPE)
        assert any(item["name"] == "Customization" and item["focused"] for item in controls(window)), "Drawer did not restore focus"
        phase(window, 4, "Playback preview")
        click(window, "Expand response")
        save("native-expanded")
        phase(window, 6, "Review the operation below")
        assert not wait_named(window, "Confirm move")["enabled"]
        deny = wait_named(window, "Deny", types=("ControlType.Button",))
        assert deny["enabled"] and deny["focused"], "Deny must receive focus when review opens"
        save("native-awaiting-confirmation")
        phase(window, 7, "Sample worker unavailable")
        save("native-error")
        click(window, "Exit review mode")
    finally:
        win32gui.SetWindowPlacement(window, original)
        if shots:
            (args.output / "native-captures.json").write_text(json.dumps(shots, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
