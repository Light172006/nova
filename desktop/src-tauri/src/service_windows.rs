use std::{
    collections::BTreeMap,
    ffi::{c_void, OsStr, OsString},
    fs, io, mem,
    net::{Ipv4Addr, TcpListener},
    os::windows::ffi::OsStrExt,
    path::{Path, PathBuf},
    ptr,
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc,
    },
    thread::{self, JoinHandle},
    time::{Duration, Instant},
};
use windows_sys::Win32::{
    Foundation::{CloseHandle, HANDLE, WAIT_OBJECT_0, WAIT_TIMEOUT},
    System::{JobObjects::*, Threading::*},
};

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
            InitializeProcThreadAttributeList(ptr::null_mut(), 1, 0, &mut size);
            let mut storage = vec![0usize; size.div_ceil(mem::size_of::<usize>())];
            let list = storage.as_mut_ptr().cast();
            check(InitializeProcThreadAttributeList(list, 1, 0, &mut size))?;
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
            let mut startup: STARTUPINFOEXW = mem::zeroed();
            startup.StartupInfo.cb = mem::size_of::<STARTUPINFOEXW>() as u32;
            startup.lpAttributeList = list;
            let mut process: PROCESS_INFORMATION = mem::zeroed();
            check(CreateProcessW(
                wide(exe.as_os_str()).as_ptr(),
                command.as_mut_ptr(),
                ptr::null(),
                ptr::null(),
                0,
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
            if IsProcessInJob(child.handle.0, job, &mut assigned) == 0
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
    pub fn start(root: PathBuf, smoke: bool) -> Self {
        let closing = Arc::new(AtomicBool::new(false));
        let signal = closing.clone();
        let thread = thread::spawn(move || {
            if let Err(error) = supervise(&root, &signal, smoke) {
                if !signal.load(Ordering::Acquire) {
                    eprintln!("NOVA owned service: {error}");
                    let _ = fs::write(
                        root.join("desktop/.cache/owned-status.json"),
                        r#"{"state":"failed"}"#,
                    );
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

fn supervise(root: &Path, closing: &AtomicBool, smoke: bool) -> io::Result<()> {
    let cache = root.join("desktop/.cache");
    fs::create_dir_all(&cache)?;
    let status = cache.join("owned-status.json");
    for name in ["owned-cleanup.json", "owned-pids.txt"] {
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
    let job = Job::new()?;
    let python_worker = |mode: &str, tail: &[&OsStr]| {
        let mut args = vec![
            OsStr::new("-E"),
            OsStr::new("-m"),
            OsStr::new("nova.owned_worker"),
            OsStr::new(mode),
        ];
        args.extend_from_slice(tail);
        job.spawn(&python, root, &args, &[])
    };
    let prepare = python_worker("prepare", &[source.as_os_str(), models.as_os_str()])?;
    if !wait(&prepare, closing, Duration::from_secs(90)) {
        job.terminate();
        return Err(io::Error::other(
            "Model snapshot preparation interrupted or failed",
        ));
    }
    if closing.load(Ordering::Acquire) {
        return Ok(());
    }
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
    )?;
    let pid = server.pid.to_string();
    let port = port.to_string();
    let args = [
        OsStr::new(&pid),
        OsStr::new(&port),
        status.as_os_str(),
        OsStr::new(if smoke { "1" } else { "0" }),
    ];
    let worker = python_worker("serve", &args)?;
    let startup = Instant::now();
    let mut ready = false;
    let mut last_pids = Vec::new();
    while !closing.load(Ordering::Acquire) && worker.running() && server.running() {
        if !ready && fs::read_to_string(&status).is_ok_and(|s| s.contains(r#""state": "ready""#)) {
            ready = true;
        }
        if !ready && startup.elapsed() > Duration::from_secs(105) {
            break;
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
        thread::sleep(Duration::from_millis(100));
    }
    let normal = closing.load(Ordering::Acquire);
    worker.stop();
    let unloaded = server.running()
        && python_worker("unload", &args)
            .is_ok_and(|child| wait(&child, &AtomicBool::new(false), Duration::from_secs(6)));
    job.terminate();
    let empty = job.pids().is_ok_and(|pids| pids.is_empty());
    let _ = fs::write(
        cache.join("owned-cleanup.json"),
        format!(r#"{{"unloaded":{unloaded},"job_empty":{empty}}}"#),
    );
    if !normal {
        return Err(io::Error::other(
            "Owned service failed during startup or operation",
        ));
    }
    Ok(())
}
