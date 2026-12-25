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
| Live `gemma2:2b` classifier | 13/18 correct on Windows. Five local intents went to web preview, and zero external questions went to local chat. All 18 deferred cases were measured once. |
| Harness integration | The test double exercised local inventory, hosted-model rejection, production classifier requests, and both report formats. It supplies no measured model scores. |
| Other suites and hardware metrics | **Not run.** No latency, peak VRAM, voice timing, or default-model recommendation is available yet. |

The Windows run used commit `067544a`, Python 3.12.10, Ollama 0.40.8, and an NVIDIA GeForce RTX 4050 Laptop GPU with driver 610.88. The model was Gemma 2 2B Q4_0 at digest `8ccf136fdd5298f3ffe2d69862750ea7fb56555fa4d5b18c04e3fa4d82ee09d7`. The uploaded JSONL matched the versioned case file. Gemma kept 5 of 10 expected-local cases local and routed all 8 expected-external cases to preview. The five local misses were four personal recall questions and the misspelled greeting “helo nova.” The fixture evaluated preview decisions only. It made no web requests.

## Interruption baseline

Injecting `KeyboardInterrupt` into generation, speech, and recording separately caused the current CLI to exit after the first prompt in each case. This reproduced the behavior through the CLI using test doubles. The physical Windows Ctrl+C path and stop latency are **not run**. The production generation request blocks on a non-streaming response, so the point at which Windows delivers the interrupt is still unverified.

## Remaining suites

- **Recall** uses 16 synthetic evidence sets, including six expected abstentions. Nova ranks the evidence, builds its production recall prompt and calls `select_source`. The report separates wrong-source picks from incorrect abstentions.
- **Coding** applies 10 proposed edits to temporary Python, C and C++ files with `CodeRequest` and `WorkspaceEditor`. It parses the result and compares it with the readable expected source in the case file.
- **Persona** runs three scripted conversations of 30 turns through `ChatSession`. Score the answers in `persona-blind.csv` for instruction following, context retention and persona consistency before opening `persona-key.json`. Use 0 for a miss, 1 for partial credit and 2 for a fully satisfactory answer. No model is used as judge.
- **Performance** verifies an unloaded model for the cold short-prompt sample and checks residency for warm samples. It reports the first visible stream chunk, total wall time, server durations and token counts, and generation tokens per second. Near-context inputs are calibrated against Ollama's reported prompt tokens. A sample below 80% of context is excluded from that series. Warm p95 uses nearest rank and requires at least ten measured samples.
- **VRAM** samples device-wide `nvidia-smi` memory before and during each generation. Idle is the device reading immediately before that request. Peak is the largest sampled reading during the request. The delta includes changes from any other GPU process. Ollama's `/api/ps` size and `size_vram` distinguish full GPU residency from reported CPU placement.
- **Voice** times cached Whisper on fixed synthetic Flite WAVs and Piper until the first nonempty audio chunk, without using a microphone or playing audio. The voice-turn sum adds the median Whisper time, median complete warm short reply and median Piper first chunk. It excludes microphone capture and speaker output.

Run all suites with models that are already present in your local Ollama inventory:

```powershell
python -m evaluation --models gemma2:2b qwen3:1.7b --suite all
```

Use `--suite` with one or more suite names for smaller runs. For example, `--suite routing performance` repeats the prior routing comparison and collects latency and VRAM. The `summary.md` and `results.jsonl` from your laptop are needed to publish comparable measurements.

## Interruption changes

Test doubles verify that interrupts during recording, generation, playback and confirmation return to the prompt, clear pending confirmation, and leave unfinished generation out of history and memory. The playback loop uses roughly 20 ms write blocks and aborts the output stream on interruption. The Windows generation path closes the local Ollama client when the console wait is interrupted. A confirmed side effect with no returned result is reported as unknown. The 300 ms playback target and Ollama stop behavior still require live Windows measurement.

## Comparison status

Ollama's API supports `think: false` for models advertising thinking. Nova sends it for those models, including for constrained routing and recall labels, and leaves the field omitted for other models. The harness records the setting used. A real Qwen response confirming the setting is **not run** because the Cloud environment has no reachable Ollama service.

Two-model quality, response time, peak VRAM and the Windows voice and interruption measurements are **not run**. Keep the current Gemma default pending a direct comparison on the laptop. The source default is unchanged.

A Linux Cloud smoke test measured **1.451 s** median to Piper's first synthesized chunk across two fixed prompts using the bundled LibriTTS voice. No speaker output was involved. Whisper transcription was **not run** because the local model cache was empty. This Piper sample is separate from the Windows comparison.
