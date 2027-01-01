"""NOVA D2. Run with py -3.12 tests/windows_offline.py [--wait | --rehearse].

Requires psutil. --wait arms for up to 15 minutes. Disconnect manually.
Results go under evaluation/results. No adapter or firewall settings are changed.
"""
import argparse
import base64
import ctypes as c
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import socket
import shutil
import subprocess as sp
import threading
import time

import psutil

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / 'desktop/src-tauri/target/release/nova-desktop.exe'
OUTPUT = ROOT / 'evaluation/results' / time.strftime('offline-%Y%m%d-%H%M%S')
USER = c.WinDLL('user32')
USER.FindWindowW.restype = USER.GetForegroundWindow.restype = c.c_void_p
PROBES = ('1.1.1.1', '8.8.8.8', '2606:4700:4700::1111')
CLOCK = time.monotonic


def require(ok, what):
    if not ok:
        raise RuntimeError(what)


def log(**row):
    with (OUTPUT / 'events.jsonl').open('a', encoding='utf8') as stream:
        stream.write(json.dumps(dict(at=time.time(), **row)) + '\n')


def powershell(script):
    return sp.check_output(['powershell.exe', '-NoProfile', '-NonInteractive',
                            '-Command', "$ErrorActionPreference='Stop'\n" + script],
                           text=True, timeout=20, creationflags=sp.CREATE_NO_WINDOW).strip()


def physical_names():
    names = powershell('Get-NetAdapter -Physical | ForEach-Object { $_.Name }').splitlines()
    require(names and set(names) <= set(psutil.net_if_stats()), 'Cannot identify physical links')
    return names


def links_up(names):
    stats = psutil.net_if_stats()
    return sum(1 for name in names if name in stats and stats[name].isup)


def snapshot():
    # Virtual adapters may retain routes while the actual uplink is down.
    data = powershell("""
$up = @(Get-NetAdapter -Physical | Where-Object Status -eq Up)
$routes = @(Get-NetRoute | Where-Object { $_.DestinationPrefix -in @('0.0.0.0/0','::/0') })
Write-Output $up.Count
Write-Output $routes.Count
""")
    physical, routes = map(int, data.splitlines())
    log(physical_up=physical, default_routes=routes)
    require(physical == 0, 'Physical uplink online')


def probe():
    reachable = []
    for address in PROBES:
        try:
            with socket.create_connection((address, 443), timeout=.45):
                reachable.append(address)
        except OSError:
            pass
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        with socket.create_connection(listener.getsockname(), timeout=1):
            pass
    log(reachable=reachable, loopback=True)
    return reachable


def check_content(handle):
    result = powershell(f"""
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$w = [Windows.Automation.AutomationElement]::FromHandle([IntPtr]{handle})
$items = $w.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition)
$names = @($items | Where-Object {{ !$_.Current.IsOffscreen -and $_.Current.BoundingRectangle.Width -gt 0 }} | ForEach-Object {{ $_.Current.Name }})
[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -Compress -InputObject $names)))
""")
    names = json.loads(base64.b64decode(result))
    visible_text = ' '.join(' '.join(names).split())
    return ('event horizon' in {name.casefold() for name in names}
            and 'Latest response' in names
            and 'Local worker ready' in visible_text
            and 'Chat controls unavailable' in visible_text
            and 'Synthetic data' not in names), names


def await_content(handle):
    deadline = CLOCK() + 45
    while True:
        ready, names = check_content(handle)
        if ready:
            log(visible_horizon_response_runtime_status=True)
            return
        require(CLOCK() < deadline, f'Expected visible UI Automation text missing. Observed {names!r}')
        time.sleep(.2)


def owner_pid():
    return int(powershell(r"""
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$record = [IO.MemoryMappedFiles.MemoryMappedFile]::OpenExisting("Local\NOVA.Desktop.Owner.$sid", 'Read')
try {
    $view = $record.CreateViewAccessor(0, 4, 'Read')
    try { $view.ReadInt32(0) } finally { $view.Dispose() }
} finally { $record.Dispose() }
"""))


def launch():
    env = dict(os.environ)
    ollama = env.get('NOVA_OLLAMA_EXE') or shutil.which('ollama.exe')
    require(ollama, 'Ollama is required for the cached worker readiness check')
    env['NOVA_OLLAMA_EXE'] = str(Path(ollama).resolve())
    env['PATH'] = os.path.expandvars(r'%SystemRoot%\System32;%SystemRoot%\System32\WindowsPowerShell\v1.0')
    return psutil.Popen(['cmd.exe', '/d', '/c', 'call', str(ROOT / 'setup.bat')],
                        cwd=ROOT.parent, env=env, creationflags=sp.CREATE_NO_WINDOW)


def window(pid):
    h = USER.FindWindowW('Tauri Window', 'NOVA')
    owner = c.c_uint32()
    USER.GetWindowThreadProcessId(c.c_void_p(h), c.byref(owner))
    return h if h and owner.value == pid else None


def trial(index, offline):
    require(not any(p.name() == EXE.name for p in psutil.process_iter()), 'Existing NOVA')
    cache = ROOT / 'desktop/.cache'
    tracked, names, errors = set(), {}, []
    stop = threading.Event()
    first = launch()
    tracked.add(first)

    def monitor():
        try:
            while not stop.is_set():
                for p in tracked.copy():
                    try:
                        if not p.is_running():
                            continue
                        names[p.pid] = p.name()
                        tracked.update(p.children(recursive=True))
                        if offline and p.name() in (EXE.name, 'msedgewebview2.exe'):
                            for conn in p.net_connections('inet'):
                                if conn.raddr and not ipaddress.ip_address(conn.raddr.ip).is_loopback:
                                    require(conn.status != 'ESTABLISHED', 'External connection')
                    except psutil.NoSuchProcess:
                        pass
                stop.wait(.05)
        except Exception as exc:
            errors.append(str(exc))

    watcher = threading.Thread(target=monitor, daemon=True)
    watcher.start()
    primary = handle = held = None
    kernel = c.WinDLL('kernel32')
    kernel.OpenProcess.restype = c.c_void_p
    exit_code = c.c_uint32(259)
    try:
        require(first.wait(15) == 0, 'Cached launcher failed')
        for _ in range(100):
            for p in psutil.process_iter(['name']):
                if p.info['name'] == EXE.name and Path(p.exe()) == EXE:
                    primary = p
                    tracked.add(p)
                    handle = window(p.pid)
            if handle:
                break
            time.sleep(.1)
        require(handle, 'No NOVA window')
        held = c.c_void_p(kernel.OpenProcess(0x101000, 0, primary.pid))
        require(held, 'Cannot hold process for exit check')
        require(owner_pid() == primary.pid, 'Window PID differs from the protected owner record')
        await_content(handle)
        status = json.loads((cache / 'owned-status.json').read_text())
        require(status['state'] == 'ready', 'Owned service is not ready')
        owned = {int(pid) for pid in (cache / 'owned-pids.txt').read_text().splitlines()}
        require({status['worker_pid'], status['server_pid']} <= owned, 'Owned worker or server missing from job')
        tracked.update(psutil.Process(pid) for pid in owned)
        ollama_before = {p.pid for p in psutil.process_iter(['name']) if p.info['name'] == 'ollama.exe'}
        require(status['server_pid'] in ollama_before, 'Owned Ollama process missing')
        h = c.c_void_p(handle)
        USER.ShowWindow(h, 6)
        deadline = CLOCK() + 3
        while not USER.IsIconic(h) and CLOCK() < deadline:
            time.sleep(.05)
        require(USER.IsIconic(h), 'Minimize failed')
        second = launch()
        tracked.add(second)
        require(second.wait(15) == 0, 'Second launcher failed')
        for _ in range(100):
            hosts = [p.pid for p in psutil.process_iter(['name']) if p.info['name'] == EXE.name]
            if hosts == [primary.pid] and not USER.IsIconic(h) and USER.GetForegroundWindow() == handle:
                break
            time.sleep(.1)
        else:
            raise RuntimeError('Duplicate did not restore and focus the original')
        require(owner_pid() == primary.pid, 'Duplicate changed the protected owner')
        require(json.loads((cache / 'owned-status.json').read_text()) == status, 'Duplicate changed the service')
        require({p.pid for p in psutil.process_iter(['name']) if p.info['name'] == 'ollama.exe'} == ollama_before,
                'Duplicate changed the Ollama process set')
        log(trial=index, primary=primary.pid, hwnd=handle, worker=status['worker_pid'],
            server=status['server_pid'], port=status['port'], duplicate_restored=True)
        await_content(handle)
        require(not USER.IsHungAppWindow(h), 'Window unresponsive')
    finally:
        if primary and primary.is_running() and window(primary.pid) == handle and handle:
            USER.PostMessageW(c.c_void_p(handle), 16, 0, 0)
        stop.set()
        watcher.join()
        deadline = CLOCK() + 15
        if held:
            try:
                if kernel.WaitForSingleObject(held, 15000) == 0:
                    require(kernel.GetExitCodeProcess(held, c.byref(exit_code)), 'Exit check failed')
            finally:
                kernel.CloseHandle(held)
        _, alive = psutil.wait_procs(tracked, timeout=max(0, deadline - CLOCK()))
        log(host_exit=exit_code.value)
        log(trial=index, sampled=names, survivors=[p.pid for p in alive], errors=errors)
    require(not errors and not alive, 'Incomplete process coverage or cleanup')
    require(exit_code.value == 0, 'Abnormal host exit')
    require('msedgewebview2.exe' in names.values(), 'Missing browser observations')
    require(not any(n.lower().startswith(('node', 'vite', 'npm', 'cargo'))
                    for n in names.values()), 'Unexpected build tool')
    cleanup = json.loads((cache / 'owned-cleanup.json').read_text())
    require(cleanup == {'unloaded': True, 'job_empty': True}, f'Owned service cleanup failed: {cleanup}')
    require(not any(row.status == psutil.CONN_LISTEN and row.laddr.port == status['port']
                    for row in psutil.net_connections('tcp4')), 'Owned listener survived shutdown')
    log(**cleanup, listener=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--notify', action='store_true')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--wait', action='store_true')
    mode.add_argument('--rehearse', action='store_true')
    args = parser.parse_args()
    OUTPUT.mkdir(parents=True)
    print(OUTPUT, flush=True)
    log(rehearsal=args.rehearse, sha256=hashlib.sha256(EXE.read_bytes()).hexdigest())
    adapters = physical_names()
    if args.wait:
        deadline = CLOCK() + 900
        log(armed=True, online_baseline=probe())
        while links_up(adapters) or probe():
            require(CLOCK() < deadline, 'Timed out waiting for disconnect')
            time.sleep(.25)
    if args.rehearse:
        log(online_physical=links_up(adapters), online_baseline=probe())
        trial(0, False)
        return 'REHEARSAL ONLY'
    end = threading.Event()
    failures = []

    def guard():
        try:
            while not end.is_set():
                require(not links_up(adapters) and not probe(), 'Physical link or external TCP available')
                end.wait(.3)
        except Exception as exc:
            failures.append(str(exc))

    for i in (1, 2):
        snapshot()
        require(not links_up(adapters) and not probe(), 'Disconnect all external links first')
        log(trial=i, pre_external_unreachable=True)
        end.clear()
        thread = threading.Thread(target=guard, daemon=True)
        thread.start()
        try:
            trial(i, True)
        finally:
            end.set()
            thread.join()
        snapshot()
        require(not failures and not links_up(adapters) and not probe(), 'Connectivity or probe failure')
        log(trial=i, post_external_unreachable=True)
    return 'PASS'


if __name__ == '__main__':
    import sys

    def notify(text):
        if '--notify' in sys.argv:
            USER.MessageBoxW(None, text, 'NOVA offline test', 0x40000)

    try:
        status = main()
    except Exception as exc:
        if OUTPUT.is_dir():
            log(result='INCOMPLETE', reason=str(exc))
        notify('Test stopped. Please reconnect now. Results were saved locally.')
        raise
    log(result=status)
    print(status, flush=True)
    notify('Test finished. Please reconnect now. Result: ' + status)
