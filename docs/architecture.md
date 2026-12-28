# Nova architecture

Nova runs as one Python process per entry point. The current design shares settings, response types and model loading. The CLI dispatches the same fixed workflows for typed input and speech transcripts.

![Runtime data flow](nova-architecture.svg)

## Current runtime

| Boundary | Implementation | Responsibility |
| --- | --- | --- |
| Text interface | [CLI](../nova/__main__.py) | Parse settings, handle reset and exit, display results |
| Session | [ChatSession](../nova/chat.py) | Load the persona relative to the repository, assemble the prompt and keep successful turns |
| Providers | [ModelManager](../nova/models.py) | Cache one local adapter and one hosted client per manager on first use |
| Contracts | [Shared types](../nova/contracts.py) | Define chat messages, generation interface and typed agent responses |
| Voice | [Voice adapter](../nova/voice_io.py) | Transcribe with Whisper, call ChatSession and speak with Piper |
| Web | [Research agent](../agents/web/agent.py) | Use read-only tools, validate JSON and filter citations |

### Text orchestration

The [orchestrator](../nova/orchestrator.py) turns each input into one action with a text argument. Deterministic commands handle the local clock and session controls. Greetings go to ChatSession. Public question forms, freshness cues and natural search requests preview web research. Clear first-person history questions go directly to local recall when memory is enabled. With either web permission off, ambiguous input receives a labelled local reply. Otherwise Ollama classifies remaining messages using only the current message. A positive conversational label enables local chat and personal recall. An unavailable classifier or invalid label produces a research preview. Explicit `/web` runs one research workflow immediately. The orchestrator withholds unsourced success and partial responses. A single pending query expires on the next input. Confirmation consumes it before execution, including on failure.

Both network permissions are checked before importing research dependencies and again by the model manager during provider initialization. The web workflow shares the current configuration and sends only the query to the agent. It renders the validated result directly, preserving status, follow-up flag, points, dates, citations and caveats. Neither chat history nor retrieved memory is passed to the agent. Provider failure leaves local chat usable.

### Local request

The text shell reads [settings](../nova/settings.py) and the persona without importing audio or GPU libraries. It loads Chroma only when memory is enabled. The [Ollama adapter](../nova/ollama.py) checks the installed model with `/api/show` before each request. It streams `/api/chat` for ordinary generation, collecting the chunks into a single reply before display and storage. Classification, source selection and coding use structured, non-streaming responses. Reply length maps to `num_predict`. Successful turns remain in session memory. Failed calls leave history unchanged. Recalled context is transient.

Ollama owns the model lifecycle and device placement across processes. Faster Whisper transcribes a single recording on CPU. The CLI prints each answer and can stream it through Piper. Audio adapters load on demand, and audio errors leave the session usable. Outbound web confirmation is typed.

### Prompt budget and recall

[Prompt assembly](../nova/context.py) requests `context_tokens` through Ollama’s `num_ctx`. It reserves 32 tokens per message, 128 for template overhead and `max_new_tokens` for generation. Initially each UTF-8 byte costs one token. Completed local generations with at least 256 prompt bytes calibrate subsequent ordinary English words from Ollama’s `prompt_eval_count`, with a 25% token margin and a cap of two bytes per token. Missing counts restore the conservative estimate. Numbers, punctuation, non-ASCII text and long identifiers keep the byte bound. No tokenizer or additional model call is required. The persona and latest input have priority. Up to half the remaining budget goes to whole recalled exchanges. The rest holds the most recent contiguous sequence of complete turns.

With memory enabled, [Chroma](../agents/chat/memory.py) stores Ollama `all-minilm` vectors and text together. Each session has a fresh UUID. Similarity search excludes that UUID, so the live history supplies current-session context. Old turns trimmed from this session become eligible for recall after reset or restart. Retrieved excerpts are marked as reference material and passed only to the current generation.

### Direct personal questions

[Fact matching](../nova/identity.py) normalizes standalone user declarations and questions to the same key. For example, “fav thing to do” and “favourite activity” share one key. On the first unresolved direct lookup per session, Nova reads Chroma metadata in pages, keeping the newest explicit user statement for each key by timestamp. It ignores assistant text. Successful live statements override those values immediately. Reset drops this cache. With persistence disabled, only live statements are available.

A known fact is answered directly. This avoids a failure where a long assistant reply dilutes the embedding of a short declaration, while a previous unanswered question ranks highly. The approach adds no new store. The first lookup scales with the number of saved exchanges.

### Personal history and follow-ups

With memory enabled, [recall](../nova/recall.py) recognizes English questions about personal history and short references to a prior answer. It works across subjects. A direct profile lookup takes priority. Advice and ordinary dialogue continue through chat.

1. Collect statements from raw user messages. The session reads old metadata in pages and caches the statements until reset. A separate list holds current-session statements. Questions and common requests are filtered heuristically. Old assistant replies are excluded from this evidence.
2. Combine vector proximity, matching terms and abbreviations, and proximity to the previous selected statement in its original session. For new records the embedding input is the user message alone. Previously stored exchange vectors still work alongside text matching. The distance cutoff applies to the vector component only.
3. Deduplicate the candidates and limit them to `memory_top_k` and the available prompt space. Ask the local model for an integer source number using Ollama structured output. Zero means there is insufficient evidence. The program quotes the selected statement verbatim. It may show a tentative match or competing notes for clarification.
4. Keep the source for the next related question. Reset, an ordinary exchange or a failed match clears that link.

Each statement caches its lexical terms until session reset. The initial metadata read, cache size and lexical scan scale with the number of saved messages. Prompt size stays bounded. This approach limits invented details, but the local model can still choose an irrelevant quote. It cannot recover facts that were never saved.

After a successful reply, the session writes one raw user and assistant pair. Empty or failed generations do not advance history. Persistence errors are warnings and never trigger a second generation. The web agent has no path to this store.

### Web request

The managed web provider checks both permissions before constructing a Gemini client. LangChain exposes time, search, public page extraction and Wikipedia. [WebAgentResponse](../agents/web/schemas.py) specializes the shared envelope with a summary, key points, sources and caveats. Invalid output gets at most one repair with the configured model. Injected test agents need an explicit repair callable.

The status is `success`, `partial` or `error`. Consumers must preserve `needs_followup` and any caveats. URL filtering checks whether a URL appeared in tool output. It cannot establish that a page supports a particular claim. LangChain middleware enforces five tool calls overall and three fetch_page calls per invocation. An over-budget batch stops before execution. One JSON repair may run separately without tools.

### Windows automation

The CLI routes supported requests to [Windows automation](../nova/automation.py) after the user enables it. Apps, folders and routines come from local configuration. Routines reference configured launch targets, with an outcome per step. Battery, disk and speaker volume use Windows services. Launches and window close requests report what Windows accepted.

Web requests, Windows actions, draft stages and workspace edits share one pending slot. Any recording attempt clears a pending approval before opening the microphone. Windows previews capture the exact file or window targets. The next typed confirmation consumes that request and the adapter checks that the target still matches. File moves stay on one drive, under configured folders, and refuse overwrites. Closing requests allow the app's normal save prompt. Shutdown uses the standard Windows operation. Input stays at the OS level.

### Activity and explicit profile

[LocalHistory](../nova/local_history.py) exposes the local commands through the orchestrator. [Journal](../nova/journal.py) uses Python's SQLite library and stores activity and profile values in separate tables. Final automation and web outcomes are recorded by the orchestrator after dispatch. Only the operation type and status are retained. Preview and cancellation do not emit events. Storage errors leave an executed action's result intact.

Each event has a stable ID, UTC timestamp and local calendar date. The journal folds new raw events into stored daily counts, rebuilds affected weekly summaries from those counts, then rebuilds affected monthly summaries from weekly slices. Weeks are split at calendar month boundaries before the monthly rollup. One SQLite transaction records the last rolled-up event ID and applies raw and summary retention, so a restart cannot count an event twice or prune it before it contributes. The schema backfills only the events still present on upgrade. The profile stores explicit key and value pairs. A deletion marker keeps an old Chroma value from resurfacing in the direct profile answer. The conversational store continues to hold its own transcripts. Both SQLite features require separate opt-in settings.

### Privacy boundaries

Local chat has no hosted fallback. Nova targets loopback port 11434, bypasses HTTP proxies, refuses redirects and rejects models marked remote by Ollama. This assumes a trusted local daemon. Users manage downloads explicitly with `ollama pull`. Web permissions apply to Nova's managed web provider. They do not sandbox individual tools, experiments, injected implementations or third-party downloads. Voice has separate asset requirements. See [setup](setup.md).

### Writing workflow

`/draft QUERY | BRIEF` shares the orchestrator’s single pending slot. The first confirmation runs the existing web agent on the query only. Local Ollama receives the research findings and brief in an isolated generation call, without conversation history or memory. Nova attaches the research citations and caveats to the returned body and holds that exact draft for a second confirmation. Approval returns the stored text for manual delivery. Optional activity history records the operation and outcome without storing the draft or query.

### Coding workflow

`/code` shares the pending slot with web research, Windows automation, and writing. It validates the path against the configured workspace and sends only the selected UTF-8 excerpt to local Ollama. Nova turns the returned replacement into its own diff. On confirmation, it rechecks the file snapshot, stages the exact reviewed change in the same directory, and atomically publishes it. New-file publication fails if the destination has appeared in the meantime. Nova verifies the replacement bytes and expected size before reporting completion. Optional activity history records the action and outcome.

## Target design

The following flow is planned for later phases.

```mermaid
flowchart LR
    I[Text or speech] --> S[Session]
    S --> R[Intent router]
    R --> P[Fixed workflow]
    P --> G{Policy check per step}
    G -->|Allowed| E[Executor]
    G -->|Needs approval| U[Preview exact action]
    U -->|Confirmed| E
    G -->|Denied| O[Response]
    E --> C[Chat, web, writing or tools]
    C --> O
    C -->|Next step| G
    O --> T[Text or speech]
```

Route obvious commands in Python. Use a model for ambiguous requests and ask for clarification when necessary. Start with direct chat and read-only research. Render a usable research summary directly, keeping citations visible. Add a writing step when the user requests a draft or transformation.

The executor will validate arguments and check permissions at each step. External content remains data. A page cannot authorize a new action. Bind confirmation to the exact operation and parameters, and ask again after changes. Record the actual outcome, including failures.

## Memory plan

| Store | Current state | Next step |
| --- | --- | --- |
| Session | Bounded history with reply reservation | Evaluate estimates across model families |
| Semantic | Optional Chroma recall for text and voice | Evaluate relevance and retention controls |
| Profile | Explicit SQLite facts with edit and delete controls, plus conversational recall | Broader fact extraction |
| Activity | SQLite events and daily, weekly and monthly summaries | Evaluate retention and coverage |

Keep summary links to source events. Apply retention independently of summarization. Keep private context local unless sharing is explicitly authorized. See the [roadmap](roadmap.md) for release criteria.

## Evaluation and interruption

The local evaluation harness calls the same router, classifier, recall ranking, prompt builder, workspace editor and Ollama stream as the CLI. Labelled cases are versioned separately from per-run results. The harness uses isolated sessions and temporary files. Restart and turn checks run with web and automation disabled and use synthetic local inputs.

Local chat collects Ollama response chunks into a single reply before committing conversation history. On Windows the console waits separately from the Ollama socket read. Interrupting that wait closes the dedicated client so an unfinished reply is discarded. Piper writes small audio blocks and aborts playback when interrupted. On Windows the same interruptible wait covers model checks, classification, source selection, embeddings and coding proposals. The CLI clears any pending confirmation after an interrupt. For a confirmed operation whose result did not return, the CLI reports an unknown outcome.
