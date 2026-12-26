# Nova roadmap

The first release aims to connect local conversation, optional research and voice on one Windows machine. Each stage has a verification step.

| Phase | Scope | Exit check |
| --- | --- | --- |
| 0 · Baseline | Documentation and existing tests | Original 92 tests pass and setup covers each entry point |
| 1 · Foundation | Settings, shared contracts, lazy providers and text CLI | Start with core dependencies alone, reset and exit. Reject disabled web access. Verify model reuse with a test double |
| 2 · Conversation | Token budget and persistent recall | Restart and retrieve a saved pair. Verify recalled blocks never become part of the stored user message |
| 3 · Orchestration | Route chat and research, enforce tool budgets and privacy | Local requests stay local. Disabled research makes no network calls. Enabled research preserves citations and caveats |
| 4 · Voice | Optional audio in the unified runtime | Text and speech share a session. Missing voice assets leave text usable |
| 5 · Automation | Allowlisted Windows actions and confirmation | Denial and edited arguments prevent execution. Approved actions report actual outcomes |
| 6 · Activity | Profile, event history and summaries | Trace a weekly answer to source events and verify retention controls |
| 7 · Writing | Fixed research-to-draft workflow | Draft retains references and waits for approval before release for manual delivery |
| 8 · Coding | Workspace-scoped integration | Preview a diff, require approval and verify applied changes |
| 9 · Evaluation | Compare models, latency and interruption handling | Measure quality, peak VRAM and response time before adding complexity |

**Current checkpoint** — Phases 0–8 have automated coverage, including activity retention, source event lookup and profile persistence. Phase 5 coverage includes Windows automation routing, confirmation and mocked side effects. Phase 7 tests cover local drafting from sourced research, the two confirmation stages and provider failures. Phase 8 covers scoped edits, new files, approval, and stale previews. Earlier phases cover mixed text and recorded input and audio failure recovery. Phase 3 tests run a scripted model through the real tool loop, including limit enforcement and citation rendering. A two-process check with Gemma 2, all-minilm and Chroma verified cross-session recall. Windows Ollama acceleration, audio, Windows automation hardware checks and live research remain manual checks. The [setup guide](setup.md) describes them.

**Phase 9 checkpoint** — The local evaluation suites and interruption changes are implemented. Windows has recorded Gemma quality, CPU-only short-prompt timing, and voice measurements. Qwen, GPU-accelerated performance, near-context samples, persona scores, and live interruption timing remain open. [Evaluation results](evaluation.md)

**v0.1 release check** — After Phase 4, run a local conversation with cached assets and network access disabled. Restart and verify recall. Enable research explicitly, ask a current question, inspect the sources, then simulate a provider outage and confirm local chat still works.
