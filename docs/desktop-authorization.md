# Milestone 04 · Shared local authorization

The Python CLI is the first trusted input adapter. A request can propose a local effect from text or speech. A separate interactive terminal decision authorizes a specific backend preview. Native desktop decisions can use this policy after the host has authenticated and bound the decision to its own review surface.

## Execution flow

```mermaid
flowchart LR
    I[Typed input or transcript] --> R[Orchestrator route]
    R -->|Read or conversation| Q[Existing read or agent]
    Q --> A[Response and configured bookkeeping]
    R -->|Protected effect| P[Automation, editor or profile prepares snapshot]
    P --> G[Authorization records review and deadline]
    G --> T[CLI displays typed preview]
    U[Interactive terminal decision] --> V[Validate and consume review]
    T --> U
    V -->|Approve| C[Revalidate permissions, settings and resources]
    V -->|Deny, cancel or expire| A
    C --> E[Guarded executor claims one-use permit]
    E --> A
    E -->|Next reviewed routine step| C
```

The orchestrator routes commands and natural-language automation before the local chat or research paths. Automation resolves configured aliases, coding uses the local model to propose replacement bytes, and profile commands resolve canonical keys through the local-history service. Those adapters generate the exact operation and preview. Successful chat replies continue through `ChatSession` into bounded live context and optional conversational memory. Authorization decisions and protected-operation previews bypass that chat path.

`Authorization` is scoped to one runtime. It stores one pending review with a session ID, turn ID, operation ID, random approval ID, immutable invocation and separate permission and settings snapshots. It uses a 120-second monotonic deadline. Configuration changes on disk invalidate local CLI review and require a restart to load a new validated configuration. Changes to active settings and the configured allowlists also invalidate a pending review.

### Decisions and outcomes

| State or event | Effect |
| --- | --- |
| Requested | The adapter validates the typed preview and snapshot. Only this review can receive a decision for the turn. |
| Approved and consumed | The matching decision claims the pending slot atomically. The policy checks expiry, revisions and cancellation before dispatch. Every executor receives a permit for its exact invocation. |
| Denied or cancelled | The matching decision removes the review. Starting a recording cancels review before opening the microphone. Cancellation can stop a claimed review before its mutation checkpoint or stop subsequent steps. |
| Expired | An elapsed deadline blocks dispatch. The next decision or invalidating event closes the expired review. |
| Invalidated | A replacement turn, an ended session, a changed target or stale settings prevent use of the old review. |
| Executed or execution failed | The executor reports a confirmed dispatch or known failure. Windows launch and close report requests accepted by Windows. |
| Partially completed | A later step was stopped after confirmed dispatch of earlier steps. The response identifies the completed steps. |
| Outcome unknown | An exception or interruption left the dispatched effect uncertain. The response includes any earlier confirmed steps and asks the user to inspect before trying again. The approval is consumed and the runtime never retries it. |

The CLI captures the pending review at the input prompt. Exact `/confirm`, `/deny`, and `/cancel` commands at an interactive terminal make the decision for that review. Another message starts a new turn and discards review. An unknown slash command gets the usual command error. Redirected input, transcripts, chat messages, responses, and retrieved text cannot reach the trusted decision entry point. EOF, exit and console interruption close or cancel the review. A cancellation after a mutation checkpoint can leave an effect in flight.

## Local effects inventory

Tests named below are in `tests/`. “Immediate” in the prior column means the existing permission or opt-in was sufficient. Platform-effect tests substitute inert Windows dependencies or use a temporary file.

| Class and operation | Entry and calling component | Executor | Permission and prior confirmation | Boundary, preview and consequence | Evidence |
| --- | --- | --- | --- | --- | --- |
| A · Clock and date | `/time`, `/date`, natural-language clock, Orchestrator | Python clock, zone lookup | Local, immediate | Read current clock or time zone. A web fallback for unknown places belongs to F. | `test_orchestration`, `test_datetime_tool` |
| A · Battery and disk | `/battery`, `/disk` and natural-language equivalents, Automation | `Windows.battery`, `Windows.disk` | Automation enabled and Windows, immediate | Return battery or drive free space. Disk arguments are drive letters. | `test_automation` |
| A · Conversation, recall and profile reads | Ordinary chat, `/chat`, `/profile show/get`, direct personal questions | Chat, Ollama, opted-in Chroma retrieval or Journal | Memory/profile opt-ins where applicable, immediate | Render local result. Successful chat bookkeeping belongs to E. | `test_conversation`, `test_contextual_recall`, `test_profile_recall`, `test_local_history` |
| A · Activity reads and coding preparation | `/activity`, `/code`, LocalHistory and WorkspaceEditor | Journal, workspace file reader and local model | Activity opt-in or configured coding workspace, immediate | Read local activity or selected file excerpt. An edit proposal ends at review. Activity retention work belongs to E. | `test_local_history`, `test_coding` |
| B · Create text file | `/code PATH`, Coding | `WorkspaceEditor.apply` | Coding workspace, previous next-message `/confirm` | Permit, canonical destination and parent identity, complete new-file diff. Publish without overwrite. | `test_coding`, `test_authorization` |
| B · Edit file or apply generated coding patch | `/code PATH:START-END`, Coding | `WorkspaceEditor.apply` | Coding workspace, previous next-message `/confirm` | Permit, resolved path, file/parent identity, complete changed-range diff. Verify original bytes and stage and publish the reviewed replacement. | `test_coding`, `test_authorization` |
| B · Move file | `/move` or natural language, Automation | `Windows.move` | Automation enabled, configured source root and destination, same drive, previous next-message `/confirm` | Permit, resolved source/destination and identities, consistent source digest, Windows no-overwrite rename. Removes the old directory entry and retains the basename. | `test_automation`, `test_authorization` |
| B · Arbitrary rename or delete | No supported route or agent executor | None | N/A | The move workflow retains the basename. Coding can delete selected text through its reviewed edit. | Route and executor inventory |
| C · Launch folder or executable | `/open` or natural language, Automation | `Windows.launch` via Windows shell or `Popen` | Automation enabled, configured alias, previously immediate | Permit, resolved path, identity, exact argv and executable working directory. Ask Windows to open the target. | `test_automation`, `test_authorization` |
| C · Launch registered app | Same as launch, configured AppID | `Windows.launch` via AppsFolder | Automation enabled, configured AppID, previously immediate | Permit for exact registered identity. Classic IDs use exact AppsFolder membership. Packaged IDs dispatch via their full AUMID. Windows resolves the registration. | `test_automation` |
| C · Volume and mute/unmute | `/volume`, `/mute`, `/unmute`, natural language, Automation | `Windows.audio` and Windows audio endpoint | Automation enabled, previously immediate | Permit for endpoint ID, reviewed current scalar/mute and proposed level/mute. Update and read back the same endpoint. | `test_automation`, `test_authorization` |
| C · Close app windows | `/close` or natural language, Automation | `Windows.close` via `WM_CLOSE` | Configured app or window owner, previous next-message `/confirm` | Permit, exact application identity and window handles/PIDs/start times. Request normal closure with possible save dialogs. | `test_automation`, `test_authorization` |
| C · Shut down Windows | `/shutdown` or natural language, Automation | `Windows.shutdown` via System32 executable | Automation enabled, previous next-message `/confirm` | Permit, executable identity and fixed arguments, immediate shutdown consequence. | `test_automation`, `test_authorization`, `test_interruptions` |
| C · Launch routine | `/routine`, `run routine` or exact alias, Automation | Ordered guarded `Windows.launch` calls | Automation enabled, configured launch aliases only, previously immediate | One review for the complete ordered list with per-launch preview. Revalidate before each dispatch. Stop at failure or change and report known progress. | `test_automation`, `test_authorization` |
| D · Set/replace/forget profile fact | `/profile set`, `/profile forget`, LocalHistory | `Journal.set_fact` | Profile opt-in, previously immediate | Permit, normalized key, database identity and reviewed old/new state. Compare inside a SQLite write transaction. Forget writes a tombstone so old conversations do not supply a direct answer. | `test_local_history`, `test_authorization` |
| E · Conversation and session data | ChatSession successful exchange, reset, exit | In-memory context, opt-in Chroma storage, session close | Session and memory settings, immediate | Normal bookkeeping. Reset clears live context. No approval is carried across turns or sessions. | `test_conversation`, `test_evaluation`, `test_interruptions` |
| E · Logging, retention and staging | Activity records/reads, profile DB initialization, coding stages | SQLite Journal, temporary files | Existing opt-ins and validated coding workspace | Store metadata, roll up and prune activity, or stage and remove a temporary sibling during an approved edit. No additional user review. | `test_local_history`, `test_coding` |
| E · Local voice and service lifecycle | Explicit `/listen`, optional voice replies, desktop launch/close, setup and evaluation | VoiceIO, owned host/worker, private caches or synthetic fixtures | Existing voice, setup and owned-process controls | Normal capture/playback and app-owned resources. Evaluation scores synthetic proposed bytes without applying them. | `test_voice_cli`, `test_interruptions`, `test_evaluation`, `test_owned_endpoint`, milestone 03 evidence |
| F · Web research and draft research | Natural-language preview, explicit `/web`, standalone web agent, `/draft`, tool calls and repairs | Gemini, Tavily, page fetch, Wikipedia | Existing web/cloud controls and workflow-specific confirmation | Outbound authorization belongs to milestone 05. Draft copy review returns text for the user to deliver manually. | `test_web_*`, `test_writing`, `test_orchestration` |
| F · Optional asset download and OS-managed network effects | Voice asset setup or first use, launcher/app behavior and network-backed paths | Whisper dependencies, setup tooling, Windows and launched applications | Existing setup/voice controls and OS policy | External effects belong to their existing runtime or setup boundaries. A review authorizes the specified launch or file operation. | `test_voice_cli`, milestone 02/03 network and lifecycle evidence |

There is no settings write workflow in the CLI or desktop shell at this revision. YAML and dotenv are user-edited. Only explicit profile commands modify user-managed profile data. Memory inference and context updates are governed by their existing opt-ins.

## Privacy and execution limits

The terminal renders resolved metadata and the selected edit diff only. No local preview is read aloud. Credential files, recognizable credential fields and arguments, recognizable token formats, known sensitive environment values and unsafe terminal text are rejected when relevant. Arbitrary opaque values have no reliable secret classification. Users should select source ranges and valid input that are safe to review on their terminal. Profile values are stored by the existing profile feature after approval. The activity journal receives static capability, action and outcome labels and its normal timestamp/ID. It receives neither preview payloads nor approval identifiers. Existing retention and activity settings apply to these lifecycle events.

Coding uses streaming snapshots, file identities and atomic same-directory publication. Move uses content and directory identities plus Windows no-overwrite rename. Path and identity checks occur immediately before the relevant OS calls. A separate local writer could still change a path in the interval before a path-based system call. The scope assumes a trusted user and Python process. The approval service cannot sandbox arbitrary same-user code, Windows registrations or launched applications.

For the future worker, keep `Review` and `Decision` on the trusted control path and use the same authorization instance to decide, cancel, or close. Publish typed preview fields only. Keep the backend invocation and revision state private. Treat read-only activity queries as separate from the conversation turn.

## Verification

The Windows Python regression suite passed **451 tests** with the repository CI network guard and offline Hugging Face and Chroma settings. The owner-approved milestone 03 revision `e2d516c` passed **407 tests** under the same guard. Both emitted the existing optional PySocks warning. The listener ownership fixture required access to the Windows listener table outside the execution sandbox.

- `python -m pytest -q --tb=short -p no:cacheprovider` covered trusted console decisions, expiration, identity mismatches, stale settings and resources, deterministic cancellation and approval races, routine progress, audit privacy and uncertain outcomes. Fixtures used temporary files and simulated Windows launches, close messages, volume changes and shutdown.
- Ruff syntax and undefined-name checks, mypy across the seven changed core modules, Python compilation and `git diff --check` passed.
- The real CLI started with a temporary settings file, returned the local date and exited. Interactive decision coverage used a simulated terminal. Native app launch, live audio changes, OS shutdown, desktop IPC and multiple Windows sessions were outside this verification run.
