# Milestone 08 · Text interaction and cancellation

`feat/nova-text-cancellation` is based on accepted Milestone 07 commit `418b80cc3ae48e7d0394032e5b79e54e77ee8760`. Milestone 07's native 200% acceptance and display restoration remain closed.

**Owner decision.** Milestone 08 is approved within its verified synthetic scope. D2 and M05-01 are accepted as restricted engineering backlog items and remain open. D2 is a release gate for private WebView2 conversations and sensitive renderer content. Keep that access restricted pending separate explicit owner approval. Revisit M05-01 during native integration and final performance verification. The measurements provide no guarantee of immediate interruption of blocking native or SDK operations.

## Implementation

The Event Horizon composer invokes `runtime_text` from the bundled main WebView. Rust verifies the exact origin, argument shape and session. It serializes mutations, assigns submit IDs and sends typed `submit`, `turn.cancel` or `approval.decide` records over the authenticated worker pipes. The renderer supplies the active turn ID for Stop and Deny. Rust resolves the approval identity and revision internally and fixes the decision to Deny. The worker and shared authorization layer enforce the final boundary.

The shared session scopes a text callback to ordinary `ChatSession` generation. Ollama's assistant `message.content` is the only source of provisional text. Classification, tool calls, reasoning fields and drafts use separate paths. The worker publishes the first chunk immediately and coalesces subsequent updates over a 40 ms interval. It caps provisional text at 128 KiB and individual deltas at 16 KiB UTF-8. Rust checks event sequence, active turn ID and chunk index. Recovery clears provisional text and review controls until a fresh snapshot supplies the current text and cursor. A refresh invalidates a pending review before projecting the new snapshot.

The reducer displays the latest turn. Submit preserves the previous response and draft until the worker accepts. The authoritative `reply.final` replaces provisional text and carries result status and follow-up. A generation limit produces a partial result without committing successful history. Validated source text from the existing response formatter remains inert. The renderer uses allowlisted text formatting and leaves raw HTML disabled. The static globe reflects worker phases.

Stop acknowledges the click immediately in the renderer. The worker checks the active turn, invalidates its pending review, closes the owned inference client and waits for its request thread to exit before publishing a terminal result. Accepted Stop discards provisional text and prevents a successful chat history commit. A terminal outcome distinguishes cancellation, partial completion, an already-executed operation and an unknown result after dispatch or disconnect. The host drains the failed job and attempts one fresh worker session after a ready worker disconnects. The synthetic verification window can request a fresh service after a startup fault. Recovery never replays a turn or restores execution authority.

## D2 privacy checkpoint

The [D2 network report](desktop-network.md) observed unidentified WebView2 browser-process HTTPS traffic in NOVA and in a minimal control. The payload and purpose remain unidentified. Two cached launches succeeded offline. That evidence establishes startup independence from the observed HTTPS connections. It does not characterize the connections or justify private renderer content.

- **Decision.** Keep private conversation restricted. A normal launch exposes the existing status projection. `--synthetic-text` is an explicit native process option for verification. The host accepts only the fixed [synthetic prompt list](../desktop/protocol/synthetic-prompts.json). Review mode remains a separate local UI fixture. Private renderer content requires the owner's explicit approval after reviewing the outstanding D2 evidence.
- **Data flow.** Synthetic verification projects current-turn provisional or final text, phase, opaque session and active-turn IDs, outcome and a review category. Approval revision, approval ID, raw preview, provider credentials, protocol authentication material and internal events stay outside the WebView. A synthetic protected operation exercises review without a renderer route to positive approval.
- **Network controls.** The code keeps the existing CSP, packaged origin check and denied new-window policy. It adds no renderer network capability. Model calls use the verified owned loopback service, with proxies, redirects and Ollama cloud disabled. Shared Python outbound authorization remains in force. This checkpoint reviewed the existing captures and current application paths. It collected no new WebView2 traffic trace.
- **Diagnostics.** The worker reports safe failures and clears provisional data at termination. The native fixture records timings, model identity and process outcomes. Test canaries cover credentials, reasoning and raw tool fields. The UI saves layout preferences only.

## Interruption measurements

The target is Stop feedback at or below 100 ms and local socket or generation stop p95 at or below 500 ms. Host and Python fixture values use monotonic clocks. A worker control acknowledgement confirms acceptance of the stop request. The operation and terminal columns are independent observations.

| Controlled Windows fixture | Worker ack, ms | Operation observation, ms | Terminal observed, ms |
| --- | ---: | ---: | ---: |
| Native authenticated pipe, interruptible fake model | 0.695 | Model wait released on Stop | 0.734 |
| Local Ollama-compatible HTTP read on a disposable loopback socket | 0.169 | Peer EOF 46.936 | 46.997 |
| DNS boundary, controlled loopback resolution | 0.242 | Gate exited 152.048 | 152.752 |
| Connect boundary, controlled loopback connection | 0.264 | Gate exited 162.625 | 164.564 |
| Response read, controlled peer | 0.335 | Gate exited 153.937 | 155.176 |
| Transport close, controlled adapter | 0.191 | Gate exited 154.231 | 154.627 |

The four outbound cases kept their boundary closed for approximately 150 ms after acknowledgement. Each finished with an unknown dispatched outcome and zero follow-up sends. DNS and connect gates reproduce the cancellation ordering at the adapter boundary. They do not bound a live resolver or connect call. An already-running native or SDK call may retain control until it returns or its own timeout elapses. M05-01 remains open for those live cases. Positive desktop approval remains disabled until Milestone 09, and the existing M04-01, M04-02 and M05-02 triggers remain in the [engineering backlog](engineering-backlog.md).

## Native Windows evidence

The final packaged release SHA-256 was `3f651aab1fad0cd3b98f6b24cee7cd53aac28ead89651806ab0c625758dcbefe`. The release used the owned Ollama 0.40.8 service and Gemma 2 2B digest `985918c0857f267b3eea901613a81096c546bd6db5ede6ad04c0cb55ceebd481`. Ollama reported 2,074,429,358 bytes of model VRAM placement.

The short synthetic answer became final after 804.03 ms. For multiline input, visible streaming appeared after 268.12 ms and the final result appeared after 2,467.91 ms. Keyboard End scrolled the expanded response independently at a 960 × 640 logical client and 120 DPI. A rejected synthetic credential canary preserved the previous final response. The native review automatically focused Deny and left Confirm disabled. Stop during review reached its terminal display in 211.44 ms. The second review was denied through the native control.

| Stop trial | UI feedback observed, ms | Owned TCP socket disappearance observed, ms | Terminal display observed, ms |
| --- | ---: | ---: | ---: |
| 1 | 56.51 | 102.14 | 160.26 |
| 2 | 52.46 | 101.65 | 98.69 |
| 3 | 54.48 | 101.74 | 207.43 |
| 4 | 53.69 | 102.04 | 98.23 |
| 5 | 52.45 | 102.04 | 152.25 |

The UI timings start immediately before mouse input and end when Windows UI Automation observes the changed state. TCP sampling runs every 100 ms. Socket disappearance is an upper-bound observation at that resolution, which can arrive after the terminal display sample. The worst observations across the five trials were 56.51 ms for feedback and 102.14 ms for the socket, within the 100 ms and 500 ms targets respectively. Five trials give an observed range, with limited evidence about production p95. The socket observation measures transport interruption. Ollama's internal compute termination was not instrumented. The separate authenticated pipe fixture measures the worker acknowledgement and terminal frame.

Terminating the active Python worker produced an unknown turn outcome. A fresh worker reached readiness in 6,665.55 ms and a new user submission completed. Normal close exited with model unload confirmed, zero surviving owned processes and zero owned listeners. The disposable missing-model fixture verified the native Retry control after restoring its manifest. The isolated worker replacement and inherited status-only smoke fixtures also passed.

The automated socket guard exercised offline application paths. This milestone did not disconnect the machine from the network or repeat the Milestone 02 attribution and offline launch investigation.

## Running the native verification

Use the Tauri build so the release includes the bundled assets. A plain Cargo release build leaves the app pointed at its development URL.

```powershell
cd desktop
npm.cmd run tauri -- build --no-bundle -- --locked --offline
cd ..
python tests/windows_text_cancellation.py <evidence-directory> --trials 5
```

Set `NOVA_PYTHON_EXE` to the Windows Python interpreter that has the NOVA dependencies. The native test launches the release in synthetic verification mode and uses the installed local model. Close other NOVA instances before running the test. The normal launch continues to use `setup.bat`.

## Changed files

| Files | Purpose |
| --- | --- |
| `desktop/protocol/v1.json`, `message.d.ts`, `synthetic-prompts.json` | Add optional snapshot recovery fields and terminal reason, regenerate types, and define the native verification prompts. |
| `desktop/src-tauri/src/bridge.rs`, `main.rs`, `instance_windows.rs`, `service_windows.rs` | Restrict renderer IPC, project authenticated replies, preserve the native launch option across private startup, and recover the owned service without replay. |
| `desktop/src/protocol.ts`, `runtime-status.ts`, `state.ts` | Validate versioned projections and reconcile real command results in the existing reducer. |
| `desktop/src/AppShell.tsx`, `Composer.tsx`, `LatestResponse.tsx`, `ApprovalReview.tsx`, `MissionControl.tsx`, `style.css` | Wire existing controls and render genuine runtime state. Preserve scrolling and composer visibility when a rejected submission adds an alert in a short window. |
| `desktop/worker/runtime.py`, `nova/owned_worker.py`, `nova/session.py`, `nova/turn.py`, `nova/chat.py`, `nova/ollama.py` | Publish only the visible ordinary chat stream, build authoritative snapshots, expose the protected synthetic fixture, and interrupt generation without successful history commit. |
| `desktop/tests/event-horizon.test.mjs`, `tests/fixtures/worker_pipe.py`, `tests/test_worker_protocol.py`, `tests/windows_owned_service.py`, `tests/windows_text_cancellation.py` | Verify frontend states, authenticated frames, whitelisted streaming, interruption, native interaction, Retry and lifecycle. |
| `docs/engineering-backlog.md`, `docs/desktop-text-cancellation.md` | Record D2 and M05-01 status, inherited approval restrictions, implementation and evidence. |

## Acceptance matrix

| Gate | Status | Evidence |
| --- | --- | --- |
| Typed submission and one active turn | Pass | Real packaged WebView to Rust to Python to owned Ollama. Rejected canary preserved the visible final answer. Native Submit disabled while active. Worker tests reject duplicate and stale IDs. |
| Ordered streaming and authoritative final | Pass | Native visible stream and final treatment. Worker and Rust tests validate sequence, indices and scope. Frontend tests cover final, partial, errors and inert formatting. |
| Stop, review and history | Pass | Correct-turn Stop through the actual window. Native Deny and cancellation of a pending review. Rust and Python confirm late output rejection, one terminal outcome and unchanged history after cancellation. |
| Uncertain effects and provider boundary | Pass | Controlled tests preserve dispatched or partial outcomes and record zero follow-up sends after cancellation. Existing outbound authorization and offline socket tests pass. |
| Failure and recovery | Pass | Real-worker crash during generation and fresh session. Native missing-model Retry with an isolated service fixture. Worker and UI tests cover failed generation and snapshot recovery. Renderer refresh invalidation is covered at the authenticated worker boundary. |
| Layout and interaction | Pass | Real keyboard submission and scrolling at 960 × 640 logical pixels and 125%. Edge regressions cover the default, compact and short layouts, drawers, focus mode, Stop and Deny. A Milestone 08 alert clipped an expanded-response layout at 960 × 518 in Edge. The focused CSS adjustment keeps the composer visible. Milestone 07 native scaling remains closed. |
| Normal shutdown and cleanup | Pass | The real owned model unloaded. The owned job and listener set were empty. Startup, worker replacement, Retry and status-only smoke fixtures completed. |
| CLI and relevant regression suites | Pass | 537 Python tests with the inherited optional PySocks warning, 14 Rust native tests, 14 Edge tests, 28 valid and 22 invalid shared protocol fixtures. |
| D2 private renderer decision | Restricted | Synthetic native mode verified. The default remains status-only. Private renderer content requires explicit owner approval. |
| M05-01 live platform interruption | Open | Measured local socket stop and deterministic outbound boundaries. Live DNS and blocking SDK/native calls retain their existing interruption limits. |

## Targeted closure after Milestone 08 acceptance

The accepted production source and packaged release `3f651aab…` were retained. This pass adds three Windows verification drivers and a disposable worker fixture. The fixture copies the existing worker, approves exactly one synthetic request internally for each trial, and substitutes the final transport with loopback I/O. It leaves the production renderer approval, session and transport paths unchanged.

### D2 renderer inventory and decision

| Surface | Fields and data that can reach the renderer |
| --- | --- |
| Normal native projection | `phase` and projection `revision`. Where applicable, opaque `sessionId`, opaque or null `activeTurn`, `outcome`, and `degraded`. There is no native prompt or answer in this mode. |
| Local Review mode | Bundled synthetic fixtures and any draft that a tester types locally. Fixture text never calls native text submission. An arbitrary draft typed into a test WebView is already renderer data, even before a submit is accepted or rejected. |
| Explicit `--synthetic-text` | Native status plus `synthetic`, `stage`, `canSubmit`, `canCancel`, `canRestart`, and a terminal `reason` where supplied. Submit sends the composer draft to the native host, where the fixed allowlist is enforced. Stop and Deny submit the current opaque turn ID. |
| Latest synthetic response | `provisional` is accumulated current-turn assistant text, limited to 128 KiB UTF-8. `visible` has `status`, `result`, and `needs_followup`. Errors and source text inside `result` appear as inert text. There is no separate native citation-object or history projection. Earlier successful synthetic chat can inform the answer in Python. Only the latest visible result is returned. |
| Synthetic operation review | `approval` is a category such as `automation`. The React target and consequences are fixed text. For live review the renderer receives no actual target, command, arguments, patch, consent preview, expiry, operation payload, approval ID, revision, or permit. Native Deny maps to the worker's current immutable review. |

IPC rejection codes map to fixed messages. Credentials, handshake material, hidden reasoning, raw tool results, unvalidated code and unreleased drafts have no renderer projection. Bundled assets and layout preferences are local. The explicit Copy control writes a final response to the Windows clipboard, whose optional history and sync behavior is a separate data path to consider before private use. The test did not change these settings. [Windows connected experiences](https://learn.microsoft.com/en-us/windows/privacy/essential-services-and-connected-experiences)

The release still uses an exact packaged main-window origin check, denied new windows and a CSP that limits connections to local IPC. No renderer networking permission was added. `WebResourceRequested` can enforce an application resource policy for matching WebView requests. Its documented scope does not provide a browser-process or OS egress guarantee. [Microsoft request interception](https://learn.microsoft.com/en-us/microsoft-edge/webview2/how-to/webresourcerequested?tabs=dotnet)

#### Process-scoped network observations

WebView2 Runtime `159.0.4402.78`, with new disposable user data folders and one deliberate same-profile reuse. Default capture NetLog was enabled via per-launch arguments. TCP snapshots were retained only for WebView2 descendants of the verified NOVA host. The proxy trial observed only the requested CONNECT host and refused the connection locally. No TLS interception, payload decryption, unrelated traffic collection, or security setting change took place. [WebView2 diagnostics flags](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/webview-features-flags) · [WebView2 process ownership](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/process-model)

| Run | Process and destination evidence | User-visible result |
| --- | --- | --- |
| Fresh direct | NOVA `12240` → browser `3748` → network utility `12000`. Two connections first sampled as `SYN_SENT` to `[2620:1ec:50::17]:443` at 405 and 2,049 ms. Default NetLog recorded two GETs for `config.edge.skype.com`. | Synthetic final after 557 ms. |
| Warm direct | Browser `22532` and network utility `15984`. No sampled globally routable TCP endpoint and no matching NetLog URL request in this window. | Synthetic final after 695 ms. After native Stop, a fresh local inference became final after 767 ms from its own submission. |
| Fresh rejecting proxy | Browser `30432`, network utility `3176`. The loopback proxy received and rejected two CONNECTs for `config.edge.skype.com`. NetLog also showed local `ipc.localhost` POST. No sampled global TCP endpoint in that WebView2 tree. | Synthetic final after 554 ms. |
| Three further warm runs | Browser PIDs `31888`, `30088` and `12548`. Each stayed up for at least 15 seconds after the turn. No sampled global TCP endpoint and no external NetLog URL request. One process sample raced a child exit. | All three synthetic final responses arrived in 556–606 ms. |

Microsoft identifies `config.edge.skype.com` as the Experimentation and Configuration Service for settings and feature rollouts. This attributes the configuration pattern. The archived browser-process destinations under `2603:1046:…` were a separate pattern from the configuration requests. Targeted reverse lookups returned no usable host names. The earlier sockets did not recur in the new disposable profiles. A short-lived connection, UDP traffic or a separate OS broker is outside this sampling assurance. A cross-process ETW session was not collected. The test token had neither administrative privileges nor Performance Log Users membership for the documented scoped-provider workflow. [Microsoft ECS](https://learn.microsoft.com/en-us/deployedge/edge-configuration-and-experiments) · [ETW scoped filters and privileges](https://learn.microsoft.com/en-us/windows/win32/api/evntrace/nf-evntrace-enabletraceex2)

#### Offline and containment assessment

Real synthetic conversation completed while the named external configuration requests failed. The model path uses verified local pipes and a loopback-only Ollama service with the model already cached. The prior D2 review verified physical offline startup. A rejecting HTTP proxy is a diagnostic, with scope limited to requests that use it. It cannot establish a fully disconnected conversational run or block every runtime capability. One of the host's two physical adapters was up during this pass and no Windows Sandbox launcher was available to the test session. A fully disconnected conversation run remains unverified. [Microsoft proxy scope](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/webview-features-flags) · [Prior offline launch evidence](desktop-network.md#cached-launch-test)

Windows Firewall supports executable and managed application-tag rules. A rule for NOVA alone would omit separately identified runtime processes. A rule for the shared Evergreen executable would also affect other apps. An isolated, network-disabled Windows Sandbox or VM is the better test of full offline operation. An application deployment using OS egress restrictions would need to verify coverage of runtime processes and brokers separately, preserve security servicing, and avoid affecting other WebView2 hosts. [Windows Firewall rule scope](https://learn.microsoft.com/en-us/windows/security/operating-system-security/network-security/windows-firewall/rules) · [Windows Sandbox networking](https://learn.microsoft.com/en-us/windows/security/threat-protection/windows-sandbox/windows-sandbox-configure-using-wsb-file#networking)

**Recommendation.** Keep the existing development exception at status and synthetic content. The new evidence supports local functionality with ECS unreachable. It gives no assurance about payloads or OS/runtime disclosures when the WebView holds private data. Before expanding, obtain scoped provider attribution or a verified isolation boundary, exercise the same conversation path with the network unavailable, and review clipboard and diagnostic handling. Microsoft documents both required and optional runtime data pathways. Private access remains disabled pending the owner's explicit decision. [WebView2 data and privacy](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/data-privacy)

### M05-01 native interruption evidence

The packaged window sent Stop through the actual Rust host and authenticated Windows pipes. Each row uses a fresh copied worker with the same authorization implementation. One fixture-only internal authorization permitted the synthetic request. The external provider was never reached. The DNS rows sent a DNS A query to an isolated Windows UDP peer. The connect rows verified a pending native TCP connect against a held one-entry backlog. The read rows blocked real HTTPX reads before headers or after headers during the body. The SDK row ran the installed Tavily SDK and its reviewed transport with synthetic data.

All values are milliseconds from the initiating click timestamp. UI feedback is the first UI Automation observation of disabled Stop. Worker acknowledgement is the successful response written to the authenticated pipe. Operation exit records completion of the Winsock wait and socket close, return from the HTTP read, or return from the SDK. Terminal frame and terminal UI observations are separate. The latter includes the observation cadence.

| Fixture | UI feedback | Worker ack | Operation exit | Terminal frame | Terminal UI |
| --- | ---: | ---: | ---: | ---: | ---: |
| DNS, Windows UDP receive deadline | 60.104 | 53.139 | 753.564 | 967.294 | 1,063.929 |
| DNS, cooperative socket close | 52.116 | 30.952 | 31.049 | 246.003 | 374.118 |
| TCP connect, Windows wait deadline | 49.963 | 49.336 | 781.103 | 783.375 | 916.047 |
| TCP connect, cooperative socket close | 50.457 | 41.748 | 41.866 | 45.961 | 208.360 |
| HTTP response headers | 50.323 | 34.109 | 772.913 | 774.529 | 873.209 |
| HTTP response body | 53.008 | 10.017 | 789.271 | 790.716 | 904.263 |
| Tavily SDK blocked in transport | 48.707 | 47.264 | 796.340 | 797.648 | 898.777 |

The peer saw a single query or HTTP request in each DNS, read, or SDK trial. A pending connect sent no HTTP request. All seven returned exactly one `unknown/dispatched` result after a dispatch claim, with zero follow-up requests, pending reviews at finish or committed turns. A DNS datagram already received at the peer was unaffected by closing the local socket. The targeted regression suite also exercised a previously dispatched local effect and retained the completed or uncertain result. No fixture could approve a production operation. The five blocking trials with a fixture deadline used 800 ms waits. These waits demonstrate ordering and the real I/O gap. They do not represent production provider timeouts.

The seven fixture rows used a 960 × 640 logical client. One exploratory default-size connect trial observed disabled Stop at 126.842 ms, with the worker acknowledgement already written by 41.964 ms. The accessibility observation includes full-tree query latency and does not establish exactly when the UI updated. These single samples per case do not establish a p95.

The production resolver uses synchronous `getaddrinfo`. Attempts with a disposable custom loopback server returned `ERROR_INVALID_PARAMETER` for `DnsQueryEx` v3 and did not produce a pending system API query. Those attempts are excluded from the measured matrix. The DNS rows exercise a real Windows DNS wire transaction and socket wait. They do not verify native resolver or name-service-provider cancellation. Current HTTPX timeouts are 10 seconds for ordinary reviewed providers and 30 seconds for Gemini at individual transport operations. The existing elapsed checks run after control returns to Python. An immediate acknowledgement cannot bound an outstanding resolver, socket or SDK call. `GetAddrInfoExW` offers a cancellable async operation, but Microsoft notes that some underlying providers can continue. A prospective transport can use a dedicated per-request socket and one monotonic deadline across resolution, connect, and reads, then verify operation exit before publishing the terminal result. Preserve address filtering, peer and TLS validation, immutable authorization and no retries when evaluating that change. [Microsoft Winsock cancellation limits](https://learn.microsoft.com/en-us/windows/win32/api/ws2tcpip/nf-ws2tcpip-getaddrinfoexcancel)

### Local inference after Stop

A separate disposable Ollama 0.40.8 service ran the cached model with an explicit one-slot limit. The NOVA worker cancelled a visibly streaming long request. The service's scheduler logged that request context finished 5.943 ms after Stop, and the worker published its cancelled outcome at 5.991 ms. A new short request on the same runner reached its first delta in 74.378 ms and completed in 113.059 ms from its own submission. The runner had no replacement process and the model subsequently unloaded. In combination, the log and the next request demonstrate capacity was usable again in this run. They do not give the final GPU kernel timestamp or bound cancellation for other models or Ollama builds. The packaged warm WebView test separately completed a new inference after Stop. [Ollama runtime diagnostics](https://docs.ollama.com/troubleshooting) · [Ollama parallel request configuration](https://docs.ollama.com/faq)

### Targeted acceptance matrix

| Gate | Result |
| --- | --- |
| Milestone 08 synthetic scope | Approved by the owner. The targeted closure preserved the verified production code, packaging and policies. |
| D2 renderer inventory and identified ECS traffic | Pass for the audited scope and disposable runs. |
| D2 earlier browser-process HTTPS and private renderer approval | Open. No verified purpose or payload for the earlier pattern. Keep restricted. |
| Native DNS traffic, pending TCP connect, response headers and body, provider SDK wait | Pass for the controlled fixtures. No post-cancel sends or history commits. |
| Live platform resolver and production transport termination guarantee | Open. Cooperative prototypes demonstrate options without changing production behavior. |
| Local inference after Stop | Pass for the tested model and build. Same one-slot runner handled a fresh request. Exact compute termination was outside the instrumentation. |
| Targeted regressions and accepted baseline | 146 targeted Python tests passed with the inherited optional PySocks warning. Full collection remains 537 tests. The accepted suite result remains the baseline. |

The [engineering backlog](engineering-backlog.md) retains D2 and M05-01 with their remaining evidence requirements. Milestone 09 is outside this closure pass.

### Reproduction and evidence files

Run the Windows drivers from the repository root with the packaged release, cached model, and `NOVA_PYTHON_EXE` set to the installed worker environment. The drivers write to a new evidence directory. Do not use an existing WebView2 user profile.

```powershell
python tests/windows_d2_reassessment.py <evidence-directory>
python tests/windows_d2_reassessment.py <second-evidence-directory> --warm-recheck <evidence-directory>
python tests/windows_m05_interruption.py <third-evidence-directory>
python tests/windows_ollama_stop_evidence.py <fourth-evidence-directory>
```

`summary.json` contains per-run WebView2 process and destination evidence. `interruption-results.jsonl` and the per-case `*-worker-timestamps.jsonl` separate the native timing boundaries. `ollama-stop.json` records the isolated runner results. Default-capture NetLogs and disposable user data stay local outside source control.
