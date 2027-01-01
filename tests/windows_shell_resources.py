"""Windows release sampling. Run with 64-bit Python and psutil, outside builds."""
import ctypes as c
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time

import psutil
from windows_release import start_release

root = Path(__file__).resolve().parents[1]
exe = root / 'desktop/src-tauri/target/release/nova-desktop.exe'
out = root / 'evaluation/results' / time.strftime('shell-%Y%m%d-%H%M%S')
mib = 1024**2
clock = time.perf_counter
nv = c.WinDLL('nvml.dll')
pdh = c.WinDLL('pdh.dll')
gpu = c.c_void_p()
query = c.c_void_p()
counter = c.c_void_p()


def check(code):
    if code:
        raise RuntimeError(hex(code & 0xffffffff))


class Value(c.Structure):
    _fields_ = [('status', c.c_uint32), ('number', c.c_double)]


class Item(c.Structure):
    _fields_ = [('name', c.c_wchar_p), ('value', Value)]


def memory():
    device = (c.c_uint64 * 3)()
    check(nv.nvmlDeviceGetMemoryInfo(gpu, device))
    check(pdh.PdhCollectQueryData(query))
    size, count = c.c_uint32(), c.c_uint32()
    args = counter, 0x200, c.byref(size), c.byref(count)
    rc = pdh.PdhGetFormattedCounterArrayW(*args, None)
    usage = {}
    if rc & 0xffffffff == 0x800007d2:  # PDH_MORE_DATA
        buf = c.create_string_buffer(size.value)
        if pdh.PdhGetFormattedCounterArrayW(*args, buf) == 0:
            for item in (Item * count.value).from_buffer(buf):
                match = re.match(r'pid_(\d+)_', item.name)
                if match and item.value.status in (0, 1):
                    pid = int(match[1])
                    usage[pid] = usage.get(pid, 0) + item.value.number / mib
    return device[2] / mib, usage


def trial(number, stream):
    owned = set()
    process = None
    dwm = {p.pid for p in psutil.process_iter(['name']) if p.info['name'] == 'dwm.exe'}
    start = clock()
    launched = closed = None
    try:
        while True:
            tick = clock()
            if not process and tick - start >= 4:
                launched = clock()
                process = start_release([str(exe)], cwd=root)
                owned.add(process)
            if process and closed is None:
                if process.poll() is not None:
                    raise RuntimeError(f'Unexpected host exit {process.returncode}')
                owned.update(process.children(recursive=True))
                if tick - launched >= 22:
                    # Only close the verified host's NOVA window.
                    user = c.WinDLL('user32')
                    user.FindWindowW.restype = c.c_void_p
                    hwnd = c.c_void_p(user.FindWindowW('Tauri Window', 'NOVA'))
                    pid = c.c_uint32()
                    user.GetWindowThreadProcessId(hwnd, c.byref(pid))
                    if pid.value != process.pid or not user.PostMessageW(hwnd, 16, 0, 0):
                        raise RuntimeError('Cannot close test window')
                    closed = clock()
            entries = {}
            for p in owned:
                try:
                    if p.is_running():
                        with p.oneshot():
                            info = p.memory_info()
                            cpu = p.cpu_times()
                            entries[p.pid] = [p.name(), info.private / mib, info.rss / mib,
                                              cpu.user + cpu.system]
                except psutil.NoSuchProcess:
                    pass
            device, usage = memory()
            def total(ids):
                values = [usage[i] for i in ids if i in usage]
                return sum(values) if values else None
            elapsed = clock() - launched if launched else None
            row = dict(trial=number, t=clock()-start, launch_s=elapsed,
                       close_s=clock()-closed if closed else None, processes=entries,
                       device=device, dedicated=total(entries), dwm=total(dwm))
            stream.write(json.dumps(row)+'\n')
            if closed and clock()-closed > 15:
                if entries or process.poll() != 0:
                    raise RuntimeError('Incomplete cleanup or abnormal exit')
                return
            time.sleep(max(0, tick + .1 - clock()))
    finally:
        if process and process.poll() is None:
            process.terminate()
            process.wait(15)


if __name__ == '__main__':
    if any(p.info['name'] == exe.name for p in psutil.process_iter(['name'])):
        raise RuntimeError('Existing host')
    check(nv.nvmlInit_v2())
    check(nv.nvmlDeviceGetHandleByIndex_v2(0, c.byref(gpu)))
    check(pdh.PdhOpenQueryW(None, 0, c.byref(query)))
    check(pdh.PdhAddEnglishCounterW(query, r'\GPU Process Memory(*)\Dedicated Usage',
                                    0, c.byref(counter)))
    print(out, hashlib.sha256(exe.read_bytes()).hexdigest(), memory()[0], flush=True)
    out.mkdir(parents=True)
    with (out / 'samples.jsonl').open('x', buffering=1) as stream:
        for n in range(1, 4):
            trial(n, stream)
            print('Completed', n, flush=True)
