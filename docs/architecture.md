# Nova architecture

Nova runs as one Python process per entry point. The current design shares settings, response types and model loading. Each interface still owns its own loop.

![Runtime data flow](nova-architecture.svg)

## Current runtime

| Boundary | Implementation | Responsibility |
| --- | --- | --- |
| Text interface | [CLI](../nova/__main__.py) | Parse settings, handle reset and exit, display results |
| Session | [ChatSession](../nova/chat.py) | Load the persona relative to the repository, assemble the prompt and keep successful turns |
| Providers | [ModelManager](../nova/models.py) | Cache one local adapter and one hosted client per manager on first use |
| Contracts | [Shared types](../nova/contracts.py) | Define chat messages, generation interface and typed agent responses |
| Voice | [Voice prototype](../agents/chat/agent.py) | Transcribe with Whisper, retrieve Chroma context and speak with Piper |
| Web | [Research agent](../agents/web/agent.py) | Use read-only tools, validate JSON and filter citations |

### Local request

The text shell reads [settings](../nova/settings.py) and the persona without importing audio, vector storage or GPU libraries. The first message initializes the quantized Transformers model. Gemma receives alternating user and assistant messages beginning with the persona and greeting. Successful exchanges remain in memory until reset or exit. Failed generations leave history unchanged. The voice prototype supplies recalled text for the current generation only.

Embeddings and transcription use CPU to leave GPU memory available for inference. The 6 GB target motivates sharing one loaded local model across future roles. Each separate process loads its own copy, so avoid running both chat programs at once.

### Web request

The standalone web entry point checks both permissions before constructing a Gemini client. LangChain exposes time, search, public page extraction and Wikipedia. [WebAgentResponse](../agents/web/schemas.py) specializes the shared envelope with a summary, key points, sources and caveats. Invalid output gets at most one repair with the configured model. Injected test agents need an explicit repair callable.

The status is `success`, `partial` or `error`. Consumers must preserve `needs_followup` and any caveats. URL filtering checks whether a URL appeared in tool output. It cannot establish that a page supports a particular claim. The prompt requests call limits, which still need runtime enforcement.

### Privacy boundaries

Local chat has no hosted fallback. The download flag controls Hugging Face model and tokenizer loading. Web permissions apply to Nova's managed web provider. They do not sandbox individual tools, experiments, injected implementations or third-party downloads. The voice prototype has separate asset requirements. See [setup](setup.md).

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
| Session | In-process chat history | Reserve reply tokens and trim oldest complete turns |
| Semantic | Chroma exchange store, retrieval in voice prototype | Save successful raw pairs once and test restart recall |
| Profile | Planned SQLite | Save explicit preferences with edit and delete controls |
| Activity | Planned SQLite | Record outcomes and derive daily, weekly and monthly summaries |

Keep summary links to source events. Apply retention independently of summarization. Keep private context local unless sharing is explicitly authorized. See the [roadmap](roadmap.md) for release criteria.
