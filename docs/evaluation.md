# Phase 9 evaluation

## Checkpoint 1 · Routing pilot

The baseline at `34e65fa` passed **332 tests** on Linux with Python 3.12.14 using `python -m pytest -q`.

Run the pilot from the repository root with Ollama listening on `127.0.0.1:11434` and Gemma already installed:

```powershell
python -m evaluation --models gemma2:2b --suite routing --runs 1
```

A missing model is reported and skipped. The pilot uses synthetic cases, the production `route()` function and `LocalChat.is_conversational()`. It invokes no web, automation, chat generation or persistence operations. It creates a separate run directory under `evaluation/results/` with `results.jsonl` and `summary.md`. The JSONL records the revision, case data, settings, model tag, digest, quantization, Ollama version, and GPU and driver metadata when available.

The deterministic section reports direct decisions and deferrals separately. The classifier section covers only cases sent to `is_conversational()`. Both sections count local intent routed toward web preview and external questions routed toward local chat. An evaluated route describes where a message would go. The harness does not send the query or generate a chat answer. The production classifier treats any response other than an affirmative label as a web preview, so these results cannot distinguish a valid negative label from empty or invalid model output. The pilot records that `think` is omitted and that the classifier output budget is eight tokens. Ollama documents a per-model thinking default and a top-level `think: false` request option. Qwen's behavior with those settings is **not run** in this checkpoint. [Ollama thinking documentation](https://docs.ollama.com/capabilities/thinking)

| Item | Result |
| --- | --- |
| Deterministic router | 42 synthetic cases. 24 direct decisions matched their labels, and 18 deferred to the classifier. |
| Deterministic direction errors | 0 local intents routed to web preview and 0 external questions routed to local chat among direct decisions. |
| Live `gemma2:2b` classifier | **Not run.** Ollama was unreachable in the Linux environment. |
| Harness integration | The test double exercised local inventory, hosted-model rejection, production classifier requests, and both report formats. It supplies no measured model scores. |
| Remaining suites and laptop measurements | **Not run.** Held for later checkpoints. No latency, VRAM, voice timing, or default-model recommendation is available yet. |

## Interruption baseline

Injecting `KeyboardInterrupt` into generation, speech, and recording separately caused the current CLI to exit after the first prompt in each case. This reproduced the behavior through the CLI using test doubles. The physical Windows Ctrl+C path and stop latency are **not run**. The production generation request blocks on a non-streaming response, so the point at which Windows delivers the interrupt is still unverified.
