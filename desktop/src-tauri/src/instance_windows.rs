//! Per-user instance coordination for the Windows desktop host.
//!
//! The global mutex and session-local owner record have protected DACLs. The
//! kernel drops them after the last handle closes, including after a crash.
//! Processes with the same user identity are within the trust boundary and
//! can alter the record or deny service.

use sha2::{Digest, Sha256};
use std::{
    ffi::c_void,
    fs::File,
    io::Read,
    mem, ptr,
    sync::atomic::{AtomicU32, Ordering},
    thread,
    time::Duration,
};
use windows_sys::Win32::{
    Foundation::{
        CloseHandle, GetLastError, LocalFree, SetLastError, ERROR_ALREADY_EXISTS,
        ERROR_FILE_NOT_FOUND, HANDLE, HWND, INVALID_HANDLE_VALUE, LPARAM, WAIT_TIMEOUT,
    },
    Security::{
        Authorization::{
            ConvertSidToStringSidW, ConvertStringSecurityDescriptorToSecurityDescriptorW,
            GetSecurityInfo, SetSecurityInfo, SE_KERNEL_OBJECT,
        },
        GetSecurityDescriptorControl, GetSecurityDescriptorDacl, GetTokenInformation,
        SetTokenInformation, TokenDefaultDacl, TokenUser, ACL, DACL_SECURITY_INFORMATION,
        OWNER_SECURITY_INFORMATION, PROTECTED_DACL_SECURITY_INFORMATION, PSECURITY_DESCRIPTOR,
        PSID, SECURITY_ATTRIBUTES, SE_DACL_PROTECTED, TOKEN_ADJUST_DEFAULT, TOKEN_DEFAULT_DACL,
        TOKEN_QUERY, TOKEN_USER,
    },
    System::{
        Memory::{
            CreateFileMappingW, MapViewOfFile, OpenFileMappingW, UnmapViewOfFile,
            FILE_MAP_ALL_ACCESS, FILE_MAP_READ, PAGE_READWRITE,
        },
        RemoteDesktop::ProcessIdToSessionId,
        Threading::{
            CreateMutexW, GetCurrentProcess, GetCurrentProcessId, GetCurrentThread, OpenProcess,
            OpenProcessToken, QueryFullProcessImageNameW, WaitForSingleObject,
            PROCESS_QUERY_LIMITED_INFORMATION, PROCESS_SYNCHRONIZE,
        },
    },
    UI::WindowsAndMessaging::{
        EnumWindows, GetForegroundWindow, GetWindowTextW, GetWindowThreadProcessId, IsIconic,
        SetForegroundWindow, ShowWindowAsync, SW_RESTORE,
    },
};

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(Some(0)).collect()
}
fn error(label: &str) -> String {
    format!("{label}: {}", std::io::Error::last_os_error())
}

struct OwnedHandle(HANDLE);
impl Drop for OwnedHandle {
    fn drop(&mut self) {
        unsafe {
            CloseHandle(self.0);
        }
    }
}
struct LocalAllocation(*mut c_void);
impl Drop for LocalAllocation {
    fn drop(&mut self) {
        unsafe {
            LocalFree(self.0);
        }
    }
}

/// Keep both objects alive until the host exits.
pub struct Guard {
    // Drop the session record before allowing a new primary.
    _local: OwnedHandle,
    _global: OwnedHandle,
}
pub enum Outcome {
    Primary(Guard),
    Activated,
    Relaunched,
}

unsafe fn sid_string(sid: PSID) -> Result<String, String> {
    let mut raw = ptr::null_mut();
    if ConvertSidToStringSidW(sid, &mut raw) == 0 {
        return Err(error("Cannot read user identity"));
    }
    let allocated = LocalAllocation(raw.cast());
    let mut len = 0;
    while *raw.add(len) != 0 {
        len += 1;
    }
    let text = String::from_utf16(std::slice::from_raw_parts(raw, len))
        .map_err(|_| "Invalid user identity".to_string())?;
    drop(allocated);
    Ok(text)
}

unsafe fn process_sid(process: HANDLE) -> Result<String, String> {
    let mut token = ptr::null_mut();
    if OpenProcessToken(process, TOKEN_QUERY, &mut token) == 0 {
        return Err(error("Cannot inspect process identity"));
    }
    let token = OwnedHandle(token);
    let mut bytes = 0;
    GetTokenInformation(token.0, TokenUser, ptr::null_mut(), 0, &mut bytes);
    if bytes == 0 {
        return Err(error("Cannot inspect token identity"));
    }
    // usize gives the TOKEN_USER and embedded pointer their required alignment.
    let mut buffer = vec![0usize; (bytes as usize).div_ceil(mem::size_of::<usize>())];
    if GetTokenInformation(
        token.0,
        TokenUser,
        buffer.as_mut_ptr().cast(),
        bytes,
        &mut bytes,
    ) == 0
    {
        return Err(error("Cannot inspect token identity"));
    }
    let user = &*(buffer.as_ptr().cast::<TOKEN_USER>());
    sid_string(user.User.Sid)
}

unsafe fn descriptor(sid: &str, mask: &str) -> Result<LocalAllocation, String> {
    // Use object-specific masks so the actual DACL can be compared exactly.
    let sddl = wide(&format!("O:{sid}D:P(A;;{mask};;;{sid})(A;;{mask};;;SY)"));
    let mut sd: PSECURITY_DESCRIPTOR = ptr::null_mut();
    if ConvertStringSecurityDescriptorToSecurityDescriptorW(
        sddl.as_ptr(),
        1,
        &mut sd,
        ptr::null_mut(),
    ) == 0
    {
        return Err(error("Cannot create instance security descriptor"));
    }
    Ok(LocalAllocation(sd.cast()))
}

unsafe fn dacl(sd: PSECURITY_DESCRIPTOR) -> Result<*mut ACL, String> {
    let (mut present, mut defaulted, mut acl) = (0, 0, ptr::null_mut());
    if GetSecurityDescriptorDacl(sd, &mut present, &mut acl, &mut defaulted) == 0
        || present == 0
        || acl.is_null()
    {
        return Err("Cannot read required access policy".into());
    }
    Ok(acl)
}

unsafe fn verify_object(
    handle: HANDLE,
    expected: PSECURITY_DESCRIPTOR,
    sid: &str,
) -> Result<(), String> {
    verify_access(handle, expected, sid, true)
}

unsafe fn verify_access(
    handle: HANDLE,
    expected: PSECURITY_DESCRIPTOR,
    sid: &str,
    require_protected: bool,
) -> Result<(), String> {
    let mut owner: PSID = ptr::null_mut();
    let mut actual_acl: *mut ACL = ptr::null_mut();
    let mut actual_sd: PSECURITY_DESCRIPTOR = ptr::null_mut();
    let rc = GetSecurityInfo(
        handle,
        SE_KERNEL_OBJECT,
        OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
        &mut owner,
        ptr::null_mut(),
        &mut actual_acl,
        ptr::null_mut(),
        &mut actual_sd,
    );
    if rc != 0 {
        return Err(format!(
            "Cannot verify instance ownership (Windows error {rc})"
        ));
    }
    let allocation = LocalAllocation(actual_sd.cast());
    if owner.is_null() || sid_string(owner)? != sid || actual_acl.is_null() {
        return Err("Instance object has an unexpected owner or access policy".into());
    }
    let expected_acl = dacl(expected)?;
    let mut control = 0;
    let mut revision = 0;
    if GetSecurityDescriptorControl(actual_sd, &mut control, &mut revision) == 0
        || (require_protected && control & SE_DACL_PROTECTED == 0)
    {
        return Err("Instance access policy is not protected".into());
    }
    if !matching_acl(actual_acl, expected_acl) {
        return Err("Instance object has an unexpected access policy".into());
    }
    drop(allocation);
    Ok(())
}

unsafe fn matching_acl(actual: *mut ACL, expected: *mut ACL) -> bool {
    !actual.is_null()
        && std::slice::from_raw_parts(actual.cast::<u8>(), (*actual).AclSize as usize)
            == std::slice::from_raw_parts(expected.cast::<u8>(), (*expected).AclSize as usize)
}

// PROCESS_ALL_ACCESS and THREAD_ALL_ACCESS have the same mask on the target.
// Keep the descriptor alive through creation and check both returned handles
// before allowing the suspended child to run.
pub(crate) struct ProcessSecurity {
    sd: LocalAllocation,
    sid: String,
}

impl ProcessSecurity {
    pub(crate) fn current() -> Result<Self, String> {
        unsafe {
            let sid = process_sid(GetCurrentProcess())?;
            let sd = descriptor(&sid, "0x001fffff")?;
            Ok(Self { sd, sid })
        }
    }

    pub(crate) fn attributes(&self) -> SECURITY_ATTRIBUTES {
        SECURITY_ATTRIBUTES {
            nLength: mem::size_of::<SECURITY_ATTRIBUTES>() as u32,
            lpSecurityDescriptor: self.sd.0,
            bInheritHandle: 0,
        }
    }

    pub(crate) unsafe fn verify(&self, handle: HANDLE) -> Result<(), String> {
        verify_object(handle, self.sd.0, &self.sid)
    }

    // The loader can create threads before main, and tightening a DACL does
    // not revoke handles opened earlier. A broadly created process is only
    // a bootstrapper. It never owns the instance, job, WebView or IPC.
    unsafe fn start_private(&self) -> Result<bool, String> {
        use std::os::windows::ffi::OsStrExt;
        use windows_sys::Win32::System::Threading::{
            CreateProcessW, PROCESS_INFORMATION, STARTUPINFOW,
        };
        let private = [GetCurrentProcess(), GetCurrentThread()]
            .into_iter()
            .all(|h| verify_access(h, self.sd.0, &self.sid, false).is_ok());
        let private_defaults = self.protect_host()?;
        if private && private_defaults {
            return Ok(false);
        }
        // The marker can only prevent recursion. It never grants trust.
        if std::env::args_os().any(|a| a == "--private-start") {
            return Err("Windows did not apply private startup permissions".into());
        }
        let exe = std::env::current_exe().map_err(|_| "Cannot locate NOVA executable")?;
        let path: Vec<u16> = exe.as_os_str().encode_wide().chain(Some(0)).collect();
        let mut command = wide(if std::env::args_os().any(|a| a == "--owned-smoke") {
            "nova-desktop.exe --private-start --owned-smoke"
        } else if std::env::args_os().any(|a| a == "--synthetic-text") {
            "nova-desktop.exe --private-start --synthetic-text"
        } else {
            "nova-desktop.exe --private-start"
        });
        let mut startup: STARTUPINFOW = mem::zeroed();
        startup.cb = mem::size_of_val(&startup) as u32;
        let mut process: PROCESS_INFORMATION = mem::zeroed();
        let attrs = self.attributes();
        if CreateProcessW(
            path.as_ptr(),
            command.as_mut_ptr(),
            &attrs,
            &attrs,
            0,
            0,
            ptr::null(),
            ptr::null(),
            &startup,
            &mut process,
        ) == 0
        {
            return Err(error("Cannot start private NOVA process"));
        }
        let _process = OwnedHandle(process.hProcess);
        let _thread = OwnedHandle(process.hThread);
        Ok(true)
    }

    unsafe fn protect_host(&self) -> Result<bool, String> {
        // Limit defaults on this process token only. This also covers new
        // threads and the interpreter started by a Windows venv redirector.
        // Generic rights are mapped separately for each object type.
        let defaults = descriptor(&self.sid, "GA")?;
        let policy = TOKEN_DEFAULT_DACL {
            DefaultDacl: dacl(defaults.0)?,
        };
        let mut token = ptr::null_mut();
        if OpenProcessToken(
            GetCurrentProcess(),
            TOKEN_QUERY | TOKEN_ADJUST_DEFAULT,
            &mut token,
        ) == 0
        {
            return Err(error("Cannot access host token defaults"));
        }
        let token = OwnedHandle(token);
        // Check the incoming defaults as well, since the loader may already
        // have used them for threads other than the initial one.
        let mut bytes = 0;
        GetTokenInformation(token.0, TokenDefaultDacl, ptr::null_mut(), 0, &mut bytes);
        let mut previous = vec![0usize; (bytes as usize).div_ceil(mem::size_of::<usize>())];
        if previous.is_empty()
            || GetTokenInformation(
                token.0,
                TokenDefaultDacl,
                previous.as_mut_ptr().cast(),
                bytes,
                &mut bytes,
            ) == 0
        {
            return Err(error("Cannot inspect host token defaults"));
        }
        let incoming = (*previous.as_ptr().cast::<TOKEN_DEFAULT_DACL>()).DefaultDacl;
        let private = matching_acl(incoming, policy.DefaultDacl);
        if SetTokenInformation(
            token.0,
            TokenDefaultDacl,
            ptr::from_ref(&policy).cast(),
            mem::size_of_val(&policy) as u32,
        ) == 0
        {
            return Err(error("Cannot restrict host token defaults"));
        }
        for handle in [GetCurrentProcess(), GetCurrentThread()] {
            let rc = SetSecurityInfo(
                handle,
                SE_KERNEL_OBJECT,
                DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                ptr::null_mut(),
                ptr::null_mut(),
                dacl(self.sd.0)?,
                ptr::null(),
            );
            if rc != 0 {
                return Err(format!("Cannot restrict host access (Windows error {rc})"));
            }
            self.verify(handle)?;
        }
        Ok(private)
    }
}

unsafe fn create_marker(
    name: &str,
    sd: PSECURITY_DESCRIPTOR,
    sid: &str,
) -> Result<(OwnedHandle, bool), String> {
    let attrs = SECURITY_ATTRIBUTES {
        nLength: mem::size_of::<SECURITY_ATTRIBUTES>() as u32,
        lpSecurityDescriptor: sd,
        bInheritHandle: 0,
    };
    SetLastError(0);
    let h = CreateMutexW(&attrs, 0, wide(name).as_ptr());
    let status = GetLastError();
    if h.is_null() {
        return Err(error("Cannot create instance ownership object"));
    }
    let handle = OwnedHandle(h);
    verify_object(handle.0, sd, sid)?;
    Ok((handle, status == ERROR_ALREADY_EXISTS))
}

unsafe fn create_local(
    name: &str,
    sd: PSECURITY_DESCRIPTOR,
    sid: &str,
) -> Result<OwnedHandle, String> {
    let attrs = SECURITY_ATTRIBUTES {
        nLength: mem::size_of::<SECURITY_ATTRIBUTES>() as u32,
        lpSecurityDescriptor: sd,
        bInheritHandle: 0,
    };
    SetLastError(0);
    let h = CreateFileMappingW(
        INVALID_HANDLE_VALUE,
        &attrs,
        PAGE_READWRITE,
        0,
        mem::size_of::<AtomicU32>() as u32,
        wide(name).as_ptr(),
    );
    let status = GetLastError();
    if h.is_null() {
        return Err(error("Cannot create session owner record"));
    }
    let handle = OwnedHandle(h);
    if status == ERROR_ALREADY_EXISTS {
        return Err("A session owner record already exists; NOVA refused to start".into());
    }
    verify_object(handle.0, sd, sid)?;
    let view = MapViewOfFile(
        handle.0,
        FILE_MAP_ALL_ACCESS,
        0,
        0,
        mem::size_of::<AtomicU32>(),
    );
    if view.Value.is_null() {
        return Err(error("Cannot publish session owner"));
    }
    (*(view.Value.cast::<AtomicU32>())).store(GetCurrentProcessId(), Ordering::Release);
    if UnmapViewOfFile(view) == 0 {
        return Err(error("Cannot finish publishing session owner"));
    }
    Ok(handle)
}

unsafe fn open_local(
    name: &str,
    sd: PSECURITY_DESCRIPTOR,
    sid: &str,
) -> Result<Option<(OwnedHandle, u32)>, String> {
    let h = OpenFileMappingW(FILE_MAP_ALL_ACCESS, 0, wide(name).as_ptr());
    if h.is_null() {
        if GetLastError() == ERROR_FILE_NOT_FOUND {
            return Ok(None);
        }
        return Err(error("Cannot inspect session instance object"));
    }
    let handle = OwnedHandle(h);
    verify_object(handle.0, sd, sid)?;
    let view = MapViewOfFile(handle.0, FILE_MAP_READ, 0, 0, mem::size_of::<AtomicU32>());
    if view.Value.is_null() {
        return Err(error("Cannot read session owner"));
    }
    let pid = (*(view.Value.cast::<AtomicU32>())).load(Ordering::Acquire);
    if UnmapViewOfFile(view) == 0 {
        return Err(error("Cannot finish reading session owner"));
    }
    Ok(Some((handle, pid)))
}

fn file_digest(path: &std::path::Path) -> Result<Vec<u8>, String> {
    let mut file =
        File::open(path).map_err(|_| "Cannot inspect the running NOVA executable".to_string())?;
    let mut hash = Sha256::new();
    let mut buffer = [0u8; 65536];
    loop {
        let n = file
            .read(&mut buffer)
            .map_err(|_| "Cannot inspect the running NOVA executable".to_string())?;
        if n == 0 {
            break;
        }
        hash.update(&buffer[..n]);
    }
    Ok(hash.finalize().to_vec())
}

struct Search {
    pid: u32,
    matches: Vec<HWND>,
}
unsafe extern "system" fn find_window(hwnd: HWND, data: LPARAM) -> i32 {
    let search = &mut *(data as *mut Search);
    let mut text = [0u16; 64];
    let count = GetWindowTextW(hwnd, text.as_mut_ptr(), text.len() as i32);
    if count <= 0 || String::from_utf16_lossy(&text[..count as usize]) != "NOVA" {
        return 1;
    }
    let mut pid = 0;
    GetWindowThreadProcessId(hwnd, &mut pid);
    if pid == search.pid {
        search.matches.push(hwnd);
    }
    1
}

fn verify_owner_session(pid: u32, session: u32, owner: Option<u32>) -> Result<(), String> {
    if pid == 0 || owner != Some(session) {
        return Err("The session owner could not be verified".into());
    }
    Ok(())
}

unsafe fn activate(sid: &str, pid: u32) -> Result<(), String> {
    let mut session = 0;
    if ProcessIdToSessionId(GetCurrentProcessId(), &mut session) == 0 {
        return Err(error("Cannot determine Windows session"));
    }
    let process = OpenProcess(
        PROCESS_SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION,
        0,
        pid,
    );
    if process.is_null() {
        return Err(error("Cannot inspect session owner"));
    }
    let process = OwnedHandle(process);
    let mut owner_session = 0;
    let known_session = ProcessIdToSessionId(pid, &mut owner_session) != 0;
    verify_owner_session(pid, session, known_session.then_some(owner_session))?;
    if process_sid(process.0).as_deref() != Ok(sid) {
        return Err("The session owner has an unexpected identity".into());
    }
    let mut path = vec![0u16; 32768];
    let mut len = path.len() as u32;
    if QueryFullProcessImageNameW(process.0, 0, path.as_mut_ptr(), &mut len) == 0 {
        return Err(error("Cannot identify session owner"));
    }
    let owner_exe = std::path::PathBuf::from(String::from_utf16_lossy(&path[..len as usize]));
    let exe =
        std::env::current_exe().map_err(|_| "Cannot identify this NOVA executable".to_string())?;
    let digest = file_digest(&exe)?;
    if file_digest(&owner_exe)? != digest {
        return Err(
            "The running NOVA executable differs from this build. Select its window manually."
                .into(),
        );
    }
    for _ in 0..100 {
        if WaitForSingleObject(process.0, 0) != WAIT_TIMEOUT {
            return Err("The existing NOVA instance exited. Please retry.".into());
        }
        let mut search = Search {
            pid,
            matches: Vec::new(),
        };
        if EnumWindows(Some(find_window), &mut search as *mut _ as LPARAM) == 0 {
            return Err(error("Cannot inspect NOVA windows"));
        }
        if search.matches.len() > 1 {
            return Err("Multiple matching NOVA windows were found; activation was refused".into());
        }
        if let Some(&hwnd) = search.matches.first() {
            let mut window_pid = 0;
            GetWindowThreadProcessId(hwnd, &mut window_pid);
            if window_pid != pid || WaitForSingleObject(process.0, 0) != WAIT_TIMEOUT {
                return Err(
                    "The existing NOVA window changed during activation. Please retry.".into(),
                );
            }
            if IsIconic(hwnd) != 0 {
                ShowWindowAsync(hwnd, SW_RESTORE);
                for _ in 0..50 {
                    if IsIconic(hwnd) == 0 {
                        break;
                    }
                    thread::sleep(Duration::from_millis(20));
                }
            }
            GetWindowThreadProcessId(hwnd, &mut window_pid);
            if window_pid != pid || WaitForSingleObject(process.0, 0) != WAIT_TIMEOUT {
                return Err(
                    "The existing NOVA window changed during restore. Please retry.".into(),
                );
            }
            // Foreground changes across input queues can complete asynchronously.
            SetForegroundWindow(hwnd);
            for _ in 0..25 {
                if IsIconic(hwnd) == 0 && GetForegroundWindow() == hwnd {
                    let mut current_pid = 0;
                    GetWindowThreadProcessId(hwnd, &mut current_pid);
                    if current_pid == pid && WaitForSingleObject(process.0, 0) == WAIT_TIMEOUT {
                        return Ok(());
                    }
                    break;
                }
                thread::sleep(Duration::from_millis(20));
            }
            return Err("NOVA is running in this session, but Windows did not allow it to receive focus. Select its window manually.".into());
        }
        thread::sleep(Duration::from_millis(100));
    }
    Err("NOVA is already running in this session, but its window could not be found or verified. Select it manually or retry.".into())
}

pub fn acquire() -> Result<Outcome, String> {
    unsafe {
        let policy = ProcessSecurity::current()?;
        if policy.start_private()? {
            return Ok(Outcome::Relaunched);
        }
        let sid = policy.sid;
        let sd = descriptor(&sid, "0x001f0001")?;
        let local_sd = descriptor(&sid, "0x000f001f")?;
        let global_name = format!("Global\\NOVA.Desktop.Instance.{sid}");
        let local_name = format!("Local\\NOVA.Desktop.Owner.{sid}");
        let (global, exists) = create_marker(&global_name, sd.0.cast(), &sid)?;
        if !exists {
            let local = create_local(&local_name, local_sd.0.cast(), &sid)?;
            return Ok(Outcome::Primary(Guard {
                _global: global,
                _local: local,
            }));
        }
        for _ in 0..20 {
            if let Some((_local, pid)) = open_local(&local_name, local_sd.0.cast(), &sid)? {
                if pid != 0 {
                    activate(&sid, pid)?;
                    return Ok(Outcome::Activated);
                }
            }
            thread::sleep(Duration::from_millis(100));
        }
        Err("NOVA is already running in another Windows session, or is still starting. Switch to that session or retry.".into())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn protects_host_and_future_thread_defaults() {
        // Isolate the token change from the parallel test runner.
        const CHILD: &str = "NOVA_TEST_PRIVATE_TOKEN";
        if std::env::var_os(CHILD).is_none() {
            let status = std::process::Command::new(std::env::current_exe().unwrap())
                .args([
                    "--exact",
                    "instance_windows::tests::protects_host_and_future_thread_defaults",
                ])
                .env(CHILD, "1")
                .status()
                .unwrap();
            assert!(status.success());
            return;
        }
        unsafe {
            let policy = ProcessSecurity::current().unwrap();
            policy.protect_host().unwrap();
            let unexpected = descriptor(&policy.sid, "0x001f0001").unwrap();
            assert!(verify_object(GetCurrentProcess(), unexpected.0, &policy.sid).is_err());
            thread::spawn(|| {
                // New threads use the token ACL without an explicit protected flag.
                let expected = ProcessSecurity::current().unwrap();
                verify_access(GetCurrentThread(), expected.sd.0, &expected.sid, false).unwrap();
            })
            .join()
            .unwrap();
        }
    }

    #[test]
    fn anonymous_token_cannot_open_owner_objects() {
        use windows_sys::Win32::{
            Security::{ImpersonateAnonymousToken, RevertToSelf},
            System::Threading::{GetCurrentThread, OpenMutexW},
        };
        unsafe {
            let sid = process_sid(GetCurrentProcess()).unwrap();
            let name = format!("Local\\NOVA.Test.Anonymous.{}", GetCurrentProcessId());
            let local = format!("{name}.Owner");
            let sd = descriptor(&sid, "0x001f0001").unwrap();
            let map_sd = descriptor(&sid, "0x000f001f").unwrap();
            let (_marker, exists) = create_marker(&name, sd.0.cast(), &sid).unwrap();
            assert!(!exists);
            let _owner = create_local(&local, map_sd.0.cast(), &sid).unwrap();
            let (name, local) = (wide(&name), wide(&local));
            assert_ne!(ImpersonateAnonymousToken(GetCurrentThread()), 0);
            let mutex = OpenMutexW(1, 0, name.as_ptr());
            let first = GetLastError();
            let mapping = OpenFileMappingW(FILE_MAP_READ, 0, local.as_ptr());
            let second = GetLastError();
            assert_ne!(RevertToSelf(), 0);
            assert!(mutex.is_null() && mapping.is_null());
            assert_eq!((first, second), (5, 5));
        }
    }

    #[test]
    fn refuses_different_or_unavailable_session_and_zero_pid() {
        assert!(verify_owner_session(42, 1, Some(1)).is_ok());
        assert!(verify_owner_session(42, 1, Some(2)).is_err());
        assert!(verify_owner_session(42, 1, None).is_err());
        assert!(verify_owner_session(0, 1, Some(1)).is_err());
    }

    #[test]
    fn rejects_an_incorrect_access_mask_even_for_the_same_owner() {
        unsafe {
            let sid = process_sid(GetCurrentProcess()).unwrap();
            let sd = descriptor(&sid, "0x001f0001").unwrap();
            let wrong = descriptor(&sid, "0x000f001f").unwrap();
            let name = format!("Local\\NOVA.Test.Marker.{}", GetCurrentProcessId());
            let (marker, exists) = create_marker(&name, sd.0.cast(), &sid).unwrap();
            assert!(!exists);
            assert!(verify_object(marker.0, wrong.0.cast(), &sid).is_err());
            assert!(verify_object(marker.0, sd.0.cast(), "S-1-0-0").is_err());
            let (duplicate, exists) = create_marker(&name, sd.0.cast(), &sid).unwrap();
            assert!(exists);
            drop(marker);
            assert!(create_marker(&name, sd.0.cast(), &sid).unwrap().1);
            drop(duplicate);
            assert!(!create_marker(&name, sd.0.cast(), &sid).unwrap().1);
        }
    }

    #[test]
    fn owner_record_is_exclusive_and_lives_until_last_reader_closes() {
        unsafe {
            let sid = process_sid(GetCurrentProcess()).unwrap();
            let sd = descriptor(&sid, "0x000f001f").unwrap();
            let name = format!("Local\\NOVA.Test.Owner.{}", GetCurrentProcessId());
            let owner = create_local(&name, sd.0.cast(), &sid).unwrap();
            let (reader, pid) = open_local(&name, sd.0.cast(), &sid).unwrap().unwrap();
            assert_eq!(pid, GetCurrentProcessId());
            drop(owner);
            assert!(create_local(&name, sd.0.cast(), &sid).is_err());
            drop(reader);
            assert!(open_local(&name, sd.0.cast(), &sid).unwrap().is_none());
        }
    }
}
