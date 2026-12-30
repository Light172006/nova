"""Native Windows exercise. Requires prepared release, psutil and local models."""
import ctypes as c
import http.client
import json
import os
from pathlib import Path
import subprocess
import time

import psutil

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "desktop/.cache"
EXE = ROOT / "desktop/src-tauri/target/release/nova-desktop.exe"


def read(name):
    try:
        return json.loads((CACHE / name).read_bytes())
    except (FileNotFoundError, ValueError):
        return {}


def await_value(action, seconds=120):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        value = action()
        if value:
            return value
        time.sleep(.1)
    raise AssertionError("Timed out waiting for expected state")


def gpu():
    return int(subprocess.check_output(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
        text=True, timeout=5).splitlines()[0])


def run(mode):
    assert not any(p.info["name"] == EXE.name for p in psutil.process_iter(["name"]))
    # Clear only fixture diagnostics so an old result cannot satisfy this trial.
    for name in ("owned-status.json", "owned-cleanup.json", "owned-pids.txt"):
        (CACHE / name).unlink(missing_ok=True)
    env = dict(os.environ)
    if mode == "missing":
        env["NOVA_MODEL_SOURCE"] = str(CACHE / "missing-test-source")
    baseline = gpu()
    args = [str(EXE)] + (["--owned-smoke"] if mode == "normal" else [])
    host = psutil.Popen(args, cwd=ROOT, env=env)
    children = set()
    user = c.WinDLL("user32")
    user.FindWindowW.restype = c.c_void_p

    def window():
        hwnd = c.c_void_p(user.FindWindowW("Tauri Window", "NOVA"))
        owner = c.c_uint32()
        user.GetWindowThreadProcessId(hwnd, c.byref(owner))
        return hwnd if owner.value == host.pid else None

    def state():
        children.update(host.children(recursive=True))
        status = read("owned-status.json")
        return status if status.get("state") in ("ready", "failed") else None

    try:
        hwnd = await_value(window, 15)
        if mode == "early":
            state()
            proof = read("owned-status.json")
            assert proof.get("state") != "ready", proof
        else:
            proof = await_value(state)
            assert proof["state"] == ("failed" if mode == "missing" else "ready"), proof
        if mode in ("normal", "crash"):
            listed = {int(line) for line in (CACHE / "owned-pids.txt").read_text().splitlines()}
            owned = [p for p in children if p.is_running() and p.name() in ("ollama.exe", "python.exe")]
            assert len(owned) >= 3 and {p.pid for p in owned} <= listed
            if mode == "normal":
                assert proof["chat"] and proof["embedding_dimensions"] > 0
        loaded = gpu()
        if mode == "crash":
            host.kill()
        else:
            assert user.PostMessageW(hwnd, 16, 0, 0)
        exit_code = host.wait(timeout=15)
        assert (exit_code != 0) if mode == "crash" else (exit_code == 0)
        assert not psutil.wait_procs(children, timeout=15)[1]
        if mode == "normal":
            assert read("owned-cleanup.json") == {"unloaded": True, "job_empty": True}
        recovery = []
        for _ in range(6):
            recovery.append(gpu())
            time.sleep(1)
        return dict(mode=mode, proof=proof, baseline=baseline, loaded=loaded,
                    recovery=recovery, surviving_descendants=[], cleanup=read("owned-cleanup.json"))
    finally:
        if host.poll() is None:
            host.kill()
            host.wait(10)


def concurrent_default_service():
    """Use an existing service, or start an empty test-owned service on the default port."""
    fixture = None

    def get(path):
        conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=1)
        try:
            conn.request("GET", "/api/" + path)
            with conn.getresponse() as response:
                if response.status != 200:
                    return None
                return json.load(response)
        except OSError:
            return None
        finally:
            conn.close()

    if get("version") is None:
        if any(row.status == "LISTEN" and row.laddr.port == 11434 for row in psutil.net_connections()):
            raise RuntimeError("An unrelated listener occupies the default port")
        store = CACHE / "concurrent-empty-fixture"
        store.mkdir(exist_ok=True)
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("OLLAMA_")}
        env.update(OLLAMA_HOST="127.0.0.1:11434", OLLAMA_MODELS=str(store),
                   OLLAMA_NO_CLOUD="1", OLLAMA_NOPRUNE="1")
        fixture = psutil.Popen(["ollama.exe", "serve"], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        await_value(lambda: get("version"), 15)
        before = get("ps")
        assert before is not None
        result = run("normal")
        assert get("ps") == before
        if fixture:
            assert fixture.poll() is None
        return dict(result, concurrent_default=True, default_residents=len(before["models"]))
    finally:
        if fixture and fixture.poll() is None:
            fixture.terminate()
            fixture.wait(10)


if __name__ == "__main__":
    import sys
    for scenario in sys.argv[1:] or ("normal", "early", "missing", "crash"):
        result = concurrent_default_service() if scenario == "concurrent" else run(scenario)
        print(json.dumps(result), flush=True)
