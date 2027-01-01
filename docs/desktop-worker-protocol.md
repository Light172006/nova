# Milestone 06 · Worker protocol and lifecycle

31 December 2026 · Native Windows 10.0.26300 · One Windows user, one interactive session. Branch `feat/nova-worker-protocol` starts at `727ba52c6f7ec382a5434c5b1f2da8f737572697`, matching the local and tracked milestone 05 tips. Implementation and tests are uncommitted. The existing untracked `.codex/` directory was preserved. [Plan §5](ui-plan.md#5-desktop-protocol-and-trust-boundary) governs this interface.

## Architecture

```mermaid
flowchart LR
  W[Bundled main window] -->|runtime_snapshot| R[Rust origin and schema check]
  R -->|Coalesced probe| S[Supervisor and session state]
  S -->|Private command pipe| C[Python control reader]
  C -->|One active turn| T[Work thread and SessionController]
  CLI[CLI and ConsoleReview] --> T
  T --> O[Orchestrator and ChatSession]
  O --> A[Authorization and guarded executors]
  A -->|Pause at review| T
  O -->|AgentResponse| T
  C --> Q[Bounded output]
  T --> Q
  Q -->|Private event pipe| S
  S -->|Status projection| R
  R --> W
  O -->|Verified loopback| L[Dedicated Ollama]
```

The CLI and desktop construct separate instances of the same controller. Each worker has a single controller and one Orchestrator with its existing Authorization. Rust assigns the wire session, mutation UUIDs, turn UUID and desktop origin. The worker binds each active wire turn to a fresh cancellation object and the existing internal authorization turn. Neither the inner authorization session nor its invocation crosses the pipe. The CLI retains console input, speech, exit and review presentation. CLI imports do not depend on desktop packages.

The Windows primary still reserves the SID-scoped instance, starts the static window and supervises model preparation and each server attempt in kill-on-close jobs. Preparation verifies local blobs. The Python server adapter checks the process handle, IPv4 listener PID, local model identity, warm-up and residency. The authenticated boot and idle snapshots govern host readiness. Files in `desktop/.cache` are diagnostics only. The service still checks listener ownership before local requests and periodically after warm-up. A startup collision can select a new port only after the previous job drains. No previous application command is carried forward.

### Ownership and authentication

```mermaid
sequenceDiagram
  participant H as Rust
  participant B as Bootstrap pipe
  participant P as Supervised Python
  H->>B: 32 random bytes
  B->>P: One read, child closes bootstrap
  H->>P: version 1, sessionId, host challenge
  P->>H: Echo hello, worker challenge, worker MAC
  H->>P: version 1, sessionId, host MAC
  P->>H: Authenticated boot snapshot, sequence 1
  H->>P: Snapshot probes, including refresh
  P->>H: Correlated acceptance and ordered state
  P->>H: Idle after verified warm-up
  H->>P: Optional synthetic submit
  P->>H: Accepted, phase, final, one terminal
  H->>P: Shutdown
  H->>H: Unload, terminate owned job, verify empty
```

Rust creates three anonymous byte pipes. Only bootstrap read, command read and event write are inheritable. `PROC_THREAD_ATTRIBUTE_HANDLE_LIST` accompanies the existing `PROC_THREAD_ATTRIBUTE_JOB_LIST` and suspended creation. The host verifies job membership before resume and immediately drops its copies of the three child ends. All other launches retain inheritance off. Handle numbers identify the ends to the worker. Python clears inheritance and takes ownership through binary, unbuffered CRT descriptors. The host authentication thread owns bootstrap write and both host data ends until proof exchange. It drops bootstrap, transfers command write to the writer thread and continues reading events. Process and job handles remain with the supervisor. RAII, worker exit and job termination cover failed starts and blocked pipe operations. Standard output and error have no protocol role. Failure diagnostics use categories and lifecycle data. The worker never logs a failed frame or MAC.

The host uses OS randomness and a fresh 256-bit key per launch. Each peer generates an independent 32-byte challenge, encoded as 64 lowercase hexadecimal characters. Both compute HMAC-SHA-256 over ASCII `NOVA/1/{role}/{sessionId}/{host}/{worker}` with role `host` or `worker`. The session UUID is canonical lowercase. MACs are lowercase hex. RustCrypto `verify_slice` and Python `hmac.compare_digest` verify proofs. Each handshake is single use. The worker checks the host before entering its reader and the host requires a validated boot snapshot before command traffic. Replayed records fail against a new key or challenge, or fail application decoding. The key never travels in arguments, environment, configuration, diagnostics or WebView. Pipe privacy depends on Windows handle isolation. Processes with equivalent user rights and a modified trusted checkout are outside this guarantee.

## Version 1 records

All records after the raw bootstrap key, including authentication JSON, use a **four-byte unsigned big-endian byte count** followed by exactly that many UTF-8 JSON bytes. The count excludes the header and must be 1 through 1,048,576 before body allocation. Reads and writes run to completion. Unexpected EOF, duplicate JSON keys, malformed data, version mismatch, invalid field types, unknown fields or disallowed session/direction close the connection. Schema-valid unavailable capabilities receive a correlated `rejected` record with code `unsupported`. Structural violations fail closed before dispatch.

[Field definitions](../desktop/protocol/v1.json) are shared by the Python validator, Rust binary and TypeScript guard. A rule object lists required fields with `?` marking optional keys. Lists enumerate allowed values. A rule with `items` bounds an array. Named rules refer to the types, number intervals or UTF-8 byte limits. Generate [TypeScript types](../desktop/protocol/message.d.ts) with `node protocol/types.mjs` from desktop. The test checks drift. [Shared examples](../desktop/protocol/fixtures.json) cover every message family. Only the two pipe endpoints decode raw frames.

All envelopes require `version`, `kind`, `sessionId`, `id`, `name` and `payload`. Replies carry `requestId` and echo applicable `turnId`. Turn records require the designated UUID. Events start at sequence 1 and include UTC seconds in `YYYY-MM-DDTHH:mm:ssZ` form. Chunk indices start at zero. Submit text is limited to 16,384 UTF-8 bytes. A final result is limited to 131,072 bytes.

| Coverage | Behavior |
| --- | --- |
| `submit`, `turn.cancel` | Single active turn, busy rejection, stale target refusal. The production host sends only a fixed local date probe in smoke mode. No page-controlled prompt. |
| `snapshot`, `shutdown` | Control reads continue during warm-up and work. A refresh invalidates waiting review. Shutdown closes ingress and requests stop. |
| `approval.page`, `approval.decide` | Read-only review paging and trusted negative decisions for matching requests. Positive wire decisions return unsupported. No production protected operations enabled. |
| `capture.start`, `capture.stop`, `speech.stop`, `settings.read`, `settings.validate`, `settings.apply`, `model.change`, `history.period` | Validated reserved shapes and unsupported replies. The settings subset is intentionally small. No persistence, model swap, audio or history query. |
| `accepted`, `rejected`, `phase.changed`, `reply.final`, `turn.ended` | Correlation, stable codes, observed stages and the existing formatted AgentResponse with status, result and needs_followup. Completed, failed, cancelled and unknown are distinct. |
| `runtime.snapshot`, `runtime.fault` | Current capabilities, phase, active UUID, optional latest visible result, sequence, next chunk, fixed capability revision and latest terminal identity. Safe worker fault category or host-side invalidation on loss. No transcript, raw tools, reasoning or prompts. |
| `approval.required`, `reply.delta` | Synthetic approval and provisional chunk coverage. Live streaming and the 50 ms batching policy belong to milestone 08. |
| `settings.snapshot`, `settings.applied`, `history.period`, `metrics.sample`, `audio.level` | Validated fixtures only. No invented live measurements or settings. |

### Approval and dispatch

The worker copies the owned endpoint context into work threads. The synchronous review callback leaves the sequential research call stack and prior tool results intact. The control thread only signals the waiting work. It never calls the provider or executes a permit. The core retains its frozen operation, authorization identity, permission and configuration hashes, original monotonic 120 s deadline and one-use claim. An opaque additional revision is unique to one immutable preview. Pages are contiguous slices of the validated preview, at most 128 pages of 4,096 Unicode characters each. Skipped, stale or expired requests fail. Partial presentation cannot approve. The tests resolve an in-process wait from a controlled fixture. No flag, environment variable, renderer command or protocol field enables positive wire approval.

For milestone 09, the host must keep the approval in native state and present backend-verified target, arguments, changes, diff, destination and disclosures in a dedicated native review surface. Verify full presentation across all pages and require an explicit native action before transmitting a matching decision. Refresh, loss of session, stop, expiry or new revision must destroy review state. Python must still revalidate the original operation and claim its permit. User-launched programs need the separately reviewed native launch path outside the job. Do not enable these operations through the current worker.

## Interruption and recovery

The reader serializes state under a condition. The main worker thread drains output outside that lock. Warm-up and listener monitoring have their own task. A single work thread owns the synchronous orchestrator, including research and local review waits. A busy request is refused immediately. The worker remembers 1,024 recent mutating IDs and 1,024 accepted turn IDs. There is no durable replay queue.

The bounded worker queue holds 64 records. At depth 40 new telemetry is shed before sequencing and adjacent visible deltas may merge within their byte bound. Provisional traffic stops at 48, reserving space for controls and terminal output. Unsafe saturation faults the connection. Rust bounds incoming records at 32, pending requests and outgoing controls at eight each. Status reads coalesce. Old sequences are ignored, wrong turns fail closed and a gap suspends incremental updates until a new authoritative snapshot. Snapshots carry the last terminal outcome even when recovering past the terminal event. Refresh clears the renderer projection before requesting state. No resume token can restore a permit.

Stop targets only the active UUID. The cancellation signal reaches the Windows request wait, which checks every 50 ms and closes its dedicated client on unwind. Checkpoints cover further model calls, tool dispatch, guarded transport and bookkeeping. A locked commit claim immediately before successful chat bookkeeping makes a later stop stale. A stop that wins this race cannot append the exchange or store memory. The authorization journal remains responsible for reporting already attempted effects. Confirmed results and partial execution retain their meaning. Uncertain dispatch yields unknown. A connected accepted turn ends exactly once. After loss the host invalidates the session and conservatively reports unknown for an active operation. The recovery path is manual restart with a new key and session.

Preparation and warm-up have separate 90 s budgets. Authentication is bounded to 10 s. Native probes run every two seconds. Three missed intervals mark degradation and allow a final probe before fault at eight seconds. A graceful close allows 500 ms for the control shutdown, up to 500 ms for forced worker exit, 4.9 s for the separate unload helper and up to two seconds for job drain. These are wait budgets. Windows scheduling, process creation, storage and OS calls can add time. Forced host death relies on the non-inherited kill-on-close job. No process is selected for termination by image name.

**M05-01.** The native Rust test with inherited handles and an inert model measured 0.431 ms to acknowledge cancellation and 0.528 ms to receive the terminal event in one final run. The Python transport fixture measured the following sample times using barriers, numeric loopback resolution and actual Windows TCP sockets. Times exclude the deliberate hold. These are observations, not percentiles.

| Test boundary | Cancel and snapshot, ms | Release to terminal, ms | Request bytes sent |
| --- | ---: | ---: | --- |
| Resolver return | 0.214 | 0.332 | None |
| Connection established | 0.552 | 0.661 | One claimed request |
| Response read | 0.373 | 0.583 | One claimed request |
| Transport close | 0.280 | 0.230 | One claimed request |

All four reported unknown after the dispatch claim, with no follow-up review or send. The test substitutes the final transport and gates the boundary around native operations. It does not establish the delay of a live DNS lookup, connect, SDK call, read or close stuck inside the OS. Closing a client cannot recall bytes or guarantee immediate return from those calls. Do not infer physical audio or user-visible streaming latency from these numbers.

## Privacy and isolation

**D2.** The only custom renderer invocation is `runtime_snapshot`. Rust checks the main label, exact packaged Windows URL, closed versioned request and supplied session. A version-only read discovers the current session. The return projection contains lifecycle state, optional opaque IDs, degradation and last outcome. Even a valid worker final or approval is withheld. UI Automation observed the packaged ready status. The fixture checks for diagnostic canaries. Generated capabilities were empty. Navigation is limited to the bundled main document and, for debug development only, the existing Vite root. Privileged status still requires the packaged URL. New windows are denied. CSP, TLS, sandbox and browser security services remain intact.

The [earlier attributed WebView2 HTTPS](desktop-network.md) remains unexplained. The new status path reveals availability and session timing. This review does not establish the content of browser-process traffic. No new network trace was taken. The existing development exception stays limited to nonsensitive content. **An explicit privacy decision with renewed traffic evidence is required before any real conversation, memory, sensitive preview or file excerpt reaches WebView2**, and the milestone 16 review remains due.

**D4.** Passed on the hardened Windows release. A real alternate local account could neither open the primary ownership objects nor obtain dangerous process or thread rights. A separate foreground-lock fixture verified denial handling with an intact owner. See the [different-account follow-up](#different-account-follow-up) for the mask correction, startup handoff, scope and exact release.

**Other inherited items.** D3 stays limited to one interactive session. D1 and D5 keep their distribution and integrated hardware gates. M03-02 through M03-05 retain the sign-out, real runner failure, listener check-to-connect and dual-GPU-residency limitations. The desktop controller constructs a restricted ephemeral settings instance. It keeps the local model and token budgets, omits the persona and turns off profile, memory, activity, automation, coding and external providers. This avoids exposing M04-01 and M05-02 filesystem races and M04-02 opaque credential classification through IPC. The CLI retains its configured behavior. All original deadlines and pending decisions remain in the [backlog](engineering-backlog.md).

## Implementation inventory

| Files | Purpose |
| --- | --- |
| `desktop/protocol/{v1.json,fixtures.json,__init__.py,types.mjs,message.d.ts,test.mjs}` | Closed field table, common examples, Python validation and framing, generated discriminated union and compatibility runner. |
| `desktop/worker/{auth,runtime}.py`, `nova/owned_worker.py` | Handle adoption, HMAC exchange, isolated control, initialization, health, event sequencing, bounded writer and shutdown. |
| `nova/{session,turn,__main__,authorization,chat,local_history,ollama}.py`, `agents/web/agent.py` | Shared controller, explicit origins, immutable preview pages, cancellation, guarded execution outcomes, history commit and model/tool checks. The existing outbound request callback and orchestration contract remain in place. |
| `desktop/src-tauri/src/{main,bridge,protocol,service_windows,instance_windows}.rs` | Packaged window restrictions, filtered status command, supervisor, frames, job allowlist, native control and identity tests. |
| `desktop/src-tauri/{Cargo.toml,Cargo.lock,tauri.conf.json}` | Pin HMAC and use already locked UUID, randomness, JSON and time crates. Add Windows pipe bindings and build the window with navigation protections. |
| `desktop/{package.json,package-lock.json,tsconfig.json,src/main.tsx,src/protocol.ts,scripts/setup.ps1}` | Pin official Tauri JS API, validate status and wire fixtures, poll status only and exclude generated Python bytecode caches from launcher fingerprints. |
| `tests/{test_worker_protocol.py,windows_owned_service.py,windows_desktop_instance.ps1}`, `tests/fixtures/{worker_pipe,owned_ollama_stub}.py` | Test-only inert model, simulated providers, direct native control, interruption, child failure, visibility, canaries and real Windows activation denial. Failure injection modifies disposable copies only. |
| `docs/{desktop-worker-protocol,engineering-backlog}.md` | Verification, integration boundaries and open obligations. |

## Verification record

Windows Python 3.12.10 in the existing isolated desktop environment. The process observer uses the installed system Python and psutil. `NOVA_PYTHON_EXE` selects the isolated interpreter for host children. Node 24.21, stable Rust MSVC, WebView2 159.0.4402.78. The prepared release SHA-256 was `ff2d7305fb7ecef5a87c34cfffc42edb62642282077fe9b16fa5ce2e6944d76e`.

```powershell
$env:PYTHONPATH = (Resolve-Path tests/offline).Path
$env:HF_HUB_OFFLINE = '1'
$env:ANONYMIZED_TELEMETRY = 'false'
& $env:NOVA_PYTHON_EXE -m pytest -q --tb=short -p no:cacheprovider
& $env:NOVA_PYTHON_EXE -m pytest -q -s tests/test_worker_protocol.py
@('/date','/web synthetic topic','/exit') | & $env:NOVA_PYTHON_EXE -m nova --text --config config/config.example.yaml
ruff check --select E9,F63,F7,F82 nova agents tests desktop/worker desktop/protocol
& $env:NOVA_PYTHON_EXE -m compileall -q nova agents desktop/worker desktop/protocol tests
git diff --check
Push-Location desktop
npm.cmd test
npm.cmd run build
Push-Location src-tauri
cargo fmt --check
cargo check --locked
cargo test --locked -- --nocapture
Pop-Location
Pop-Location
.\setup.bat -Prepare
.\setup.bat
python tests/windows_owned_service.py fixture-protocol fixture-bad-mac fixture-broken fixture-bootstrap-close fixture-bootstrap-kill fixture-timeout fixture-stall fixture-startup fixture-warm fixture-collision fixture-worker fixture-duplicate fixture-session-end
python tests/windows_owned_service.py concurrent
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tests/windows_desktop_instance.ps1 -Exe desktop/src-tauri/target/release/nova-desktop.exe -DenialOnly
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tests/windows_desktop_instance.ps1 -Exe desktop/src-tauri/target/release/nova-desktop.exe
```

Run host scenarios separately, closing each launched primary between commands. Launcher and ownership-only checks used a deliberately missing model source. Real model checks used the installed source. Preparation ran npm ci and Tauri release build with locked Cargo dependencies and no installer. An initial source fingerprint mismatch followed Tauri normalization of the Cargo manifest. Preparation correctly refused that cache. The next preparation built and stamped the release. After retaining a process handle for exit-code observation, both prepared and ordinary cached launch checks exited 0. Early foreground test teardown timed out because a zero window handle was treated as truthy. Explicit handle comparison and pumping fixture window messages resolved the harness issue.

### Native evidence

The pre-remediation executable passed 13 lifecycle scenarios. The targeted release reruns are recorded below. The stub used a disposable store and loopback server under the real Windows job. The probe traversed the Rust host and Python worker, completed a synthetic turn and exposed readiness through the actual packaged window. The test observed no secret canary in the checked diagnostics or accessible UI. Wrong MAC, pipe break, bootstrap close and forced kill, handshake stall, heartbeat stall, early server exit, warm HTTP failure, collision, worker death, duplicate launch and synthetic session end all left no tracked owned survivors or listeners. The foreign listener received no connection. A dead server cannot confirm unload. Hard host death relies on Windows job cleanup. The allowlist test separately passed one inheritable pipe and confirmed a second inheritable pipe was unavailable to the child.

The real independent-service check used Ollama 0.40.8, Gemma 2 2B with 8,192 context tokens and 2,074,429,358 bytes GPU-resident. Synthetic local chat and a 384-dimensional embedding succeeded. The default service stayed alive with unchanged empty resident inventory. The owned service unloaded, the job was empty and no observed descendants survived. Direct requests with browser Origin headers to the verified owned port returned 403 on OPTIONS and POST for `https://untrusted.invalid`, `http://tauri.localhost` and `null`. This is HTTP origin-policy evidence for those cases. The selected random port does not authenticate local clients.

The single-instance suite passed same-session focus, path with spaces, differing build refusal, startup and established-owner crash recovery, five simultaneous starts with one primary, protected-object checks, stale PID rejection and subsequent recovery. Missing local ownership was simulated. The separate denial run observed primary PID 24308 and duplicate PID 22212.


## Acceptance matrix

**Handoff follow-up.** The owner approved removal of `JARVIS\Nova`. Its SID was verified before removal. Subsequent checks found no account, registered profile or loaded registry hive, and the primary account remained enabled with unchanged observed identity and membership. The offline Python regression passed 532 tests in 27.31 seconds with one optional PySocks warning. `setup.bat -Prepare` refreshed the cache and launched a ready host. Its graceful shutdown unloaded the model and emptied the job. The cached launcher initially failed a fixture assertion because WebView2 exposed the visible status as three adjacent accessibility nodes. The fixture also removed the installed Ollama from its search path. The updated fixture resolves Ollama before narrowing PATH, checks the combined visible text and waits for worker readiness within a deadline. The release executable required no change.

| Gate | Result | Evidence |
| --- | --- | --- |
| Approved baseline, CLI and security regressions | PASS | Offline baseline 493 passed in 32.59 s. Final 532 passed in 26.54 s including 39 worker cases. Both runs had the existing optional PySocks warning. CLI date, disabled web and exit succeeded. |
| Cross-language agreement and strict framing | PASS | 28 valid and 22 invalid shared records in each language. Partial I/O, oversized length, truncation, UTF-8, malformed JSON and duplicate keys tested at the pipe endpoints. |
| Reciprocal authentication and handle isolation | PASS | Real supervised pipes, positive handshake, wrong MAC, timeout, broken pipe and unrelated handle test. Synthetic role, replay, version, wrong key and session cases. |
| Single turn, cancellation, approval and recovery | PASS | Synchronized tests cover concurrent submissions, stale IDs, complete paging, revoke on refresh, disconnect, expiry checks in authorization, decision races and no commit after stop. Confirmed and uncertain synthetic effects reconciled separately. |
| No duplicate protected sends | PASS | Installed Gemini and Tavily SDKs against fake provider responses paused for three separate reviews and dispatched exactly three requests. Existing guards retained with denial and disabled-permission tests. |
| Event loss and backpressure | PASS | Synthetic saturation and coalescing tests, terminal retention or explicit fault, sequence gap recovery, stale turn and chunk checks. |
| Windows lifecycle and cleanup | PASS | All 13 release scenarios, real dedicated Ollama and concurrent independent service. Final inspection showed no NOVA desktop or Ollama processes and no listeners on observed test ports. |
| Trusted Tauri surface and D2 checkpoint | PASS | Source and generated capabilities review, request/origin tests, actual WebView2 ready indicator, canary checks, six origin-policy refusals. Status-only scope. |
| D4 foreground denial | PASS | Real Windows foreground denial, explanatory duplicate dialog and intact primary. |
| D4 different Windows account | PASS | Real standard-user token, distinct user SIDs, same logon SID, protected mutex and mapping, independent names and intact owner. |
| M06-01 process and thread access | PASS | Direct release handoff and 312 denied opens across six processes and twelve sampled threads. All tested duplication, memory, creation, control and security-change rights denied. |
| M05-01 live OS or SDK interruption timing | NOT TESTED | Gated loopback boundaries measured. Native resolver stalls and physically blocked SDK time remain open for review. |
| Locked build and launcher | PASS | 12 Rust tests after remediation, formatting, locked check, TypeScript, Vite, npm fixture test, release preparation, launcher, Python compilation, Ruff checks and Git whitespace checks. |
| Private WebView content, full sign-out, multiple sessions, physical audio and user-facing streaming | NOT TESTED | Existing privacy and deployment boundaries and later milestone gates apply. |

**Recommendation · APPROVE** for final handoff under the existing Windows scope. D4, M06-01 and M06-02 are closed. Keep D2 limited to nonsensitive content and review the remaining M05-01 timing limitations before advancing.

### Different-account follow-up

31 December 2026 on JARVIS. The original fixture launched the actual release (`ff2d7305…`) with synthetic service responses. The previous report inferred `PROCESS_DUP_HANDLE` from an exception that recorded only PID 26384. **The specific grant was not established.** A repeat owner-side inspection observed the same default permissions at launch and readiness. The old host, venv redirector, interpreter, console hosts and service stub had full access entries for the primary SID and SYSTEM plus logon-SID mask `0x121411`. Sampled threads had logon mask `0x121848`. The process mask does not contain `0x40`.

The [compiled probe](../tests/fixtures/D4Native.cs) ran under a genuine [secondary logon](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-createprocesswithlogonw) from a Windows credential prompt. Windows reported `JARVIS\Nova` enabled with only Users membership. The probe verified its SID and rejected administrator tokens. The primary user SID ended in `1001`, Nova's in `1003`. Both tokens had logon SID `S-1-5-5-0-5551232`. The probe received only the synthetic targets, account SIDs and a minimal environment. It had read/execute access to the temporary probe, with no permission changes to the repository or primary profile.

A sleeping control, PID 11768, had the same original ACL. Nova could open it for termination, memory read, full and limited query, descriptor read and synchronization. It could open the control thread for context read, query, resume, limited query, descriptor read and synchronization. Duplication, memory write and remote thread creation were denied. This reproduces dangerous access on the matching control. The historical process grant cannot be reconstructed exactly. The checks immediately closed granted handles, never inspected memory, duplicated IPC handles, modified state or retrieved secrets. There is no evidence of an IPC compromise.

**Production change.** An intermediate direct-launch check found three pre-existing loader threads with the old ACL. The [native startup path](desktop-single-instance-design.md#private-process-startup) now starts a fresh private host when incoming ACLs are wider. The bootstrapper exits before owning any service. Child process and initial-thread attributes are explicit and verified alongside job membership before resume. Authentication, authorization, one-use permits and listener ownership checks are unchanged.

**Verified release SHA-256** `7464ab5dbd716617b9b94fb19dc7e97e85ce3f7975406352de55ad558bbeedce`. The [D4 fixture](../tests/windows_d4.ps1) launched the executable normally. Bootstrap 13304 handed off to owner 24784. The authenticated worker was 18756, the venv launcher 14348, the service stub 19608 and console hosts 30536 and 26336. An earlier observer missed the handoff process's exit code. Retaining its Windows process handle fixed that observation. The complete rerun returned success.

| Native check | Result | Observation |
| --- | --- | --- |
| Mutex, mapping and namespace | PASS | Access denied on mutex open, mapping read and write, and creation against both occupied primary names. Nova created and reopened its own SID-scoped pair independently. |
| Six process targets | PASS | All 18 individual masks per PID denied with Windows error 5. Includes duplicate handle, memory read/write/operation, create thread/process, termination, suspension, quota, information changes, DACL and ownership changes. Limited query, descriptor read and synchronize were reported separately and also denied. |
| Twelve sampled threads | PASS | All 17 individual masks per thread denied, including context read/write, impersonation, token, resume, suspend and termination. A separate inspection checked every then-live thread descriptor in a direct-launch fixture. |
| IPC and preservation | PASS | Authenticated ready before probes. No access through process duplication or memory-read rights. No new stub requests, owner PID change or job membership change. Graceful exit 0, unload, empty job, port 58244 gone. The test made no attempt to copy an actual private handle. |
| Foreground and duplicate | PASS | Background trials timed out on Windows' focus denial. After explicitly establishing foreground, denial fixture PID 31200 explained the denial and primary 5656 survived. Normal duplicate activation also passed with unchanged service and no unrelated connections. |
| Release lifecycle | PASS | Seven targeted scenarios passed. Forced host death during authentication left zero survivors and no listener. Graceful bootstrap close, invalid MAC, broken pipe, worker death, protocol and duplicate checks completed cleanup. |
| Real local Ollama, separate smoke | PASS | Ollama 0.40.8 PID 15616, worker 2240, port 50673. Chat and 384-dimensional embedding passed. Six browser-origin checks returned 403. Unload and empty job verified with no surviving descendants. The alternate token was exercised against the real release and Python worker with a stub service, not the live model runner. |

The final inspection found no NOVA desktop, test probe, Ollama or matching fixture PIDs, public probe directories or listeners on the checked ports. Disposable primary-workspace test directories were removed. The Nova account was subsequently removed with the owner's approval. No registered profile or remaining profile data was found. No credentials were saved. No account settings or security policies changed.

#### Targeted reproduction

Run from the checkout with the existing isolated interpreter in `NOVA_PYTHON_EXE`. Native observation uses system Python with psutil and pywin32. Select the requested foreground fixture when necessary. The D4 prompt requires the existing standard local account on JARVIS. Only synthetic inputs are used.

```powershell
Push-Location desktop
npm.cmd run tauri -- build --no-bundle -- --locked --offline
Push-Location src-tauri
cargo fmt --check
cargo check --locked --offline
cargo test --locked --offline -- --nocapture
Pop-Location
Pop-Location
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tests/windows_d4.ps1 -Python $env:NOVA_PYTHON_EXE -BasePython (Get-Command python.exe).Source
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tests/windows_desktop_instance.ps1 -Exe desktop/src-tauri/target/release/nova-desktop.exe -DenialOnly -WaitForFocus
python tests/windows_owned_service.py fixture-protocol fixture-bootstrap-kill fixture-bootstrap-close fixture-bad-mac fixture-broken fixture-worker
python tests/windows_owned_service.py fixture-duplicate --wait-for-focus
python tests/windows_owned_service.py normal
$env:PYTHONPATH = (Resolve-Path tests/offline).Path
$env:HF_HUB_OFFLINE = '1'
$env:ANONYMIZED_TELEMETRY = 'false'
& $env:NOVA_PYTHON_EXE -m pytest -q --tb=short -p no:cacheprovider tests/test_worker_protocol.py tests/test_authorization.py tests/test_outbound.py tests/test_owned_endpoint.py tests/test_ollama.py
git diff --check
```

The locked release build, TypeScript, Vite, formatting and check passed. All 12 Rust tests passed. The native cancellation observation was 0.503 ms to acknowledgement and 0.655 ms to terminal. The five Python suites passed 157 tests with the existing optional PySocks warning. The restricted sandbox had prevented two same-user object checks and a listener-table assertion. Unchanged tests passed with ordinary native token visibility. These are targeted regressions. The earlier complete Python and lifecycle runs remain historical evidence.

### Cached launcher verification

On JARVIS, `python tests/windows_offline.py --rehearse` completed successfully with release SHA-256 `cd907ca0ba095a97af89bb2ec800d2b2976f37b904dfd3686c458c8dc04ceafa`. This was a connected launcher rehearsal. Windows UI Automation observed the visible heading, description and ready status before and after duplicate activation. The first cached launch produced a window owned by PID 2784, which matched the protected ownership mapping. The second cached launch restored and focused the original window, leaving the ownership record and service status intact. The worker remained PID 23712 and the Ollama listener remained PID 33596 on port 55679. The host exited with code 0. The model unloaded, the job was empty, all tracked processes exited and port 55679 had no listener. Production code and the prepared release cache stayed unchanged during this fixture correction. The previously completed 532-test offline run remains the Python regression evidence.
