use crate::bridge::{Bridge, Link};
use std::{
    collections::BTreeMap,
    ffi::{c_void, OsStr, OsString},
    fs,
    fs::File,
    io, mem,
    net::{Ipv4Addr, TcpListener},
    os::windows::ffi::OsStrExt,
    os::windows::io::{AsRawHandle, FromRawHandle},
    path::{Path, PathBuf},
    ptr,
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, Mutex,
    },
    thread::{self, JoinHandle},
    time::{Duration, Instant},
};
use windows_sys::Win32::{
    Foundation::{
        CloseHandle, ERROR_INSUFFICIENT_BUFFER, HANDLE, HWND, LPARAM, LRESULT, WAIT_OBJECT_0,
        WAIT_TIMEOUT, WPARAM,
    },
    NetworkManagement::IpHelper::{
        GetExtendedTcpTable, MIB_TCPROW_OWNER_PID, TCP_TABLE_OWNER_PID_LISTENER,
    },
    System::{JobObjects::*, Pipes::CreatePipe, Threading::*},
    UI::{
        Shell::{DefSubclassProc, RemoveWindowSubclass, SetWindowSubclass},
        WindowsAndMessaging::{PostMessageW, WM_CLOSE, WM_ENDSESSION, WM_NCDESTROY},
    },
};

#[derive(Clone, Default)]
pub struct Lifecycle(Arc<Mutex<Option<Service>>>);

impl Lifecycle {
    pub fn start(&self, root: PathBuf, smoke: bool, bridge: Bridge) {
        *self.0.lock().unwrap_or_else(|error| error.into_inner()) =
            Some(Service::start(root, smoke, bridge));
    }

    pub fn stop(&self) {
        let service = self
            .0
            .lock()
            .unwrap_or_else(|error| error.into_inner())
            .take();
        drop(service);
    }

    pub fn attach(&self, window: HWND) -> io::Result<()> {
        // Called on the window's thread. The subclass owns this reference
        // until WM_NCDESTROY, or until registration fails.
        let data = Box::into_raw(Box::new(self.clone()));
        unsafe {
            if SetWindowSubclass(window, Some(session_window), 1, data as usize) == 0 {
                drop(Box::from_raw(data));
                return Err(io::Error::other("Cannot register session shutdown handler"));
            }
        }
        Ok(())
    }
}

unsafe extern "system" fn session_window(
    window: HWND,
    message: u32,
    wparam: WPARAM,
    lparam: LPARAM,
    id: usize,
    data: usize,
) -> LRESULT {
    if message == WM_ENDSESSION && wparam != 0 {
        (&*(data as *const Lifecycle)).stop();
        PostMessageW(window, WM_CLOSE, 0, 0);
    } else if message == WM_NCDESTROY {
        RemoveWindowSubclass(window, Some(session_window), id);
        drop(Box::from_raw(data as *mut Lifecycle));
    }
    DefSubclassProc(window, message, wparam, lparam)
}

struct Handle(HANDLE);
// These kernel handles are owned and only closed by Drop.
unsafe impl Send for Handle {}

impl Drop for Handle {
    fn drop(&mut self) {
        unsafe {
            CloseHandle(self.0);
        }
    }
}

fn check(result: i32) -> io::Result<()> {
    if result == 0 {
        Err(io::Error::last_os_error())
    } else {
        Ok(())
    }
}

fn foreign_listener(port: u16, server: u32) -> io::Result<bool> {
    const AF_INET: u32 = 2;
    let mut bytes = 0;
    let mut storage: Vec<u32> = Vec::new();
    for _ in 0..4 {
        let buffer = if storage.is_empty() {
            ptr::null_mut()
        } else {
            storage.as_mut_ptr().cast()
        };
        let result = unsafe {
            GetExtendedTcpTable(
                buffer,
                &mut bytes,
                0,
                AF_INET,
                TCP_TABLE_OWNER_PID_LISTENER,
                0,
            )
        };
        if result == ERROR_INSUFFICIENT_BUFFER {
            storage.resize((bytes as usize).div_ceil(4), 0);
            continue;
        }
        if result != 0 {
            return Err(io::Error::from_raw_os_error(result as i32));
        }
        let count = storage.first().copied().unwrap_or(0) as usize;
        if storage.is_empty()
            || count > (storage.len() - 1) * 4 / mem::size_of::<MIB_TCPROW_OWNER_PID>()
        {
            return Err(io::Error::other("Invalid TCP listener table"));
        }
        let rows = unsafe {
            std::slice::from_raw_parts(
                storage.as_ptr().add(1).cast::<MIB_TCPROW_OWNER_PID>(),
                count,
            )
        };
        return Ok(rows.iter().any(|row| {
            u16::from_be(row.dwLocalPort as u16) == port
                && matches!(row.dwLocalAddr, 0 | 0x0100007f)
                && row.dwOwningPid != server
        }));
    }
    Err(io::Error::other("TCP listener table changed repeatedly"))
}

fn wide(s: &OsStr) -> Vec<u16> {
    s.encode_wide().chain(Some(0)).collect()
}

fn quoted(s: &OsStr) -> Vec<u16> {
    // MSVC/CommandLineToArgvW quoting, including trailing backslashes.
    let mut out = vec![34];
    let mut slashes = 0;
    for ch in s.encode_wide() {
        if ch == 92 {
            slashes += 1;
            continue;
        }
        out.extend(std::iter::repeat_n(
            92,
            if ch == 34 { 2 * slashes + 1 } else { slashes },
        ));
        slashes = 0;
        out.push(ch);
    }
    out.extend(std::iter::repeat_n(92, 2 * slashes));
    out.push(34);
    out
}

struct Job(Handle);
impl Job {
    fn new() -> io::Result<Self> {
        unsafe {
            let h = CreateJobObjectW(ptr::null(), ptr::null());
            if h.is_null() {
                return Err(io::Error::last_os_error());
            }
            let job = Job(Handle(h));
            let mut limits: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = mem::zeroed();
            limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            check(SetInformationJobObject(
                h,
                JobObjectExtendedLimitInformation,
                (&limits as *const JOBOBJECT_EXTENDED_LIMIT_INFORMATION).cast(),
                mem::size_of_val(&limits) as u32,
            ))?;
            Ok(job)
        }
    }

    fn spawn(
        &self,
        exe: &Path,
        root: &Path,
        args: &[&OsStr],
        overrides: &[(&str, &OsStr)],
        handles: &[HANDLE],
    ) -> io::Result<Child> {
        let mut command = quoted(exe.as_os_str());
        for arg in args {
            command.push(32);
            command.extend(quoted(arg));
        }
        command.push(0);
        let mut environment = BTreeMap::new();
        for (key, value) in std::env::vars_os() {
            let name = key.to_string_lossy().to_uppercase();
            if !name.starts_with("OLLAMA_")
                && !name.starts_with("PYTHON")
                && !name.ends_with("API_KEY")
            {
                environment.insert(name, value);
            }
        }
        for (key, value) in overrides {
            environment.insert((*key).into(), OsString::from(value));
        }
        let environment: Vec<u16> = environment
            .into_iter()
            .flat_map(|(key, value)| {
                key.encode_utf16()
                    .chain(Some(61))
                    .chain(value.encode_wide())
                    .chain(Some(0))
                    .collect::<Vec<_>>()
            })
            .chain(Some(0))
            .collect();
        unsafe {
            // Assign at process creation. This also closes the orphan window if
            // the host is forcibly terminated before it can resume the child.
            let mut size = 0;
            let count = if handles.is_empty() { 1 } else { 2 };
            InitializeProcThreadAttributeList(ptr::null_mut(), count, 0, &mut size);
            let mut storage = vec![0usize; size.div_ceil(mem::size_of::<usize>())];
            let list = storage.as_mut_ptr().cast();
            check(InitializeProcThreadAttributeList(list, count, 0, &mut size))?;
            struct Attributes(LPPROC_THREAD_ATTRIBUTE_LIST);
            impl Drop for Attributes {
                fn drop(&mut self) {
                    unsafe {
                        DeleteProcThreadAttributeList(self.0);
                    }
                }
            }
            let _attributes = Attributes(list);
            let mut job = self.0 .0;
            check(UpdateProcThreadAttribute(
                list,
                0,
                PROC_THREAD_ATTRIBUTE_JOB_LIST as usize,
                (&mut job as *mut HANDLE).cast(),
                mem::size_of::<HANDLE>(),
                ptr::null_mut(),
                ptr::null_mut(),
            ))?;
            if !handles.is_empty() {
                check(UpdateProcThreadAttribute(
                    list,
                    0,
                    PROC_THREAD_ATTRIBUTE_HANDLE_LIST as usize,
                    handles.as_ptr().cast(),
                    mem::size_of_val(handles),
                    ptr::null_mut(),
                    ptr::null_mut(),
                ))?;
            }
            let mut startup: STARTUPINFOEXW = mem::zeroed();
            startup.StartupInfo.cb = mem::size_of::<STARTUPINFOEXW>() as u32;
            startup.lpAttributeList = list;
            let mut process: PROCESS_INFORMATION = mem::zeroed();
            let security =
                crate::instance_windows::ProcessSecurity::current().map_err(io::Error::other)?;
            let attrs = security.attributes();
            check(CreateProcessW(
                wide(exe.as_os_str()).as_ptr(),
                command.as_mut_ptr(),
                &attrs,
                &attrs,
                i32::from(!handles.is_empty()),
                CREATE_SUSPENDED
                    | CREATE_NO_WINDOW
                    | EXTENDED_STARTUPINFO_PRESENT
                    | CREATE_UNICODE_ENVIRONMENT,
                environment.as_ptr().cast::<c_void>(),
                wide(root.as_os_str()).as_ptr(),
                &startup.StartupInfo,
                &mut process,
            ))?;
            let thread = Handle(process.hThread);
            let child = Child {
                handle: Handle(process.hProcess),
                pid: process.dwProcessId,
            };
            let mut assigned = 0;
            if security.verify(child.handle.0).is_err()
                || security.verify(thread.0).is_err()
                || IsProcessInJob(child.handle.0, job, &mut assigned) == 0
                || assigned == 0
                || ResumeThread(thread.0) != 1
            {
                TerminateProcess(child.handle.0, 1);
                return Err(io::Error::other("Cannot verify or resume owned child"));
            }
            Ok(child)
        }
    }

    fn pids(&self) -> io::Result<Vec<usize>> {
        // The job is deliberately small. Fail if the list outgrows this buffer.
        let mut data = [0usize; 130];
        unsafe {
            check(QueryInformationJobObject(
                self.0 .0,
                JobObjectBasicProcessIdList,
                data.as_mut_ptr().cast(),
                mem::size_of_val(&data) as u32,
                ptr::null_mut(),
            ))?;
            let count = *data.as_ptr().cast::<u32>().add(1) as usize;
            Ok(data[8 / mem::size_of::<usize>()..][..count].to_vec())
        }
    }

    fn terminate(&self) {
        unsafe {
            TerminateJobObject(self.0 .0, 1);
        }
        let deadline = Instant::now() + Duration::from_secs(2);
        while Instant::now() < deadline && self.pids().is_ok_and(|ids| !ids.is_empty()) {
            thread::sleep(Duration::from_millis(25));
        }
    }
}

struct Child {
    handle: Handle,
    pid: u32,
}
impl Child {
    fn running(&self) -> bool {
        unsafe { WaitForSingleObject(self.handle.0, 0) == WAIT_TIMEOUT }
    }
    fn success(&self) -> bool {
        let mut code = 1;
        unsafe {
            WaitForSingleObject(self.handle.0, 0) == WAIT_OBJECT_0
                && GetExitCodeProcess(self.handle.0, &mut code) != 0
                && code == 0
        }
    }

    fn stop(&self) {
        if self.running() {
            unsafe {
                TerminateProcess(self.handle.0, 1);
                WaitForSingleObject(self.handle.0, 500);
            }
        }
    }
}

pub struct Service {
    closing: Arc<AtomicBool>,
    thread: Option<JoinHandle<()>>,
}

impl Service {
    pub fn start(root: PathBuf, smoke: bool, bridge: Bridge) -> Self {
        let closing = Arc::new(AtomicBool::new(false));
        let signal = closing.clone();
        let thread = thread::spawn(move || {
            while let Err(error) = supervise(&root, &signal, smoke, &bridge) {
                bridge.fault();
                if signal.load(Ordering::Acquire) {
                    break;
                }
                eprintln!("NOVA owned service: {error}");
                let _ = fs::write(
                    root.join("desktop/.cache/owned-status.json"),
                    r#"{"state":"failed"}"#,
                );
                if !bridge.synthetic() {
                    break;
                }
                bridge.offer_restart();
                while !bridge.take_restart() {
                    if signal.load(Ordering::Acquire) {
                        return;
                    }
                    thread::sleep(Duration::from_millis(50));
                }
            }
        });
        Self {
            closing,
            thread: Some(thread),
        }
    }
}

impl Drop for Service {
    fn drop(&mut self) {
        self.closing.store(true, Ordering::Release);
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
    }
}

fn wait(child: &Child, closing: &AtomicBool, timeout: Duration) -> bool {
    let start = Instant::now();
    while child.running() && !closing.load(Ordering::Acquire) && start.elapsed() < timeout {
        thread::sleep(Duration::from_millis(50));
    }
    child.success()
}

fn executable(name: &str, variable: &str, fallback: PathBuf) -> io::Result<PathBuf> {
    let path = std::env::var_os(variable)
        .map(PathBuf::from)
        .unwrap_or(fallback);
    if path.is_absolute() && path.is_file() {
        return Ok(path);
    }
    if std::env::var_os(variable).is_none() {
        if let Some(path) = std::env::var_os("PATH")
            .into_iter()
            .flat_map(|paths| std::env::split_paths(&paths).collect::<Vec<_>>())
            .filter(|path| path.is_absolute())
            .map(|dir| dir.join(name))
            .find(|p| p.is_file())
        {
            return Ok(path);
        }
    }
    Err(io::Error::new(
        io::ErrorKind::NotFound,
        format!("Missing {name}; configure {variable}"),
    ))
}

fn supervise(root: &Path, closing: &AtomicBool, smoke: bool, bridge: &Bridge) -> io::Result<()> {
    let cache = root.join("desktop/.cache");
    fs::create_dir_all(&cache)?;
    let status = cache.join("owned-status.json");
    for name in [
        "owned-cleanup.json",
        "owned-unload.json",
        "owned-pids.txt",
        "protocol-status",
    ] {
        match fs::remove_file(cache.join(name)) {
            Ok(()) => {}
            Err(error) if error.kind() == io::ErrorKind::NotFound => {}
            Err(error) => return Err(error),
        }
    }
    fs::write(&status, r#"{"state":"preparing"}"#)?;
    let python = executable(
        "python.exe",
        "NOVA_PYTHON_EXE",
        root.join(".venv/Scripts/python.exe"),
    )?;
    let ollama = executable("ollama.exe", "NOVA_OLLAMA_EXE", PathBuf::new())?;
    let source = std::env::var_os("NOVA_MODEL_SOURCE")
        .map(PathBuf::from)
        .or_else(|| {
            std::env::var_os("USERPROFILE").map(|p| PathBuf::from(p).join(".ollama/models"))
        })
        .ok_or_else(|| io::Error::other("No installed model source"))?;
    let models = cache.join("owned-models");
    if !source.is_absolute() || source == models {
        return Err(io::Error::other("Invalid installed model source"));
    }
    let python_worker = |job: &Job, mode: &str, tail: &[&OsStr], handles: &[HANDLE]| {
        let mut args = vec![
            OsStr::new("-E"),
            OsStr::new("-m"),
            OsStr::new("nova.owned_worker"),
            OsStr::new(mode),
        ];
        args.extend_from_slice(tail);
        let numbers: Vec<_> = handles
            .iter()
            .map(|h| OsString::from((*h as usize).to_string()))
            .collect();
        args.extend(numbers.iter().map(|n| n.as_os_str()));
        job.spawn(&python, root, &args, &[], handles)
    };
    let job = Job::new()?;
    let prepare = python_worker(
        &job,
        "prepare",
        &[source.as_os_str(), models.as_os_str()],
        &[],
    )?;
    if !wait(&prepare, closing, Duration::from_secs(90)) {
        job.terminate();
        return Err(io::Error::other(
            "Model snapshot preparation interrupted or failed",
        ));
    }
    drop(job);
    let mut restarted = false;
    for _ in 0..4 {
        if closing.load(Ordering::Acquire) {
            return Ok(());
        }
        match serve_attempt(
            root,
            &cache,
            &status,
            &ollama,
            &models,
            closing,
            smoke,
            bridge,
            &python_worker,
        )? {
            Attempt::Stopped => return Ok(()),
            Attempt::Collision => (),
            Attempt::Disconnected if !restarted => {
                restarted = true;
                bridge.lifecycle("reloading");
            }
            Attempt::Disconnected => {
                return Err(io::Error::other("Owned worker disconnected again"))
            }
        }
    }
    Err(io::Error::other(
        "Owned Ollama port collided on three startup attempts",
    ))
}

fn pipe(child_reads: bool) -> io::Result<(File, File)> {
    use windows_sys::Win32::Foundation::{SetHandleInformation, HANDLE_FLAG_INHERIT};
    unsafe {
        let (mut r, mut w) = (ptr::null_mut(), ptr::null_mut());
        check(CreatePipe(&mut r, &mut w, ptr::null(), 65536))?;
        let pair = (File::from_raw_handle(r), File::from_raw_handle(w));
        check(SetHandleInformation(
            if child_reads { r } else { w },
            HANDLE_FLAG_INHERIT,
            HANDLE_FLAG_INHERIT,
        ))?;
        Ok(pair)
    }
}

enum Attempt {
    Stopped,
    Collision,
    Disconnected,
}

// The old job is fully drained before the supervisor may start a new session.
fn serve_attempt(
    root: &Path,
    cache: &Path,
    status: &Path,
    ollama: &Path,
    models: &Path,
    closing: &AtomicBool,
    smoke: bool,
    bridge: &Bridge,
    python_worker: &impl Fn(&Job, &str, &[&OsStr], &[HANDLE]) -> io::Result<Child>,
) -> io::Result<Attempt> {
    let job = Job::new()?;
    let reservation = (0..8)
        .find_map(|_| {
            TcpListener::bind((Ipv4Addr::LOCALHOST, 0))
                .ok()
                .filter(|socket| socket.local_addr().is_ok_and(|a| a.port() >= 49152))
        })
        .ok_or_else(|| io::Error::other("Could not reserve a high loopback port"))?;
    let port = reservation.local_addr()?.port();
    if port < 49152 {
        return Err(io::Error::other("Expected an ephemeral loopback port"));
    }
    let address = format!("127.0.0.1:{port}");
    drop(reservation);
    let server = job.spawn(
        &ollama,
        root,
        &[OsStr::new("serve")],
        &[
            ("OLLAMA_HOST", OsStr::new(&address)),
            ("OLLAMA_MODELS", models.as_os_str()),
            ("OLLAMA_NO_CLOUD", OsStr::new("1")),
            ("OLLAMA_NOPRUNE", OsStr::new("1")),
        ],
        &[],
    )?;
    let pid = server.pid.to_string();
    let port_arg = port.to_string();
    let args = [
        OsStr::new(&pid),
        OsStr::new(&port_arg),
        status.as_os_str(),
        OsStr::new(if smoke {
            "1"
        } else if bridge.synthetic() {
            "synthetic-text"
        } else {
            "0"
        }),
    ];
    let (bootstrap, boot) = pipe(true)?;
    let (commands, writer) = pipe(true)?;
    let (reader, events) = pipe(false)?;
    let worker = python_worker(
        &job,
        "serve",
        &args,
        &[
            bootstrap.as_raw_handle(),
            commands.as_raw_handle(),
            events.as_raw_handle(),
        ],
    )?;
    drop((bootstrap, commands, events));
    let mut link = Link::start(boot, reader, writer, bridge.clone(), smoke);
    let startup = Instant::now();
    let mut authenticated_at = None;
    let mut last_pids = Vec::new();
    let mut collision = false;
    let mut announced = false;
    while !closing.load(Ordering::Acquire) {
        if !link.ready && foreign_listener(port, server.pid).unwrap_or(false) {
            collision = true;
            break;
        }
        if !worker.running()
            || !server.running()
            || link.tick(startup).is_err()
            || (!link.ready
                && authenticated_at.is_some_and(|t: Instant| t.elapsed() > Duration::from_secs(90)))
        {
            break;
        }
        if link.authenticated() {
            authenticated_at.get_or_insert_with(Instant::now);
        }
        if !announced && link.ready && (!smoke || link.checked) {
            let _ = fs::write(
                cache.join("protocol-status"),
                if smoke {
                    "synthetic completed"
                } else {
                    "authenticated ready"
                },
            );
            announced = true;
        }
        if let Ok(pids) = job.pids() {
            if pids != last_pids {
                let _ = fs::write(
                    cache.join("owned-pids.txt"),
                    pids.iter()
                        .map(usize::to_string)
                        .collect::<Vec<_>>()
                        .join("\n"),
                );
                last_pids = pids;
            }
        }
        thread::sleep(Duration::from_millis(40));
    }
    let normal = closing.load(Ordering::Acquire);
    if normal {
        bridge.lifecycle("shutting_down");
        link.shutdown();
        wait(&worker, &AtomicBool::new(false), Duration::from_millis(500));
    } else if !collision {
        bridge.fault()
    }
    drop(link);
    worker.stop();
    let unloaded = !collision
        && server.running()
        && python_worker(&job, "unload", &args, &[])
            .is_ok_and(|child| wait(&child, &AtomicBool::new(false), Duration::from_millis(4900)));
    job.terminate();
    let empty = job.pids().is_ok_and(|pids| pids.is_empty());
    let _ = fs::write(
        cache.join("owned-cleanup.json"),
        format!(r#"{{"unloaded":{unloaded},"job_empty":{empty}}}"#),
    );
    if !empty {
        return Err(io::Error::other("Could not drain the owned job"));
    }
    if collision {
        return Ok(Attempt::Collision);
    }
    if !normal {
        if announced && !smoke {
            fs::write(status, r#"{"state":"reloading"}"#)?;
            return Ok(Attempt::Disconnected);
        }
        return Err(io::Error::other(
            "Owned service failed during startup or operation",
        ));
    }
    fs::write(status, r#"{"state":"stopped"}"#)?;
    Ok(Attempt::Stopped)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Read;
    #[test]
    fn native_control_during_blocked_generation() {
        use crate::protocol::{authenticate, read, valid, write};
        use serde_json::{json, Value};
        use uuid::Uuid;
        let root = Path::new(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .unwrap()
            .parent()
            .unwrap();
        let exe = executable(
            "python.exe",
            "NOVA_PYTHON_EXE",
            root.join(".venv/Scripts/python.exe"),
        )
        .unwrap();
        let job = Job::new().unwrap();
        let (bootstrap, mut boot) = pipe(true).unwrap();
        let (commands, mut writer) = pipe(true).unwrap();
        let (mut reader, events) = pipe(false).unwrap();
        let handles = [
            bootstrap.as_raw_handle(),
            commands.as_raw_handle(),
            events.as_raw_handle(),
        ];
        let values = handles.map(|h| OsString::from((h as usize).to_string()));
        let script = include_str!("../../../tests/fixtures/worker_pipe.py");
        let worker = job
            .spawn(
                &exe,
                root,
                &[
                    OsStr::new("-E"),
                    OsStr::new("-c"),
                    OsStr::new(script),
                    &values[0],
                    &values[1],
                    &values[2],
                ],
                &[],
                &handles,
            )
            .unwrap();
        drop((bootstrap, commands, events));
        let test = thread::spawn(move || {
            let session = Uuid::new_v4().to_string();
            let turn = Uuid::new_v4().to_string();
            authenticate(&mut boot, &mut reader, &mut writer, &session).unwrap();
            let mut seq = 0;
            let mut receive = || {
                let v = read(&mut reader).unwrap();
                assert!(valid(&v));
                assert_eq!(v["sessionId"], session);
                assert!(!v.to_string().contains("CANARY"));
                if v["kind"] == "event" {
                    seq += 1;
                    assert_eq!(v["sequence"], seq);
                }
                v
            };
            let command = |name: &str, payload: Value| {
                let mut v = json!({"kind":"command","version":1,"name":name,"sessionId":session,"payload":payload,"id":Uuid::new_v4().to_string()});
                if matches!(name, "submit" | "turn.cancel") {
                    v["turnId"] = json!(turn)
                }
                assert!(valid(&v));
                v
            };
            assert_eq!(receive()["payload"]["phase"], "booting");
            assert_eq!(receive()["payload"]["phase"], "idle");
            let submit = command(
                "submit",
                json!({"mode":"chat","origin":"desktop","text":"Synthetic test"}),
            );
            write(&mut writer, &submit).unwrap();
            assert_eq!(receive()["name"], "accepted");
            assert_eq!(receive()["payload"]["stage"], "routing");
            assert_eq!(receive()["payload"]["stage"], "generation");
            write(&mut writer, &submit).unwrap();
            assert_eq!(receive()["payload"]["code"], "duplicate");
            write(&mut writer, &command("snapshot", json!({"refresh":false}))).unwrap();
            assert_eq!(receive()["name"], "accepted");
            assert_eq!(receive()["payload"]["activeTurn"], turn);
            let start = Instant::now();
            write(&mut writer, &command("turn.cancel", json!({}))).unwrap();
            assert_eq!(receive()["name"], "accepted");
            let ack = start.elapsed();
            assert_eq!(receive()["payload"]["stage"], "stopping");
            let ended = receive();
            assert_eq!(ended["name"], "turn.ended");
            assert_eq!(ended["payload"]["outcome"], "cancelled");
            println!(
                "Native cancel acknowledgement {ack:?}, terminal {:?}",
                start.elapsed()
            );
            write(&mut writer, &command("shutdown", json!({}))).unwrap();
            assert_eq!(receive()["name"], "accepted");
        });
        let ok = wait(&worker, &AtomicBool::new(false), Duration::from_secs(12));
        if !ok {
            job.terminate()
        }
        test.join().unwrap();
        assert!(ok);
    }

    #[test]
    fn allowlist_excludes_an_unrelated_inheritable_pipe() {
        let job = Job::new().unwrap();
        let (mut reader, child_out) = pipe(false).unwrap();
        let (_other, unrelated) = pipe(false).unwrap();
        let exe = executable("python.exe", "NOVA_PYTHON_EXE", PathBuf::new()).unwrap();
        let script = format!(
            r#"import ctypes,os,msvcrt
k=ctypes.windll.kernel32
assert k.GetFileType({})!=3
fd=msvcrt.open_osfhandle({},os.O_WRONLY|os.O_BINARY)
os.write(fd,b'ok')"#,
            unrelated.as_raw_handle() as usize,
            child_out.as_raw_handle() as usize
        );
        let child = job
            .spawn(
                &exe,
                &std::env::current_dir().unwrap(),
                &[OsStr::new("-E"), OsStr::new("-c"), OsStr::new(&script)],
                &[],
                &[child_out.as_raw_handle()],
            )
            .unwrap();
        drop(child_out);
        assert!(wait(
            &child,
            &AtomicBool::new(false),
            Duration::from_secs(5)
        ));
        let mut bytes = Vec::new();
        reader.read_to_end(&mut bytes).unwrap();
        assert_eq!(bytes, b"ok");
    }
}
