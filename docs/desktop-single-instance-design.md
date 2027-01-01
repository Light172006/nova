# Windows per-user single-instance design

**Current Windows evidence** — See the [original closure review](desktop-closure.md) and [milestone 06 D4 closure](desktop-worker-protocol.md#different-account-follow-up). The warm short-prompt comparison passed. Two [disconnected launches](desktop-network.md) passed. Runtime traffic remains open. Real cross-session verification is deferred under D3.

The Windows host uses the current process token's user SID to name a `Global\NOVA.Desktop.Instance.<SID>` mutex. It creates a session-local `Local\NOVA.Desktop.Owner.<SID>` memory mapping containing the primary process ID. Both objects use explicit protected DACLs granting full object access only to that SID and SYSTEM. The host checks the owner, protected-DACL flag, and exact DACL of an object before using it. Creation errors, pre-existing local owner records, access failures, and mismatched security descriptors fail closed.

The mutex is a lifetime marker: no thread acquires it. The primary retains both handles until exit, and Windows releases them on process termination. A duplicate retains its handles while checking the owner and exits instead of creating a second desktop. Another holder can temporarily keep a named object alive after a crash; recovery requires every holder to close its handle.

For a same-session duplicate, the host reads the PID from the protected local record and opens that process. It verifies the process token SID, Windows session, and on-disk executable SHA-256 against the launching build. It searches for the NOVA window belonging to that PID, checks the PID and process liveness again, then asks Windows to restore and foreground the window directly. No arguments, paths, renderer data, or cross-session window messages are forwarded. If Windows denies foreground activation, verification fails, the executable differs, or the window is unavailable, the duplicate exits with an explanatory message instead of launching another host. A running instance from a different build must be selected manually.

If the global mutex exists but the local record is absent for two seconds, the duplicate reports that NOVA may be running in another Windows session or still starting and asks the user to switch sessions or retry. That fallback is deliberately ambiguous: it avoids claiming knowledge of the other session during a startup race. The implementation does not bypass Windows session isolation.

The security boundary is the Windows user SID. SYSTEM and processes running as the same user can access the objects; a same-user process can alter the local PID record, pre-create an object, or keep a handle open and deny service. The process identity, session, executable digest, and window PID checks limit accidental or other-user activation, but the record and on-disk digest are not a defense against a malicious process with equivalent user privileges, administrative access, or permission to modify the executable. Predictable object names can be squatted to cause denial of service. Do not treat this mechanism as an authorization boundary against same-user code.

The native integration suite is `tests/windows_desktop_instance.ps1`. On the Windows target it passed same-session minimize/restore/focus, a byte-identical copy in a path with spaces, rejection of a modified executable image, five concurrent starts, forced termination after startup and at three early-start timings, rejection of pre-created objects with unexpected DACLs, rejection of an owner record pointing to a different executable, recovery after object removal, and a simulated global-owner-without-local-record message. The simulation is **not** a real cross-session test. The milestone 06 follow-up verifies different-user isolation and foreground denial. Actual separate sessions for the same user, all crash interleavings and independent security review remain unverified. An intermediate build once did not exit promptly after an immediate close request; three targeted immediate-close trials passed on the final release, without proving every possible startup timing.

The closure changes release the local record before the global marker, open the owner process before checking its session, use the process wait state for liveness and recheck the foreground window after a bounded wait. The final release also passed a stale PID integration case. These checks do not authenticate creation time or defeat a malicious peer with the same SID.

## Private process startup

D4 distinguishes the account SID from the logon SID. In this Windows secondary-logon test two non-elevated processes with different user SIDs shared a logon SID. Default [process permissions](https://learn.microsoft.com/en-us/windows/win32/procthread/process-security-and-access-rights) and [thread permissions](https://learn.microsoft.com/en-us/windows/win32/procthread/thread-security-and-access-rights) came from the creator's token. The original ownership objects already had user-specific DACLs. They did not control who could open the processes holding their handles.

```mermaid
flowchart TD
    A[Executable entry] --> B{Incoming process, thread and token defaults private?}
    B -->|No| C[Restrict local defaults and launch same image once]
    C -->|Explicit process and thread descriptors, no inherited handles| A
    B -->|Yes| D[Protect and verify host before instance acquisition]
    D --> E[Same SID mutex and owner mapping]
    E -->|Primary| F[WebView and supervisor]
    F --> G[Create suspended job member with private descriptors]
    G --> H[Verify both descriptors and job before resume]
```

The entry path compares the incoming process and initial thread owner and DACL with the current token user and SYSTEM. It checks the incoming [token default DACL](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-token_default_dacl) because a loader thread may already exist. It sets only the process token's creation default to generic full control for these two SIDs, mapped by Windows per object type. It applies [protected DACLs](https://learn.microsoft.com/en-us/windows/win32/api/aclapi/nf-aclapi-setsecurityinfo) to the current process and initial thread and checks owner, protection and exact ACL. Failures stop startup. No account, privilege, system policy or repository ACL change is needed.

A process created with broader permissions cannot revoke pre-existing handles by tightening its DACL. It exits after starting the same absolute image with private process and thread descriptors and inheritance off. The new process checks everything again. The internal `--private-start` argument only blocks another handoff. Only the existing smoke option can be forwarded. The short-lived launcher has no ownership objects, job, bootstrap key or worker handles. It can still be interrupted before the handoff. Track the verified owner PID, which may differ from the launch PID. A successful handoff alone says nothing about readiness.

Every supervised [CreateProcessW](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-createprocessw) uses non-inheritable process and initial-thread security attributes with only user and SYSTEM access. The supervisor checks both while suspended and terminates a failed child. Job assignment at creation, the three-handle worker allowlist and kill-on-close remain in place. The token default also covers newly created threads and the Python interpreter started by a virtual environment launcher. The private DACL does not authenticate the loopback listener or protect against privileged or equivalent-user code.

The tests that need a stable PID immediately at creation use [Python](../tests/windows_release.py) or [PowerShell fixture support](../tests/fixtures/ReleaseLauncher.cs) to scope the same creation default to the launch call and restore the test runner's previous default. The [different-account test](../tests/windows_d4.ps1) uses the ordinary release entry and observes the handoff independently.
