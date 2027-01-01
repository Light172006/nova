# Nova desktop · Windows implementation plan

**Checkpoint C · proposed for approval**  
Baseline [Light172006/nova at 8ed6c16](https://github.com/Light172006/nova/tree/8ed6c16) · single user · source launch via `setup.bat` · installer deferred

## 1. Decisions and release boundary

Checkpoints A and B approved **Event Horizon with Mission Control telemetry**, collapsible panels and focus mode. Use React, TypeScript and Vite. Show only the latest response. Keep all customization categories. Start a dedicated Ollama instance, preload the selected local model and reclaim Nova's resources on close. Require backend confirmation for real-world actions in desktop and CLI. Enable activity on first desktop setup, preserve explicit user choices, keep wake listening opt-in and retain existing memory and network choices.

**Engineering recommendation** — Tauri 2 hosts local assets in WebView2. A supervised Python worker owns one session and executes the same core workflows as the CLI. Prove Windows process cleanup, GPU headroom and approval enforcement before polishing the globe. Shell choice and numerical targets are proposals pending measurement.

The first release includes text, hold-to-talk, local speech, a pretrained wake phrase, read-only activity summaries, settings and existing workflows. Defer a trained “Hey Nova” model, additional globe engines, background tray operation, remote access and packaging. No transcript viewer. The latest answer may still quote recalled information when requested.

### Repository evidence and resolved gaps

The [README](../README.md) and [roadmap](roadmap.md) still describe evaluation work. Accept v0.1 as complete per checkpoint A. Keep unmeasured Windows behaviour as validation work. No UI PRD, desktop project, old orb or batch launcher exists at this revision.

| Existing boundary | Usable today | Planned change |
|---|---|---|
| [CLI](../nova/__main__.py), [orchestrator](../nova/orchestrator.py), [contracts](../nova/contracts.py) | Synchronous Orchestrator.respond, one pending slot, partial progress callback, typed AgentResponse | Extract shared session controller, input origin, explicit approvals, stop and state events. CLI retains its own presentation and exit commands |
| [Models](../nova/models.py), [Ollama](../nova/ollama.py) | Lazy adapters, local model checks, ordinary chat streams collected before return, structured calls for classification, recall and edits | Inject the owned endpoint into every request, add readiness, unload, cancellation and safe visible deltas |
| [Chat](../nova/chat.py), [memory](../agents/chat/memory.py) | Bounded live context, optional Chroma full-turn storage and all-minilm embeddings | Inject embedding client in place of global embed import. Keep recall private. Commit successful turns once |
| [Web](../agents/web/agent.py), [automation](../nova/automation.py), [coding](../nova/coding.py) | Validated citations, allowlists, selected previews and stale edit checks | Close immediate execution paths. Separate proposed effects from execution. Keep source and diff validation |
| [Local history](../nova/local_history.py), [journal](../nova/journal.py) | SQLite counts and retained event rows for automation, web, writing and coding. Profile is separate | Add typed period queries. Existing summary formats CLI text and runs rollup and pruning inside a write transaction |
| [VoiceIO](../nova/voice_io.py), [STT](../voice/stt.py), [TTS](../voice/tts.py) | CPU int8 Whisper, silence detection up to 15 s, Piper sentence playback | Replace terminal prints with typed outcomes, split capture from transcription, add explicit abort and wake detection |
| [Settings](../nova/settings.py), [example](../config/config.example.yaml) | Strict frozen Pydantic models, PyYAML read, process environment wins over dotenv | Add round-trip persistence and replace validated snapshots at safe boundaries. The integrated web path also uses keys despite the standalone-only comment in .env.example |

## 2. Experience and visual specification

### Design record

Each sketch shows the same functional regions. The right column places live activity above history.

| Direction | Wireframe, left to right | Palette and type | Motion and trade-off |
|---|---|---|---|
| **A · Event Horizon, selected** | Controls │ particle sphere over latest answer and input │ live metrics / periods | Midnight #080A0F, cyan #67E8F9, periwinkle #8B9CFF. Inter and Space Grotesk | Slowly circulating points make speech and listening distinct. Limit blending and glow |
| B · Mission Control | Instrument controls │ gridded sphere over console │ meters / ledger | Navy #080E16, signal cyan #22D3EE, mint #34D399. IBM Plex Sans and Mono | Scanning paths are inexpensive and legible. Dense labels compete with answers. Retain its compact telemetry |
| C · Aurora | Soft sidebar │ ribbon sphere over spacious answer │ rounded panels | Ink #100F19, lavender #C4B5FD, seafoam #99F6E4. Manrope | Flowing ribbons feel calm. Overlapping gradients cost more and obscure state changes |

### Selected layout

    ┌─ NOVA ─────────────────────── Local · Ready ────────────── Focus ─ □ × ┐
    │ Customize     │                                      │ Activity       │
    │ Appearance    │                · · ·                 │ Current stage  │
    │ Intelligence  │             ·  ╭───╮  ·              │ Model · device │
    │ Voice         │            ·  ( ∴ ✦ ∴ )  ·           │ VRAM · GPU     │
    │ Memory        │             ·  ╰───╯  ·              │ CPU · RAM      │
    │ Automation    │                · · ·                 │ TTFT · tok/s   │
    │ Permissions   │                Ready                 │ Mic · web      │
    │ Advanced      │                                      ├────────────────┤
    │               │         Latest response only         │ History        │
    │ Selected      │          [Copy] [Expand]             │ Day Week Month │
    │ controls      │                                      │ ‹ Date ›       │
    │               │  [ Ask Nova…        Hold mic   Send ] │ Outcome counts │
    └───────────────┴──────────────────────────────────────┴────────────────┘

Start at 1440 × 900 logical pixels within the work area. At full width reserve 260 px left and 300 px right. Centre the 320–460 px sphere above a reading column up to 680 px wide. Below 1200 px fold the left panel, below 1040 fold both into keyboard-accessible drawers. Target 960 × 640 minimum where the display allows. On smaller work areas prioritize input and approval, shrink the sphere to a status glyph and scroll the body. Never hide Deny. Persist independent panel choices and focus mode separately from automatic collapse.

Use #0E1118 panels, #171C26 raised surfaces, #F1F5F9 text and #94A3B8 secondary text. Use local Inter at 14–16 px for controls and 18–20 px for replies, Space Grotesk for the wordmark and IBM Plex Mono for aligned numbers. Use thin dividers, 8 px spacing increments and a single input surface. Provide system font fallbacks, visible keyboard focus, labelled icons, high contrast and reduced motion. Verify WCAG AA contrast for custom colours. Announce stage transitions and completed answers through accessible text without announcing every token.

### Primary flows

1. **Launch** shows real preflight stages. Missing model, invalid settings and unavailable audio each have a specific recovery path. Keep settings reachable before readiness.
2. **Text** uses Enter to submit and Shift+Enter for a newline. Clear the previous response only after acceptance. Show verified progress, stream eligible text, then replace provisional content with the authoritative result. Keep long text scrollable and expandable, with selectable code and citations. Never append a chat feed.
3. **Voice** uses press to capture and release to transcribe. Loss of focus cancels capture. Display a transient transcript before dispatch, clear it on the next turn and never use it as confirmation. A detected wake phrase opens one bounded recording. Show the mic state even in focus mode.
4. **Review** uses a dedicated surface above the composer. Show resolved targets, outbound data and destination, routine steps or the complete diff. Use explicit verbs such as “Confirm move”. Deny gets initial focus. Enter in the composer cannot approve. A draft requires separate research and copy-review stages. Approval only returns text for manual delivery.
5. **Activity** shows current operation, stage, active model, placement, device and model VRAM separately, GPU, CPU, RAM, time to first token and generation rate. Mark unavailable or stale metrics with a dash. Show only observed stages, never internal reasoning. Keep the panel empty of past replies.
6. **History** provides Day, Week and Month with date navigation, totals by outcome and paginated retained rows for that period. Older periods may have counts only. Use existing local calendar boundaries and UTC event times converted for display. No raw event lookup, edits, profile or chat endpoints in this panel. Distinguish disabled, empty, expired and failed reads. Move rollup and pruning to backend maintenance at startup, writes and date changes. Query a read-only snapshot and refresh after committed outcomes. Never send a history refresh through respond, which would consume pending approval.
7. **Close** always ends the desktop session, including during boot or confirmation. Minimize leaves Nova running and pauses drawing. Focus mode hides panels and retains status, stop, approval and microphone controls.

## 3. Globe and state machine

Build an original spherical point cloud from evenly spaced seeded points on a unit sphere. Use one WebGL2 canvas and one point draw with static buffers, depth shading, a faint rim and small shader displacements driven by time, stage and smoothed audio level. Start with 2,400 points and test 600–4,000. Avoid per-frame React updates, texture downloads, full-screen blur, postprocessing and permanent animation outside the canvas. Simulate arcs by lighting points near selected paths. No geographic textures or prior orb assets.

| Backend state | Globe and cap | Controls and transition |
|---|---|---|
| Booting | Points assemble at 15 fps | Show worker, service and model readiness. Ready leads to idle, failure to recovery |
| Idle | Cyan slow rotation at 12 fps | Accept input or wake. Reduce to stillness after inactivity on battery |
| Listening | Inward amplitude ripple at 30 fps | Show capture duration. Release or silence leads to transcription, Escape discards |
| Thinking | Violet longitudinal currents at 10–15 fps | Show transcription, routing, recall or generation. Stop available. Route to review, execution, speech or idle |
| Speaking | Outward waves from playback level at 30 fps | Stop aborts audio and retains completed text. Hold-to-talk stops playback before capture |
| Executing | Focused paths at 15 fps | Show actual operation and stop availability. Reconcile result before another action |
| Awaiting confirmation | Amber #FBBF24 rim settles to static | Confirm, deny or expire. Disable wake capture and suspend ordinary submission |
| Error | One coral #FB7185 disturbance then still | Explain failure. Retry safe reads, repair settings or dismiss. Never replay an uncertain action |
| Reloading | Contract and rebuild at 12 fps | Show unload and warm stages. Return to idle or restore prior model |
| Shutting down | Brief fade then zero frames | Reject new requests, release resources and close without waiting on animation |

Use one authoritative phase with a separate stage, mic permission, wake status and health flags. A follow-up question such as a city clarification returns to idle with a prompt. Only a backend approval event enters review. Ignore late events from earlier turns. Hover lights nearby points, drag rotates with damping, double-click toggles focus and wheel over the canvas adjusts size within safe limits. Provide keyboard equivalents and avoid intercepting page scroll outside the globe.

Observe container size and DPI changes, cap effective pixel ratio at 1.5 and backing size at 768². Use elapsed-time frame scheduling, discard missed frames and stop scheduling on native minimize or document hide. Restore from the latest snapshot. Animate no transitions under reduced motion. On pressure remove glow, lower resolution, reduce density, lower cadence, then use a static predesigned SVG sphere with labelled state. Context loss or absent WebGL selects SVG immediately. Retry graphics only on explicit request or a successful restore. Keep text and approval independent of rendering.

## 4. Desktop shell and ownership

| Shell | Python integration | Resource and operational trade-off |
|---|---|---|
| **Tauri 2 + WebView2** | Rust host supervises Python over private pipes. Narrow commands isolate the renderer | Uses installed WebView2. Good access to Windows process and capability controls. Adds Rust, MSVC and bridge maintenance. GPU composition still needs measurement |
| Electron | Node main process spawns Python. Sandboxed renderer uses an isolated preload bridge | Consistent bundled Chromium and strong tooling. Adds Node and bundled browser servicing, process memory and a larger installation. Hardware acceleration can still compete with inference |
| pywebview | Python exposes an allowlisted bridge using WebView2 on Windows | Fewest new toolchains. Sharing the Python process couples UI survival to native audio and model faults. A separate worker restores isolation but requires custom supervision and bridge hardening |

Select Tauri for explicit process ownership, a small command surface and recoverable Python faults. Both Windows webview options can incur similar GPU costs. Treat an empty-window hardware test as a release gate. If Rust setup is the blocker, evaluate pywebview with the same isolated worker and identical workload before changing shells.

### Source launch and process tree

- Future `setup.bat` resolves the repository independently of the working directory, checks Python 3.12, Node LTS, Rust stable MSVC, C++ Build Tools and Windows SDK, WebView2 Runtime, Ollama and installed model inventory. Report exact missing prerequisites and paths. Use a private virtual environment and locked dependencies. Offer explicit first-run preparation with download sizes and optional feature groups. Never silently install, pull models or change global services.
- Build local Vite assets and a release-mode Tauri executable without an installer. Cache against lockfile and source changes. Subsequent launches use cached outputs offline. No Vite server, Node process or build watcher survives normal launch. Keep a separate developer workflow. A per-user mutex focuses the existing window on duplicate launch.
- The native host owns the window and a Windows Job Object with kill-on-last-handle-close. Start Python and a dedicated Ollama server suspended, assign before resume, fail closed on assignment failure and prevent job handle inheritance. Restrict pipe inheritance to intended handles. Verify runner descendants stay in the job. WebView2 uses its own process management. Close the controller and verify the dedicated WebView profile releases resources.
- **Important separation** — programs deliberately opened by the user must survive Nova shutdown. Route only confirmed launches through a narrow native launch path outside the worker job, with resolved allowlisted targets and arguments validated by Python. No generic renderer shell command. Keep every Nova helper inside supervision. Test classic and packaged launches, including a forced host crash.
- Keep desktop-only endpoint and session identity out of YAML and dotenv. Launch Ollama with a child-only loopback host and candidate high port. Verify the listening PID belongs to the owned process tree before sending prompts. On collision retry a bounded number of times. Never attach to or kill the system service. Use existing local model files where supported. Do not run concurrent writes to the model store.
- Replace fixed 11434 references in chat, checks, structured calls, embeddings and diagnostics with one injected local client. Preserve the CLI default at 127.0.0.1:11434. Adapt the evaluation harness to explicitly target the test instance. Keep proxy bypass, redirect refusal and remote-model rejection. Separate processes can still load duplicate weights. Warn about a busy shared GPU and offer retry or a smaller installed model.

### Lifecycle and recovery

1. Show the shell immediately. Validate worker handshake, settings, permissions and optional assets. Start the owned service, poll version and installed inventory, verify the local model through show, issue a supported empty warm request with the intended context and explicit residency, then check the running model list and placement. Validate these operations against the installed Ollama version. Keep the default Gemma 2 2B. Load all-minilm on demand only when memory is enabled. Mark missing optional assets as degraded.
2. Start with a 10 s handshake limit and a 90 s warm limit, visible elapsed time and Cancel. Missing model offers selection or explicit preparation. No silent cloud fallback. Use one serial turn worker with a separate control reader so Stop and Close remain responsive. Marshal Windows COM work to an initialized thread. Audio callbacks only queue bounded data.
3. On model change validate availability first, invalidate approvals, finish or cancel the current turn, unload old weights before warming the candidate and verify placement. Keep prior settings until success. On failure unload the candidate and rewarm the previous model. If recovery fails stay in settings with Retry. Preserve bounded session context within the new budget.
4. Monitor pipe closure, native process handles and a control heartbeat every 2 s. After three missed heartbeats show degraded health and probe before termination. On worker crash discard approvals, disable input and offer a fresh session. One automatic restart is allowed only when idle with no pending effect. On service failure verify the old PID exited before replacement. A renderer refresh gets a new snapshot and invalidates pending approvals. Never replay a request. If execution may have started, report **outcome unknown** and require inspection before retry.
5. On close block ingress and invalidate approvals immediately. Stop wake capture, microphone and playback. Cancel safe work, reconcile in-flight effects, flush committed outcomes and close data stores. Request zero keep-alive unload for every resident model owned by this instance, including embeddings. Poll the running list, close pipes, terminate the dedicated server and await child exits. Start with an 8 s total grace window, then terminate the owned job, release WebView and exit. Cleanup also runs for startup failure and Windows session end. Never kill by executable name. A hard crash relies on job cleanup. Test VRAM return separately from PID exit.

## 5. Desktop protocol and trust boundary

Use local Tauri commands from the trusted main window to Rust. Rust owns both ends of the worker launch and passes only dedicated anonymous pipe handles to Python. Use length-prefixed UTF-8 JSON, a 1 MiB frame limit, bounded queues and a separate redacted diagnostics stream. Reserve control capacity for cancel, approval and shutdown. No desktop HTTP listener, open WebSocket, browser bearer token or command parsing from console output.

**Authentication** — validate window identity and packaged origin on every privileged invocation. Bind the worker to inherited handles, a fresh random per-launch secret delivered over the private bootstrap channel and a versioned reciprocal challenge using a standard library MAC. Reject mismatched handshakes and close on replay or invalid framing. Never place secrets in URLs, arguments, logs or renderer storage. Rust assigns the authenticated session and input origin. Windows processes running with equivalent user privileges remain a trust limitation.

### Version 1 message schema

| Record | Required fields and semantics |
|---|---|
| Common envelope | version integer, kind enum, sessionId UUID, id UUID, name allowlisted string, payload validated object. Replies carry requestId. Turn mutations carry turnId. Events add strictly increasing session sequence and UTC time |
| Command | submit carries text and mode, capture.start/stop carries captureId, turn.cancel carries target turn, approval.decide carries approvalId, revision and decision. Separate commands for snapshot, settings.read/validate/apply, model.change, history.period, speech.stop and shutdown |
| Accepted or rejected | requestId, accepted boolean, optional turnId, stable error code, safe message and retryability. Reject busy, stale revision, invalid origin, unsupported version, unknown fields and oversized input before dispatch |
| phase.changed | phase enum from section 3, observed stage, canCancel, optional progress only when measured |
| reply.delta | turnId, chunk index and visible text. Ordered and provisional. Batch up to 50 ms and coalesce under pressure |
| reply.final | turnId and the unchanged AgentResponse with status success/partial/error, result and needs_followup boolean. Preserve typed agent results inside core and formatted orchestrator text at its current boundary. Optional validated source metadata travels alongside |
| approval.required | Opaque approvalId, turnId, action category, trusted preview fields, revision, expiry and allowed choices. Backend retains the immutable executable operation |
| turn.ended | Exactly one terminal outcome per accepted turn while connected. Completed, failed, cancelled or unknown, with optional safe reason. A cancelled partial stream is never committed as a completed answer |
| settings.snapshot / applied | Revision, redacted values, effective source labels, changed paths, validation issues and pending model change. No raw secrets |
| history.period | Tier day/week/month, local anchor, bounded page and size. Return boundaries, totals, grouped counts, retained timestamp/action/outcome rows, coverage and next page |
| metrics.sample / audio.level | Timestamped optional measurements with units, sample age and placement. Only a normalized audio envelope crosses the bridge |
| runtime.snapshot / fault | Current phase, capabilities, active turn, current visible response, revision, last sequence and recoverable error. No transcript collection or hidden prompts |

Reject duplicate mutating IDs using a bounded session cache. Keep a single accepted turn, disable queuing of side effects and ignore old-session events. On sequence gaps request a snapshot. Drop stale telemetry before dropping text and never drop a terminal event. Keep previews within frame limits through bounded, read-only paging tied to the same immutable approval. Require review of the complete diff before approval.

**Streaming and stop.** Stream only the ordinary visible answer from LocalChat. Keep classifier, source selection, tool output, draft generation and proposed edits private until validated. Exclude reasoning fields. Advance conversation history only after successful completion under the existing ChatSession rules. Stop sets a turn cancellation signal, closes its dedicated HTTP client, interrupts recording or Piper output and discards uncommitted chunks. Check cancellation before every tool and persistence boundary. A dispatched OS action or transmitted query cannot be recalled. Report confirmed results, partial routine outcomes or uncertainty. Never label an irreversible operation cancelled solely because the window stopped waiting.

### Backend approval rules

- Split preparation, authorization and execution in shared Python. Route explicit /web, standalone interactive research, natural language, routines, app and folder launches, audio changes, close, move, shutdown, coding edits and profile writes through the same guard. Keep local reads such as battery, disk and clock immediate. Remove or restrict lower-level entry points that can bypass the guard. Existing opt-in conversation writes, activity logging and internal lifecycle work follow their configured policy.
- Display the exact target, arguments, changed values or outbound data, provider and purpose. For a routine approve the resolved ordered list once, revalidate each step and stop on changed targets. For web research authorize only the reviewed request and disclosed destinations. Pause for additional approval before sending newly generated queries, new URLs or additional content outside that scope, including repair calls. Keep both web permissions and existing tool limits. This may require interruptible tool middleware and is a high-complexity milestone.
- Bind approval to session, turn, single-use random ID, operation snapshot, relevant permissions, settings revision and a proposed 120 s monotonic deadline. Consume atomically before dispatch. Recheck target identity, file snapshot, allowlists and permissions. Expiry, denial, changed input, recording, disconnect, reload or close revoke approval. Never carry a previous authorization across attempts.
- Desktop confirmation requires a deliberate trusted review action. Use native host confirmation for final authority over OS effects and disclosures, rendering verified details from Python. The backend checks the authenticated decision independently. CLI accepts typed confirmation associated with its current preview. Reject spoken approvals, desktop free-text /confirm and approval-like model output. Explicit settings Save confirms its reviewed local changes. Sensitive permission grants, credential changes and destructive retention changes require dedicated review.
- Serve only bundled assets. Use restrictive content security policy with local assets and required IPC only, no remote scripts, frames, arbitrary navigation, shell plugins or remote images. Render untrusted text as escaped content. Support formatting through an allowlisted syntax tree with raw HTML disabled. Reject unsafe link schemes. External links need reviewed destination and confirmed system-browser opening. Never convert response text, citations or tool output into commands.
- Ollama's loopback endpoint is a separate trust boundary. A random port does not authenticate local clients. Disable unnecessary origins and remote features where supported, verify browser-origin rejection and keep the renderer unable to contact it directly. Preserve the trusted single-user-machine assumption. Block release if an arbitrary webpage can operate Nova. Do not claim isolation from malicious same-user software.

## 6. Settings, secrets and voice

### Schema and application rules

Use the existing strict Pydantic Settings as the authority. Publish a redacted schema with ranges, defaults, descriptions and application timing. Add typed optional sections with backward-compatible defaults. Keep the CLI usable with the current YAML. Distinguish absent fields from explicit false before applying first-run defaults.

| Category | Fields and validation | Application |
|---|---|---|
| Appearance | Proposed desktop section with theme enum, six-digit accent and globe colours, 600–4,000 points, speed and motion 0–100%, globe scale 70–130%, text scale 90–150%, reduced motion, panels and focus | Preview live, revert on discard. Resource and accessibility caps override decoration |
| Intelligence | Installed local_model, gemini_model pattern and provider availability. Preserve max_new_tokens 1–2048, context_tokens 512–131072 and greater than reply limit + 160, coding_max_new_tokens 1–8192. Warn on effective coding cap and memory pressure | Model identity changes alone enter reloading. Hosted model change replaces the hosted client. Token budgets and bounded personality preferences apply next turn. Context changes may cause Ollama to reallocate on the next request |
| Personality | Proposed tone and brevity presets plus bounded plain text. Keep system policy separate. Rebuild the persona portion only | Next turn, no session reset |
| Voice | Proposed enabled flags, installed Piper voice, supported rate 0.75–1.5, available device IDs with default fallback, collision-checked shortcut, wake model and sensitivity within engine range | Live at the next audio boundary. Swap affected adapters only. Voice model selection loads that voice on demand |
| Memory | memory_enabled, memory_top_k 1–20, memory_max_distance 0–2, profile_enabled | Swap store access at a turn boundary, invalidate recall caches and stop future writes immediately on revocation. Disabling storage does not delete it |
| Activity | activity_enabled, activity_retention_days 1–3650, activity_summary_months 1–120 | First desktop setup defaults on unless explicitly disabled. Display the choice. Confirm irreversible pruning before a shorter retention takes effect |
| Automation and coding | Existing nested app schema, one executable or app ID, valid arguments, unique aliases, absolute existing folders, resolved routine references, coding_workspace or null. Validate Windows paths and links | Rebuild allowlists and workspace editor live. Invalidate previews on change |
| Permissions | allow_cloud and allow_web independently, automation.enabled, microphone consent and wake opt-in | Revocation immediate, cancel pending work and forbid future sends. Disclose already dispatched operations |
| Environment | GEMINI_API_KEY, TAVILY_API_KEY and optional NOVA_TIMEZONE from the web time tool. Validate single-line values, known time zone and source precedence | Replace credential providers and cached clients at the next safe boundary. Never require an app restart |

Only model switches use a user-visible reload. A live setting may replace an adapter without restarting the desktop. Show effective versus saved values and explain deferred application. Keep UI-only fields out of inference prompts. Prevent the advanced editor from overriding endpoint ownership, approval policy, executable launch configuration of the host or security controls.

### Editing and persistence

1. Open only repository config/config.yaml and .env via canonical backend paths. Reject links, junction escapes and arbitrary paths. Provide structured controls plus a YAML text editor and a masked dotenv line editor. Preserve unknown dotenv entries and comments without sending unrecognized values to the renderer. Secret controls support replace or explicit clear. Show presence and source, never existing plaintext.
2. Prefer real process environment over file values. Capture inherited values before dotenv loading and use an explicit runtime resolver for updates. Repeated load_dotenv calls leave old values in the process. Refactor direct provider environment reads to use the resolver. Warn when an inherited value shadows a file edit. Disable interpolation for secrets and reject duplicate keys, embedded newlines and unsafe YAML tags.
3. Parse YAML with a restricted round-trip ruamel.yaml loader and verify equivalent effective values through the production validation path. Preserve comments, quoting, order, encoding and line endings. Retain legacy allow_downloads and old Gemma-name compatibility without rewriting unrelated fields. Limit depth, aliases and file size. Reject malformed drafts with safe line and field errors. Preserve the last working snapshot.
4. Validate a complete candidate and prepare affected components before committing. Serialize writes, compare the file revision against the opened version and show a redacted conflict diff on external changes. Lock save against concurrent CLI writers. Use a same-directory temporary file with restricted Windows ACLs, flush and sync, retain a protected last-good backup and atomically replace each file. Verify by reopening. On failure restore and report which revision is active.
5. Two files cannot be replaced atomically as a pair. For a combined save use a private transaction marker with revisions and completion stage, rollback both on failure and recover interrupted commits before loading settings. Never put content in the marker. Keep backup and temporary names under ignored private paths or explicit ignore patterns. Verify Git exclusions for .env, private YAML and every backup, temporary and recovery file before rollout. Never stage secrets.
6. Keep raw credentials out of renderer state beyond transient replacement entry, diagnostics, process arguments, history, telemetry, exception details, crash reports and clipboard helpers. Do not expose dotenv to Vite or unrelated children. Protect settings, backups and credentials from coding previews, file moves and model context even when the configured workspace includes Nova. Test with synthetic canaries.

### Audio pipeline

One backend audio owner arbitrates wake listening, push-to-talk and playback. Start with an in-window hold button and configurable focused shortcut. Ignore auto-repeat and typing conflicts. On release submit buffered mono 16 kHz audio to CPU Whisper. Keep the current 15 s safety cap with visible countdown. On device failure return a typed warning and leave text enabled. Play completed answers through Piper, suppress URLs and summarize long review prompts. Do not speak secrets or full diffs.

Evaluate openWakeWord with a pretrained English phrase such as “Hey Jarvis” using CPU ONNX Runtime. Verify Windows wheels, preprocessing assets, model terms and redistribution rights before selection. Display the exact installed phrase. Download only after explicit preparation and run from local files thereafter, including Whisper. Disable wake by default. While enabled show a persistent indicator, suspend during speech, review and processing, and use a short cooldown to avoid self-triggering. Minimize suspends microphone monitoring by default with a clear status on restore. No persisted recordings. Measure false wakes and missed activations on the target microphone. A later custom “Hey Nova” release needs consented samples, separate training and independent accuracy and licensing review.

## 7. Performance contract for the RTX 4050 Laptop GPU

The [recorded Windows evaluation](evaluation.md) measured Gemma 2 2B at 4,067 MiB peak device use and Qwen3 1.7B at 5,694 MiB on different baselines. The latter left about 450 MiB of 6,144 MiB. Gemma's warm short median was 695 ms and 92.82 tokens/s. These short runs are reference points only. Use paired tests on the current machine.

| Proposed release budget | Measurement and attribution |
|---|---|
| Added UI dedicated VRAM ≤150 MiB steady and ≤250 MiB peak | Compare warmed headless Nova with the same worker, model, context and audio against full desktop. Include WebView2 GPU helpers and compositor delta. Track integrated GPU separately |
| Whole-device reserve ≥384 MiB during normal operation | Sample device memory at 200 ms in test runs with the existing nvidia-smi harness. Correlate with owned Ollama running-model size_vram, Windows GPU process memory and placement. Reject a baseline with inadequate headroom or flag unsupported workload |
| Added GPU load ≤3 percentage points idle and ≤8 active | Compare 60 s average GPU engine utilization on the same adapter with and without UI. Inspect 3D and compute separately using Windows performance counters or GPUView. Also record p95 |
| UI private RAM ≤350 MiB steady, ≤450 MiB peak | Sum private bytes for release host, renderer, WebView helpers and desktop-only bridge overhead. Report working set, backend, audio and model separately. Avoid double counting shared pages |
| Idle UI CPU ≤1% of total machine, minimized ≤0.5% | Sum process CPU time divided by elapsed time and logical CPU count over 5 min. Measure opt-in wake separately with ≤3 additional percentage points as a provisional target |
| Inference throughput loss ≤5%, warm first-token p95 regression ≤10% | Paired identical prompts and settings. Compare headless against static, animated, minimized and voice-enabled modes. Check for new CPU offload |
| Stop feedback ≤100 ms, local generation/audio stop p95 ≤500 ms | Timestamp user input, UI state change, socket or audio termination and final turn state. Report uninterruptible external calls separately |

Run on AC power with recorded driver, display scaling, refresh rate, adapter assignment, background processes, model digest and context. Alternate headless and desktop trials, three cold starts and at least 20 warm samples per mode. Include short and ≥80% context prompts, memory embedding overlap, long speech, resize, both panels and focus mode. Measure startup peak, 30 min idle drift, ten reloads and 20 open/close cycles. After each exit verify no owned PIDs or listeners and return to within 100 MiB of stable prelaunch VRAM within 15 s on a quiet system. Investigate persistent deltas before passing. Record raw samples and percentiles with no private prompts.

Use low-rate native counters in production, typically 1 Hz visible and paused for hidden telemetry. Avoid spawning nvidia-smi each second. Reduce globe quality on sustained pressure or immediately below the reserve. Restore one step only after 15 s of stable headroom. If a static UI still cannot fit, show the measured problem and offer a smaller model or shorter context. Do not silently unload another application's model or claim a pass based on averages.

## 8. Proposed repository layout and dependencies

All paths below describe future work. Keep UI dependencies optional and keep core imports independent of the desktop.

| Path | Responsibility |
|---|---|
| setup.bat | Source preparation, prerequisite checks and launch |
| desktop/src | React shell, state reducer, typed bridge, controls, review, history, telemetry and isolated globe renderer |
| desktop/assets | Licensed local fonts, icons and static fallback |
| desktop/src-tauri | Native lifecycle, Windows job ownership, authenticated IPC, capability policy, metrics and trusted review |
| desktop/worker | Python pipe adapter, session bootstrap and event translation. No workflow policy here |
| desktop/protocol | Versioned message descriptions, redacted fixtures and compatibility checks |
| nova/ | Shared session controller, policy, cancellation, local client injection, settings service and activity queries beside existing modules |
| agents/ and voice/ | Adapter changes only, including controlled outbound tools and audio ownership |
| config/ and .env.example | Document defaults and supported names without private values |
| tests/, desktop/tests/ and evaluation/ | Core regressions, bridge and UI tests, Windows lifecycle scenarios and paired resource measurements |
| docs/ | Setup, data flow, recovery, measured budgets and operator instructions |

### Dependency choices

| Dependency | Purpose and scope |
|---|---|
| React and React DOM | Component rendering and accessible DOM controls. Built-in reducer and context suffice initially |
| TypeScript, React type declarations, Vite and React plugin | Typed commands and events, build checks, fast development and local static assets |
| Tauri 2 host, CLI, build integration and JS API | Native window, bundled assets, scoped commands and events. Use installed WebView2 |
| Rust windows bindings, serde and serde_json | Job Objects, process handles, performance counters and typed wire serialization |
| Maintained Rust HMAC and SHA-256 libraries, OS randomness, Python standard hmac and secrets | Bootstrap authentication using established primitives. Keep launch secrets ephemeral |
| ruamel.yaml | Round-trip YAML edits. Retain Pydantic validation, python-dotenv parsing and existing PyYAML compatibility checks |
| openWakeWord and ONNX Runtime CPU, subject to Windows validation | Offline phrase detection. Verify compatibility with existing Piper and Whisper dependencies before locking |
| Existing httpx, SQLite, Chroma, NumPy, sounddevice, Faster Whisper and Piper | Reuse local streaming, activity, optional recall, audio buffers, capture, transcription and playback. Retain optional web and automation groups for their existing workflows |
| Vitest, Testing Library and jsdom | Reducer, component, keyboard and accessibility behaviour in development tests |
| Playwright and Tauri WebDriver tooling with matching Edge driver | Browser layout and interaction regression tests plus actual Windows shell integration. Browser-only tests cannot establish native cleanup |
| Existing pytest and evaluation harness, Windows Performance Monitor and NVIDIA tooling | Core, policy, failure injection and hardware validation |

Use native WebGL2 and SVG first. No engine, external font service, remote analytics or network API server is needed. Use plain text and fenced code rendering initially. Add a vetted Markdown parser only after confirming a need for richer formatting. Pin validated versions using frontend, Rust and Python lockfiles. Check licenses for fonts, voice assets and wake models independently of library licenses.

## 9. Implementation sequence and acceptance gates

Each milestone should be independently reviewable. Use fake providers and inert targets until the relevant safety gate passes.

| Step | Deliverable | Pass condition |
|---|---|---|
| 01 | Baseline and fixtures | Record CLI regression results, endpoint inventory, model digest, headless GPU and latency baselines. Core-only text mode works without desktop packages |
| 02 | Empty Tauri window and source launcher | Launch from a path containing spaces, repeat offline, focus on duplicate launch and measure empty-shell cost. Reassess shell if it consumes the available budget |
| 03 | Owned service and injected client | Warm real Gemma, verify chat and embeddings reach only the dedicated port. Close during startup and kill the host. No owned leftovers or impact on shared Ollama |
| 04 | Shared policy for local effects | Every mutating automation, profile and coding path requires one valid approval in CLI tests. Stale, replayed and spoken decisions execute zero operations |
| 05 | Outbound authorization | Explicit web, standalone research, drafts, tools and repair requests respect permission and scope. A fake transport records zero unapproved sends |
| 06 | Worker protocol and lifecycle | Handshake, snapshot, timeout, malformed frame, duplicate request and crash tests pass. No raw worker command exposed to the page |
| 07 | Static Event Horizon UI | Verify panel collapse, focus persistence, latest-answer replacement, long content, keyboard traversal, 100–200% scaling and all ten states with fixtures |
| 08 | Text and cancellation | Real chat streams in order. Cancel leaves history unchanged. Offline, missing-model and failed-provider scenarios recover without restart |
| 09 | Trusted review | Review exact operations, multi-step routines, staged drafts and diffs. Denial, edited targets, disconnected renderer and double-click never execute twice. User-launched apps survive close |
| 10 | Telemetry and history | Match device counters and SQLite period totals across month boundaries and retention. Refresh cannot consume approval. No transcript or secret in history |
| 11 | Globe | Validate state motion, drag, resize, pressure fallback, context loss and zero minimized frames. Pass paired inference budgets before increasing density |
| 12 | Safe settings persistence | Round-trip commented YAML and synthetic dotenv, handle conflicting edits, disk failures and interrupted combined saves. Git and diagnostic scans contain no canary |
| 13 | Live application and model swap | Exercise every setting group. Confirm no desktop restart, immediate revocation, correct credential precedence and rollback after a failed warm |
| 14 | Push-to-talk and Piper | Verify release, timeout, focus loss, device unplug, audio stop and text fallback. Measure stop latency on physical Windows hardware |
| 15 | Pretrained wake | Demonstrate local phrase activation, default-off privacy, no self-trigger during speech and clean mic release. Proposed test gate ≥18/20 intended activations in quiet conditions and ≤1 false wake in 8 h representative background audio |
| 16 | Release rehearsal | Pass the full matrix below, document observed limits and recovery, repeat clean source setup and shutdown. Confirm no installer dependency and no desktop imports in the CLI |

The [Milestone 07 implementation record](desktop-event-horizon.md) documents the static SVG renderer, synthetic review workflow and verification separately from the later WebGL2 renderer.

## 10. Verification and risk register

### Test strategy

- **Core CI** — retain existing routing, chat, recall, interruption, coding, writing, automation and voice tests. Update tests that intentionally expect immediate effects. Add a table-driven action inventory covering every origin and permission combination. Require explicit classification of new effects.
- **Protocol and UI CI** — share valid and invalid fixtures across Rust, Python and TypeScript. Exercise ordering, backpressure, disconnect during approval, duplicate terminal events, cancellation races, hostile text and keyboard-only operation. Compare screenshots for full, narrow, focus, review and reduced-motion layouts.
- **Security and storage** — inject model and page text resembling privileged commands, crafted links and prompts, unexpected origins, expired approvals, edited files and revoked permissions. Verify no execution or disclosure. Test failed writes, file locks, ACLs, duplicate keys, unsupported YAML, rollback and secret canaries across logs, crash diagnostics, Git status and built assets.
- **Real Windows integration** — use a disposable account or workspace with harmless fixtures. Test graceful and forced exits during every phase, port collisions, unavailable WebView2, absent audio, device switches, Windows sleep and resume, simultaneous CLI use and an unrelated running Ollama. Mock shutdown and destructive operations. Verify the intended target and one dispatch in tests without shutting down the test PC.
- **Hardware acceptance** — retain paired results from section 7 with the exact build and machine configuration. Check idle, active, minimized, wake-enabled and sustained sessions. Require explicit investigation for missing counters, CPU fallback, leaks or inconsistent GPU attribution. Linux and browser fixtures cannot certify this gate.

| Risk | Priority | Mitigation and release evidence |
|---|---|---|
| Shared GPU pressure or duplicate model residency | High | Early hardware spike, reserve threshold, adaptive fallback and paired near-context results |
| Orphaned runners or killing user apps | High | Job before resume, isolated approved launcher, forced-crash tests and PID/VRAM reconciliation |
| Approval bypass through existing direct paths or generated web tool calls | High | Central enforcement, typed previews, scoped authorization and transport-level negative tests |
| Unknown outcome after interruption | High | Single-use decisions, no automatic retries, explicit uncertainty and inspection guidance |
| Secret disclosure or corrupt settings | High | Masked contract, restricted paths, redaction, atomic per-file replacement and recovery tests |
| Local unauthorized access | High | Private authenticated pipes, locked webview, loopback owner validation and documented same-user trust limit |
| Wake model licensing, accuracy or microphone privacy | High | Optional feature gate, local assets, measured false wakes and visible opt-in. Retain hold-to-talk if unavailable |
| Configuration snapshot diverges from cached clients | Medium | Revision-bound updates, explicit environment resolution, cache replacement and rollback |
| Shell toolchain friction or WebView updates | Medium | Reproducible source preflight, version recording, cold-start and clean-machine checks |
| Activity rollup locks or exposes excess data | Medium | Separate maintenance, read-only period projection, retention and concurrent writer tests |
| Renderer motion impairs accessibility or inference | Medium | Keyboard parity, labelled states, static fallback and frame/latency budgets |

### Checkpoint C

Approval accepts the design, boundaries and proposed verification gates for subsequent implementation planning. No hardware results are claimed for the proposed UI. The first evidence to collect is the paired Windows baseline, followed by the empty-shell and owned-process experiments. Implementation requires a separate instruction.

