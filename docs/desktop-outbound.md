# Milestone 05 · Outbound authorization

Base revision `1034eec31dc587fc5a80fe223e8162fbc00a6789`, the matching local and tracked milestone 04 tip. The integrated and standalone CLIs are the supported research entry points. Each owns one milestone 04 `Authorization` session. The desktop shell and its owned-service worker retain their local roles.

## Execution boundary

```mermaid
flowchart LR
    CLI[Integrated or standalone CLI] --> W[Research turn and sequential tool loop]
    W --> S[Provider SDK or HTTP request builder]
    S --> F[Freeze method, provider, URL and body]
    F --> A[Shared authorization and permission checks]
    A --> R[Exact disclosure on the interactive terminal]
    R -->|Matching approval| P[Consume one permit and recheck]
    R -->|Deny, replace or cancel| X[Stop workflow]
    P --> H[Guarded HTTP transport]
    H --> W
    H --> J[Optional metadata-only journal]
    W -->|Draft research result| L[Local Ollama then separate copy review]
```

The transport prepares the preview from the actual serialized request, including provider-generated JSON, structured tool arguments and query parameters. The terminal shows the provider, purpose, canonical destination, HTTP method, included context and exact readable request content. Reviews authorize one request. The server-supplied opaque Gemini function-call signature is bound to the exact approved bytes and represented by a protocol metadata label. Gemini thought text, file/inline attachments, server-side tools and unrecognized request shapes are rejected. TLS and operating-system connection metadata, fixed transport headers and the provider's authentication header are outside the displayed content.

The existing random session, turn, operation and approval IDs, revision checks, monotonic 120-second deadline and atomic one-use permit bind the approval. Permission flags, configuration changes and the relevant key rotation are checked before dispatch. A change to the method, URL or body invalidates the snapshot. Starting another turn, ending the session, cancellation or use of the permit makes the old review unusable. Typed terminal input is the decision source. A new command at the review prompt cancels review and returns to the top-level CLI. Redirected input, voice transcripts, model tool calls and retrieved content cannot decide. Terminal output escapes control sequences in returned text.

Gemini uses the SDK's HTTPX transport extension. Its endpoint and API operation are fixed, the public model wrapper has no per-request transport overrides, and async sends are refused. The wrapper rejects media blocks before LangChain conversion because that code can download URLs outside the provider transport. Tavily uses its SDK's custom session hook, then the same HTTPX dispatch boundary. Both SDK routes discard inherited request headers and proxies. The final transport supplies only NOVA's fixed headers and the appropriate provider key. Wikipedia and page extraction use the same boundary directly. Gemini and Tavily have one SDK attempt. The guarded adapter rejects a second send within the attempt and the final transport has zero retries. Every request, including a replacement search, repair, or redirect hop, needs its own decision. There is no provider fallback.

Website fetches reject invalid schemes, userinfo, unsafe URL text and nonpublic destinations. Hostname resolution happens after approval. The connection uses a validated public address with the original HTTP authority and TLS server name. This removes the second hostname lookup between validation and connection. Public website redirects retain the three-hop limit and require a fresh review even on the same origin. Provider API HTTP redirects are rejected. HTTPS verifies certificates. An explicitly reviewed public HTTP URL uses cleartext.

The sequential research loop retains messages and tool results while awaiting each decision. It checks the full tool batch against five total calls and three fetch calls before executing any member of an over-budget batch. At most one structured repair runs. Citation grounding remains tied to URLs from completed tools. Draft research sends the topic. The draft brief and sourced findings go to local Ollama, and separate copy review returns the draft for manual delivery.

## Inventory and permission matrix

Classes A–G distinguish local inference, external research, hosted inference, additional disclosure, bookkeeping, runtime traffic and setup. All four reviewed network adapters require both `allow_web` and `allow_cloud` at preparation, decision and dispatch. The table describes what may be transmitted when the user approves.

| Class and origin | Agent, recipient and disclosed data | Previous gate | Final boundary and verification |
| --- | --- | --- | --- |
| A · CLI chat, classification, recall, coding, drafts, embeddings and worker health | Local Ollama and HTTPX, fixed loopback or verified Windows-owned injected endpoint. Selected local messages, document excerpts, draft brief, embeddings and health data may be private. | Local workflow settings and ownership | Existing no-proxy/no-redirect Ollama transport. Existing endpoint, coding, writing, memory and conversation tests. |
| C · `/web`, natural and classified web routes, time fallback, standalone and `/draft` | Gemini Developer API `POST /v1beta/models/<model>:generateContent`. Exact current research question, static research prompt with current minute, function declarations and generation controls. May contain user-provided data. | Both flags. Broad initial query preview on selected integrated routes. Immediate explicit and standalone research. | SDK transport and one permit. CLI and real-SDK mock-transport tests. |
| B/D · Initial or model-generated search calls | Tavily `POST https://api.tavily.com/search`. Exact normalized query, topic, depth and result limit. Model or user text can be private. | Workflow permissions only, no search-level review | Injected SDK session, normalized serialized body, fixed destination. Direct adapter, follow-up, token-canary, cancellation and replay tests. |
| B/D · Wikipedia tool calls | `GET https://en.wikipedia.org/w/api.php`. Topic and fixed public MediaWiki query parameters. Topic can include user text. MediaWiki's article redirect parameter operates inside Wikimedia. | Workflow permissions only | Guarded GET. Request shape, error and direct adapter tests. |
| B/D · Tool-selected URL and subsequent redirect | Arbitrary public website's HTTP(S) GET. Hostname to the OS resolver, then path, query, ordinary connection metadata and fixed headers to the reviewed site. URLs can contain personal text. | Public DNS/IP validation before HTTP, up to three redirects without further review | Approval before DNS, connect to validated IP, explicit new review per hop. Denied redirect, IP filtering and fetch tests. |
| C/D · Gemini continuation | Same Gemini endpoint. Current research messages, executed tool names/arguments and results, provider-supplied protocol metadata. Retrieved text and generated content can contain personal data. | Initial workflow gate only | Each fully serialized request reviewed separately. Actual tool-loop payload and untrusted-instructions tests. |
| C/D · Structured repair | Same Gemini endpoint. Original query, research prompt, bounded prior visible output and validation feedback. May repeat private information or web excerpts. | Automatic, one repair | Separate transport review, no tools enabled for repair. Approve and deny tests beneath the SDK. |
| D · Draft composition | Local Ollama gets the writing brief and grounded research. No hosted draft writer, upload, form submission or sending action is exposed. | Research preview then local generation and copy review | Local model dispatch and separate copy review. Draft privacy and copy-review tests. |
| E · Activity, profile, memory, config and named local file operations | Process memory, SQLite, Chroma and configured files. May contain personal content. Protected local mutations retain milestone 04 review. | Existing local settings and authorization | No external provider. Explicit Windows UNC, mapped drives and visible reparse paths rejected before application file use. Local filesystem and history tests. |
| F · Optional speech, Chroma and research tracing | Recording and playback use local audio and cached model assets. Chroma telemetry is disabled. LangSmith tracing can otherwise forward LLM/tool inputs outside the provider adapter. | Whisper could download a missing model on first use. Tracing could be enabled through the environment. | Console voice uses cached-only Whisper. NOVA model and tool invocations disable tracing. SDK tests set tracing and proxy canaries. Native runtime traffic is outside the Python socket guard. |
| F · WebView2 and OS-launched apps | WebView2 browser/runtime traffic and network activity of apps launched through reviewed Windows effects. Runtime identifiers and payloads are controlled by those processes. | Existing CSP and scoped D2 development exception. Local launch review specifies app and arguments. | No NOVA provider or renderer disclosure path. D2 source review and inherited process-attributed runtime observations below. |
| G · Setup, dependency caches and evaluation | Explicit package managers, Git LFS, model pulls and voice asset provisioning. Downloads and ordinary client metadata depend on the selected repository. Offline evaluation uses local assets and test fixtures. | User-initiated setup commands and existing release checks | Outside session authorization. Synthetic test socket guard permits numeric loopback fixtures and denies external sockets and DNS. |

## Outcomes and retention

| Outcome | Recorded meaning |
| --- | --- |
| Requested, approved, denied, expired, invalidated | The usual milestone 04 review state. Approval consumes the review before dispatch. |
| Cancelled before dispatch | The approval was cancelled or stopped before DNS/HTTP dispatch. |
| Dispatch attempted | A locked dispatch claim precedes the first network operation. For a website hostname, that operation is DNS. |
| Completed, failed | An HTTP response was obtained, or a known validation/HTTP failure was observed. An HTTP error is stripped of provider body and cookies before it reaches a provider adapter. |
| Cancelled after dispatch | A connection or DNS lookup may have disclosed data. Ctrl+C and response checkpoints stop further work where the client supports interruption. An in-flight blocking read or OS resolver call can take until it returns. |
| Outcome unknown | A transport exception may have occurred after transmission. The workflow stops without replay. |

The existing SQLite journal receives the capability, provider category, outcome and usual timestamp. Activity opt-in and retention apply. Queries, URLs, prompts, excerpts, keys and approval identifiers stay out of the journal. NOVA rejects recognizable credentials, sensitive URL parameter names, known credential environment values and unsafe terminal text before review. Generic transport messages omit provider bodies and secrets. Arbitrary opaque text, custom encodings and externally supplied content cannot be reliably classified. Review text may be retained by the user's terminal history or recording software. This remains part of M04-02.

## D2 checkpoint

Source comparison against `1034eec` shows no changes to `desktop/`, `setup.bat`, the owned Ollama worker or the Ollama client. The shell still loads bundled React assets. Its CSP contains the same self-only script/style and IPC-only connection restrictions. There are no new renderer commands, external navigation handlers, prompts, review payloads or provider links in the renderer. The new external requests are confined to reviewed Python CLI research.

The earlier D2 runtime investigation observed both Edge configuration requests and unidentified browser-process HTTPS in NOVA and a minimal control. Two disconnected cached launches succeeded. The unknown connection's payload and purpose remain unresolved. This checkpoint uses that runtime evidence and the milestone 05 source comparison. It adds no new WebView2 trace and makes no zero-network claim. The existing development exception retains its original scope and must be reassessed before sensitive renderer content and at milestone 16. [D2 runtime evidence](desktop-network.md) · [Backlog](engineering-backlog.md)

## Implementation report

Branch `feat/nova-outbound-authorization` at `1034eec31dc587fc5a80fe223e8162fbc00a6789`, with milestone 05 changes in the working tree. The locally tracked milestone 04 branch matched this revision. The pre-existing untracked `.codex/` directory was preserved. The shell checkout used Git with the LFS filter disabled because the sandbox could not launch Git's LFS filter process.

| Files | Reason |
| --- | --- |
| `nova/authorization.py`, `nova/outbound.py`, `nova/models.py` | Shared outbound review and dispatch state, serialized disclosure snapshots, provider hooks, network policy and safe outcomes. |
| `nova/console_review.py`, `nova/__main__.py`, `nova/orchestrator.py`, `agents/web/agent.py` | Trusted console decisions, centralized turn state, sequential tool execution, CLI/standalone integration and draft copy review. |
| `agents/web/tools/{_common,datetime_tool,search,fetch,wikipedia}.py` | Disable tracing, retain tool schemas and response handling, guard SDK search, extraction and Wikipedia dispatch. |
| `nova/{settings,local_paths,automation,coding,journal,voice_io}.py`, `agents/chat/memory.py` | Verify settings revisions and keep named local paths and voice model provisioning within the local storage boundary. |
| `tests/test_outbound.py`, `tests/offline/sitecustomize.py`, `tests/conftest.py`, `.github/workflows/nova-windows-check.yml` | Record synthetic requests beneath SDK hooks, block external sockets and keep loopback fixtures working. |
| Existing coding, extraction, interruption, history, orchestration, voice, search, Wikipedia and writing tests | Preserve prior assertions at the new review and transport boundaries, including replacement turns, read limits, citations and copy-only drafts. |
| `README.md`, `docs/{architecture,setup,desktop-outbound,engineering-backlog}.md` | Console setup, data flow, D2 checkpoint, verification and new backlog items. |

### Verification method and commands

- Baseline and full regression used Windows Python 3.12 with the existing desktop test environment. The sandbox baseline run hit the known listener-table permission issue. The baseline was rerun with Windows listener-table access and the offline socket guard. The protected production providers were never contacted.
- Ran `python -m pytest -q --tb=short -p no:cacheprovider` with `PYTHONPATH` set to the offline guard, `HF_HUB_OFFLINE=1` and `ANONYMIZED_TELEMETRY=false`. During development, ran pytest on outbound, authorization, orchestration, writing, history, coding, interruptions, transport tool and voice/CLI tests as needed.
- Ran `ruff check --select E9,F63,F7,F82 nova agents tests`, `ruff format --check` on the five added Python files, `python -m mypy --explicit-package-bases --follow-imports=silent --ignore-missing-imports` on 20 changed and adjacent source modules, `python -m compileall -q nova agents tests` and `git diff --check`.
- Ran `python -m nova --text --config config/config.example.yaml` with `/date`, a disabled `/web` request, and `/exit`. The actual Windows process returned the local date, rejected web research with permissions off and exited normally.
- Inspected `git status`, local and tracked revisions, the complete working tree diff and `git diff 1034eec -- desktop setup.bat nova/owned_worker.py nova/ollama.py`. The last diff was empty.

The transport tests exercised installed LangChain Google GenAI 4.6.1, Google GenAI 3.12.0 and Tavily 0.8.5. The mock records exact destination, headers and synthetic body at the final HTTPX transport hook. Tests compare approved JSON to transmitted JSON, check public-IP pinning with preserved authority, count sends after alternate destinations and ambiguous failures, and require zero sends for denied, cancelled, expired, stale, mismatched, unauthorized and unsafe requests. They include simulated interactive decisions at both real entry points. The existing Windows listener tests exercise actual loopback sockets. D2 evidence is the original observed runtime trace plus current source inspection.

| Regression run | Result |
| --- | --- |
| Milestone 04 baseline | 451 passed, one warning, 15.69 s. |
| Milestone 05 final | 493 passed, one warning, 25.35 s. |
| Static verification | Ruff, formatting check, mypy, compilation and diff check passed. |

The warning in both suites concerns the existing optional PySocks dependency. An intermediate milestone 05 suite found two interruption tests still mocking the retired broad research preview. Those tests now use the real interactive review entry point and assert zero transport attempts when recording replaces the review.

### Backlog and limitations

D2 records the milestone 05 review. M04-01 and M04-02 remain open on their original proposed schedules. New M05-01 covers native interruption timing and M05-02 covers transparent Windows filesystem providers and path replacement. The proposed work remains pending review. Provider and TLS interoperability with live external servers, native audio timing, new WebView2 network traces and multi-session Windows operation were outside the simulated provider and single-session verification.

### Acceptance

| Criterion | Result | Evidence |
| --- | --- | --- |
| Supported outbound data flows inventoried | PASS | Provider, SDK, CLI, tool, OS and renderer source inspection above. |
| Both permission flags and fresh approvals gate every protected send | PASS | Real SDK setup with fake leaf transport, stale settings, consent, direct adapter and denied redirect tests. |
| Unapproved sends, replay and provider fallback | PASS | Zero sends for unapproved operations. The approved request alone dispatches per permit. |
| Reviewed payload scope, additional disclosures and untrusted input | PASS | Exact serialized body comparisons, request mutation checks, generated tool and repair cases, terminal and media controls. |
| Cancellation, unknown outcomes and metadata-only audit | PASS | Deterministic concurrency, pre-dispatch cancellation, after-dispatch cancellation and timeout tests with synthetic credential canaries. |
| Draft research separate from local generation and copy review | PASS | Draft request, approved research, local brief, separate copy approval and one-use copy result. |
| CLI, loopback and local-effect regression | PASS | Full Windows suite, actual CLI process smoke test, real loopback fixtures and synthetic model/effect tests. |
| D2 checkpoint and backlog updated | PASS | Source comparison and original runtime evidence. The unidentified runtime traffic remains open. |
| Live provider/account/TLS interoperability, physical audio and a new WebView2 trace | NOT TESTED | Synthetic provider data and existing runtime evidence were used. |

**Recommendation · APPROVE milestone 05** for the supported single-user Windows CLI and local desktop shell scope. No unresolved critical or high-severity disclosure defect was identified in the verified application-controlled paths.
