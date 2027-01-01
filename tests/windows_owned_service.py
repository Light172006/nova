"""Native Windows exercise. Requires prepared release, psutil and local models."""
import ctypes as c
import hashlib
import http.client
import json
import os
from pathlib import Path
import subprocess
import shutil
import socket
import sys
import tempfile
import time

import psutil
from windows_release import start_release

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


def check_browser_origins(proof):
    port = proof["port"]
    results = {}
    for origin in ["https://untrusted.invalid", "http://tauri.localhost", "null"]:
        for method in ["OPTIONS", "POST"]:
            owners = {row.pid for row in psutil.net_connections(kind="tcp4")
                      if row.status == "LISTEN" and row.laddr == ("127.0.0.1", port)}
            assert owners == {proof["server_pid"]}
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            try:
                headers = {"Origin": origin, "Content-Type": "application/json"}
                if method == "OPTIONS":
                    headers.update({"Access-Control-Request-Method": "POST",
                                    "Access-Control-Request-Headers": "content-type"})
                conn.request(method, "/api/show", '{"model":"gemma2:2b"}', headers)
                with conn.getresponse() as response:
                    results[f"{origin} {method}"] = response.status
                    assert response.status == 403, results
                    assert not response.headers.get("Access-Control-Allow-Origin")
            finally:
                conn.close()
    return results


def check_status_window(hwnd):
    script = f"""
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$w = [Windows.Automation.AutomationElement]::FromHandle([IntPtr]{hwnd.value})
for ($i = 0; $i -lt 20; $i++) {{
    $items = $w.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition)
    $names = @($items | ForEach-Object {{ $_.Current.Name }})
    if ($names -match 'CANARY_DO_NOT_LOG|Synthetic answer') {{ exit 2 }}
    if ($names -like '*Local worker ready*') {{ exit 0 }}
    Start-Sleep -Milliseconds 300
}}
exit 1
"""
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", script], check=True, timeout=15)


def run(mode):
    assert not any(p.info["name"] == EXE.name for p in psutil.process_iter(["name"]))
    # Clear only fixture diagnostics so an old result cannot satisfy this trial.
    for name in ("owned-status.json", "owned-cleanup.json", "owned-unload.json", "owned-pids.txt"):
        (CACHE / name).unlink(missing_ok=True)
    env = dict(os.environ)
    if mode == "missing":
        env["NOVA_MODEL_SOURCE"] = str(CACHE / "missing-test-source")
    baseline = gpu()
    args = [str(EXE)] + (["--owned-smoke"] if mode == "normal" else [])
    host = start_release(args, cwd=ROOT, env=env)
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
                marker = CACHE / "protocol-status"
                await_value(lambda: marker.exists() and marker.read_text() == "synthetic completed", 10)
                proof["browser_checks"] = check_browser_origins(proof)
                check_status_window(hwnd)
        loaded = gpu()
        if mode == "crash":
            host.kill()
        else:
            assert user.PostMessageW(hwnd, 16, 0, 0)
        exit_code = host.wait(timeout=15)
        assert (exit_code != 0) if mode == "crash" else (exit_code == 0)
        assert not psutil.wait_procs(children, timeout=15)[1]
        if mode == "normal":
            cleanup = read("owned-cleanup.json")
            assert cleanup == {"unloaded": True, "job_empty": True}, (cleanup, read("owned-unload.json"))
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


def concurrent_default_service(load_fixture=False):
    """Use an existing service, or start a test-owned service on the default port."""
    fixture = None

    def get(path, payload=None):
        conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=30 if payload else 1)
        try:
            if payload is None:
                conn.request("GET", "/api/" + path)
            else:
                conn.request("POST", "/api/" + path, json.dumps(payload),
                             {"Content-Type": "application/json"})
            with conn.getresponse() as response:
                if response.status != 200:
                    return None
                return json.load(response)
        except OSError:
            return None
        finally:
            conn.close()

    existing = get("version")
    if load_fixture and existing is not None:
        raise RuntimeError("Independently loaded fixture requires a free default port")
    if existing is None:
        if any(row.status == "LISTEN" and row.laddr.port == 11434 for row in psutil.net_connections()):
            raise RuntimeError("An unrelated listener occupies the default port")
        directory = tempfile.TemporaryDirectory(dir=CACHE, prefix="default-ollama-")
        store = Path(directory.name)
        if load_fixture:
            source = CACHE / "owned-models"
            relative = Path("manifests/registry.ollama.ai/library/all-minilm/latest")
            manifest = json.loads((source / relative).read_bytes())
            (store / relative).parent.mkdir(parents=True)
            (store / "blobs").mkdir()
            for item in [manifest["config"], *manifest["layers"]]:
                blob = Path("blobs") / item["digest"].replace(":", "-")
                shutil.copyfile(source / blob, store / blob)
            shutil.copyfile(source / relative, store / relative)
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("OLLAMA_")}
        env.update(OLLAMA_HOST="127.0.0.1:11434", OLLAMA_MODELS=str(store),
                   OLLAMA_NO_CLOUD="1", OLLAMA_NOPRUNE="1")
        fixture = psutil.Popen(["ollama.exe", "serve"], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        await_value(lambda: get("version"), 15)
        if load_fixture:
            assert next(row.pid for row in psutil.net_connections(kind="tcp4")
                        if row.status == "LISTEN" and row.laddr == ("127.0.0.1", 11434)) == fixture.pid
            assert get("embed", {"model": "all-minilm", "input": "independent fixture",
                                 "keep_alive": -1, "options": {"num_gpu": 0}})["embeddings"]
        before = get("ps")
        assert before is not None
        if load_fixture:
            assert len(before["models"]) == 1 and before["models"][0]["size_vram"] == 0
        result = run("normal")
        assert get("ps") == before
        if fixture:
            assert fixture.poll() is None
        return dict(result, concurrent_default=True, default_residents=len(before["models"]))
    finally:
        if fixture and fixture.poll() is None:
            descendants = fixture.children(recursive=True)
            fixture.terminate()
            fixture.wait(10)
            _, alive = psutil.wait_procs(descendants, timeout=5)
            for child in alive:
                child.kill()
            assert not psutil.wait_procs(alive, timeout=5)[1]
        if existing is None:
            directory.cleanup()


def lifecycle_fixture(mode, wait_for_focus=False):
    """Exercise the real host, job and worker with an isolated Ollama stub."""
    assert not any(p.info["name"] == EXE.name for p in psutil.process_iter(["name"]))
    user = c.WinDLL("user32")
    user.FindWindowW.restype = c.c_void_p
    with tempfile.TemporaryDirectory(dir=CACHE, prefix="owned-lifecycle-") as directory:
        root = Path(directory)
        cache = root / "desktop/.cache"
        cache.mkdir(parents=True)
        shutil.copytree(ROOT / "nova", root / "nova", ignore=shutil.ignore_patterns("__pycache__"))
        for package in ("protocol", "worker"):
            shutil.copytree(ROOT / "desktop" / package, root / "desktop" / package,
                            ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(ROOT / "tests/fixtures/owned_ollama_stub.py", root / "serve")
        # Instrument only the copied worker. No production environment switch
        # can relax authentication, suspend controls or authorize operations.
        auth = root / "desktop/worker/auth.py"
        inject = {
            "bad-mac": "proof = lambda *_: '0' * 64",
            "timeout": "authenticate = lambda *_: pause()",
            "bootstrap-kill": "authenticate = lambda *_: pause()",
            "bootstrap-close": "authenticate = lambda *_: pause()",
            "broken": "authenticate = lambda *_: os._exit(19)",
        }
        if mode in inject:
            with auth.open("a", encoding="utf8") as script:
                script.write("""
def pause():
    import time
    from pathlib import Path
    Path("handshake").touch()
    time.sleep(60)
""" + inject[mode] + "\n")
        if mode == "stall":
            with (root / "desktop/worker/runtime.py").open("a", encoding="utf8") as script:
                script.write("\nRuntime.control = lambda *_: __import__('time').sleep(60)\n")
        source = root / "source"
        manifest = source / "manifests/registry.ollama.ai/library/gemma2/2b"
        manifest.parent.mkdir(parents=True)
        data = b"disposable lifecycle model fixture"
        digest = hashlib.sha256(data).hexdigest()
        manifest.write_text(json.dumps({"config": {"digest": f"sha256:{digest}"}, "layers": []}))
        if mode == "retry":
            withheld = manifest.with_suffix(".withheld")
            manifest.rename(withheld)
        (source / "blobs").mkdir()
        (source / "blobs" / f"sha256-{digest}").write_bytes(data)
        env = dict(os.environ, NOVA_TEST_SCENARIO=mode, NOVA_TEST_SECRET="CANARY_DO_NOT_LOG", NOVA_MODEL_SOURCE=str(source),
                   NOVA_OLLAMA_EXE=sys._base_executable)
        children = set()

        def read_state(name):
            try:
                return json.loads((cache / name).read_bytes())
            except (FileNotFoundError, ValueError, PermissionError):
                return {}

        def observe(expected):
            children.update(host.children(recursive=True))
            status = read_state("owned-status.json")
            return status if status.get("state") == expected else None

        def port_offered():
            children.update(host.children(recursive=True))
            try:
                return int((root / "offered-port").read_text())
            except (FileNotFoundError, ValueError):
                return None

        def window():
            handle = c.c_void_p(user.FindWindowW("Tauri Window", "NOVA"))
            owner = c.c_uint32()
            user.GetWindowThreadProcessId(handle, c.byref(owner))
            return handle if owner.value == host.pid else None

        def listener_pids(port):
            return {row.pid for row in psutil.net_connections(kind="tcp4")
                    if row.status == "LISTEN" and row.laddr.port == port}

        def job_pids():
            try:
                return {int(pid) for pid in (cache / "owned-pids.txt").read_text().splitlines()}
            except (FileNotFoundError, ValueError, PermissionError):
                return set()

        with socket.socket() as trap, socket.socket() as collision:
            trap.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            trap.bind(("127.0.0.1", 11434))
            trap.listen()
            trap.setblocking(False)
            flag = {"protocol": "--owned-smoke", "retry": "--synthetic-text"}.get(mode)
            args = [str(EXE)] + ([flag] if flag else [])
            host = start_release(args, cwd=root, env=env)
            secondary = None
            try:
                hwnd = await_value(window, 15)
                if mode == "retry":
                    await_value(lambda: observe("failed"), 20)
                    withheld.rename(manifest)
                    script = f"""
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$window = [Windows.Automation.AutomationElement]::FromHandle([IntPtr]{hwnd.value})
$match = [Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::NameProperty,'Retry worker')
for ($i = 0; $i -lt 150; $i++) {{
    $button = $window.FindFirst('Descendants', $match)
    if ($button -and $button.Current.IsEnabled) {{
        $button.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
        exit 0
    }}
    Start-Sleep -Milliseconds 100
}}
exit 1
"""
                    subprocess.run(["powershell.exe", "-NoProfile", "-Command", script], check=True, timeout=25)
                port = await_value(port_offered, 20)
                if mode == "collision":
                    collision.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                    collision.bind(("127.0.0.1", port))
                    collision.listen()
                    collision.setblocking(False)
                if mode in {"bootstrap-kill", "bootstrap-close"}:
                    await_value(lambda: (root / "handshake").exists(), 10)
                    children.update(host.children(recursive=True))
                    assert listener_pids(port) and len(children) >= 2
                    if mode == "bootstrap-kill":
                        host.kill()
                        assert host.wait(10) != 0
                        assert not psutil.wait_procs(children, timeout=5)[1]
                        await_value(lambda: not listener_pids(port), 5)
                        return dict(scenario=mode, owned_survivors=0, listener=False)
                elif mode in {"startup", "warm", "bad-mac", "timeout", "broken", "stall"}:
                    await_value(lambda: observe("failed"), 30)
                else:
                    proof = await_value(lambda: observe("ready"), 30)
                    expected_state = "synthetic completed" if mode == "protocol" else "authenticated ready"
                    marker = cache / "protocol-status"
                    await_value(lambda: marker.exists() and marker.read_text() == expected_state, 10)
                    assert listener_pids(proof["port"]) == {proof["server_pid"]}
                    if mode == "collision":
                        assert proof["port"] != port and listener_pids(port) == {os.getpid()}
                    if mode == "protocol":
                        check_status_window(hwnd)
                    if mode == "worker":
                        target = next(p for p in children if p.pid == proof["worker_pid"])
                        target.kill()
                        def recovered():
                            state = observe("ready")
                            return state if state and state["worker_pid"] != proof["worker_pid"] else None
                        replacement = await_value(recovered, 30)
                        assert listener_pids(replacement["port"]) == {replacement["server_pid"]}
                    elif mode == "duplicate":
                        expected = {proof["worker_pid"], proof["server_pid"]}
                        await_value(lambda: expected <= job_pids(), 5)
                        original_pids = job_pids()
                        if wait_for_focus:
                            user.GetForegroundWindow.restype = c.c_void_p
                            await_value(lambda: user.GetForegroundWindow() == hwnd.value, 120)
                        secondary = start_release([str(EXE)], cwd=root, env=env)
                        while secondary.poll() is None:
                            assert not secondary.children(recursive=True)
                            if time.time() - secondary.create_time() > 10:
                                raise AssertionError("Duplicate did not exit")
                            time.sleep(.02)
                        assert secondary.wait(10) == 0
                        assert job_pids() == original_pids
                        assert read_state("owned-status.json") == proof
                        assert listener_pids(port) == {proof["server_pid"]}
                    elif mode == "session-end":
                        assert user.PostMessageW(hwnd, 0x16, 0, 0)
                        time.sleep(.5)
                        assert host.poll() is None and listener_pids(port) == {proof["server_pid"]}
                        assert user.PostMessageW(hwnd, 0x16, 1, 0)
                if mode != "session-end":
                    assert user.PostMessageW(hwnd, 0x10, 0, 0)
                assert host.wait(15) == 0
                assert not psutil.wait_procs(children, timeout=5)[1]
                expected = {os.getpid()} if mode == "collision" else set()
                await_value(lambda: listener_pids(port) == expected, 5)
                if mode == "collision":
                    await_value(lambda: not listener_pids(proof["port"]), 5)
                if mode == "worker":
                    await_value(lambda: not listener_pids(replacement["port"]), 5)
                cleanup = read_state("owned-cleanup.json")
                assert cleanup["job_empty"], cleanup
                for log in cache.iterdir():
                    if log.is_file():
                        assert b"CANARY_DO_NOT_LOG" not in log.read_bytes()
                if mode == "protocol":
                    assert cleanup["unloaded"]
                    assert (root / "requests").read_text().splitlines().count("/api/chat") == 1
                if mode in {"collision", "warm", "worker", "duplicate", "session-end", "retry"}:
                    assert cleanup["unloaded"], cleanup
                if mode in {"worker", "duplicate", "session-end"}:
                    assert (root / "requests").read_text().splitlines().count("/api/generate") == (4 if mode == "worker" else 2)
                for listener in (trap, collision) if mode == "collision" else (trap,):
                    try:
                        unexpected, _ = listener.accept()
                    except BlockingIOError:
                        continue
                    unexpected.close()
                    raise AssertionError("Unexpected connection to unrelated listener")
                return dict(scenario=mode, port=port, cleanup=cleanup,
                            owned_survivors=0, unrelated_connections=0)
            finally:
                for process in (secondary, host):
                    if process and process.poll() is None:
                        process.kill()
                        process.wait(10)


if __name__ == "__main__":
    scenarios = [arg for arg in sys.argv[1:] if arg != "--wait-for-focus"]
    for scenario in scenarios or ("normal", "early", "missing", "crash"):
        if scenario.startswith("fixture-"):
            result = lifecycle_fixture(scenario.removeprefix("fixture-"), "--wait-for-focus" in sys.argv)
        elif scenario in ("concurrent", "concurrent-loaded"):
            result = concurrent_default_service(load_fixture=scenario == "concurrent-loaded")
        else:
            result = run(scenario)
        print(json.dumps(result), flush=True)
