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
            GetSecurityInfo, SE_KERNEL_OBJECT,
        },
        GetSecurityDescriptorControl, GetSecurityDescriptorDacl, GetTokenInformation, TokenUser,
        ACL, DACL_SECURITY_INFORMATION, OWNER_SECURITY_INFORMATION, PSECURITY_DESCRIPTOR, PSID,
        SECURITY_ATTRIBUTES, SE_DACL_PROTECTED, TOKEN_QUERY, TOKEN_USER,
    },
    System::{
        Memory::{
            CreateFileMappingW, MapViewOfFile, OpenFileMappingW, UnmapViewOfFile,
            FILE_MAP_ALL_ACCESS, FILE_MAP_READ, PAGE_READWRITE,
        },
        RemoteDesktop::ProcessIdToSessionId,
        Threading::{
            CreateMutexW, GetCurrentProcess, GetCurrentProcessId, OpenProcess, OpenProcessToken,
            QueryFullProcessImageNameW, WaitForSingleObject, PROCESS_QUERY_LIMITED_INFORMATION,
            PROCESS_SYNCHRONIZE,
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

unsafe fn verify_object(
    handle: HANDLE,
    expected: PSECURITY_DESCRIPTOR,
    sid: &str,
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
    let mut present = 0;
    let mut defaulted = 0;
    let mut expected_acl: *mut ACL = ptr::null_mut();
    if GetSecurityDescriptorDacl(expected, &mut present, &mut expected_acl, &mut defaulted) == 0
        || present == 0
        || expected_acl.is_null()
    {
        return Err("Cannot read expected instance access policy".into());
    }
    let mut control = 0;
    let mut revision = 0;
    if GetSecurityDescriptorControl(actual_sd, &mut control, &mut revision) == 0
        || control & SE_DACL_PROTECTED == 0
    {
        return Err("Instance access policy is not protected".into());
    }
    let actual_len = (*actual_acl).AclSize as usize;
    let expected_len = (*expected_acl).AclSize as usize;
    if actual_len != expected_len
        || std::slice::from_raw_parts(actual_acl.cast::<u8>(), actual_len)
            != std::slice::from_raw_parts(expected_acl.cast::<u8>(), expected_len)
    {
        return Err("Instance object has an unexpected access policy".into());
    }
    drop(allocation);
    Ok(())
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
        let sid = process_sid(GetCurrentProcess())?;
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
