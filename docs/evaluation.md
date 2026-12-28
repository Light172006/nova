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

Injecting `KeyboardInterrupt` into generation, speech, and recording separately caused the current CLI to exit after the first prompt in each case. This reproduced the behavior through the CLI using test doubles. The physical Windows Ctrl+C path and stop latency are **not run**. The baseline generation request waited for a non-streaming response. The current adapter streams local replies and collects them before display. Live Windows stop latency remains unverified.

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

The first Windows all-suites run used commit `68a0845`, Python 3.12.10, Ollama 0.40.8, and the RTX 4050 Laptop GPU with driver 610.88. Gemma 2 2B used Q4_0 with the same digest as the routing pilot. `think` was omitted, and no thinking chunks were observed in its 11 measured generation streams.

| Gemma 2 2B check | Measured result |
| --- | --- |
| Routing | 24/24 direct decisions and 13/18 classifier decisions matched the labels. |
| Recall | 16/16 correct, including 6 correct abstentions. |
| Coding | 9/10 matched the fixture. The remaining valid Python edit used `n > 0 or n == 0` in place of `n >= 0`, which is equivalent for ordinary numeric inputs. |
| Persona | All 90 replies completed across three conversations. Manual quality scores are pending. |
| Cold short, 1 sample | 2.368 s to first visible token, 3.462 s total, 21.92 generated tokens/s. |
| Warm short, 10 samples | 0.495 s median and 0.506 s p95 to first visible token. 1.472 s median and 1.795 s p95 total. 22.44 median generated tokens/s. |
| GPU placement | All 11 measured short runs reported CPU-only placement and 0 bytes of Ollama VRAM. Device-wide memory peaked at 1,753 MiB in each run, equal to the pre-request baseline. |
| Warm near-context | **Not run.** Token-count calibration did not converge. |
| Voice, two samples per component | Whisper transcription median 0.551 s. Piper first chunk median 1.272 s. Gemma voice-turn sum of component medians 3.295 s. Whisper misheard “notebook” on one fixture. |

`qwen3:1.7b` was missing from the laptop's Ollama inventory. Its quality, latency, VRAM, and live thinking behavior are **not run**. Ollama documents `think: false` for models that support disabling thinking. Nova records the setting it requests. A GPU-accelerated comparison followed in the second run below.

A Linux Cloud smoke test measured **1.451 s** median to Piper's first synthesized chunk across two fixed prompts using the bundled LibriTTS voice. No speaker output was involved. Whisper transcription was **not run** because the local model cache was empty. This Piper sample is separate from the Windows comparison.

## Windows GPU comparison

The second Windows run used the same code revision, Ollama version and laptop. Both models reported full GPU placement for all 11 measured short samples per model. The upload contained all 18 classifier, 16 recall, 10 coding and 90 unscored persona turns for each model.

| Measurement | Gemma 2 2B Q4_0 | Qwen3 1.7B Q4_K_M |
| --- | ---: | ---: |
| Classifier correct | 13/18 | 11/18 |
| Local intent sent to preview | 5/10 | 7/10 |
| External intent sent to chat | 0/8 | 0/8 |
| Recall correct | 16/16 | 12/16 |
| Correct abstentions when evidence was absent | 6/6 | 2/6 |
| Coding matched fixture | 9/10 | 8/10 |
| Cold short reply, first token / total, one sample | 3.204 / 3.408 s | 1.811 / 2.007 s |
| Warm short first token, median / p95 | 0.434 / 0.448 s | 0.415 / 0.448 s |
| Warm short total, median / p95 | 0.695 / 0.755 s | 0.579 / 0.602 s |
| Warm short generation, median | 92.82 tokens/s | 136.22 tokens/s |
| Ollama model VRAM | 2,074,429,358 bytes | 2,180,744,477 bytes |
| Peak device-wide VRAM across short samples | 4,067 MiB | 5,694 MiB |

The device-wide readings include other GPU use. Qwen's cold baseline was 3,545 MiB, compared with Gemma's 1,574 MiB. Treat model VRAM as the direct per-model comparison. Relative to the CPU baseline, Gemma's warm short median fell from 1.472 s to 0.695 s, and its generation throughput rose from 22.44 to 92.82 tokens/s. Qwen used `think: false`, and its 11 measured generation streams contained no thinking chunks. Its four recall misses were wrong-source picks in cases with no supporting evidence. Its two nonmatching coding cases included one syntax error.

The voice pass measured a Whisper median of 0.516 s and a Piper first-chunk median of 1.318 s over two samples each. The component medians sum to 2.529 s for Gemma and 2.412 s for Qwen. These sums exclude actual microphone capture and playback.

**Recommendation:** Keep Gemma 2 2B as the default. It scored better on this run's routing, recall and coding cases. Qwen is a faster option for short replies. Near-context calibration failed for both models, and manual persona scores and live Windows Ctrl+C stop timing remain unverified.

## Windows 4B comparison

The 4B run used commit `68a0845` and the same Windows laptop, driver and Ollama version as the smaller GPU comparison. Both models used Q4_K_M and reported full GPU placement for all 11 measured short samples each.

| Measurement | Gemma 3 4B | Qwen3 4B |
| --- | ---: | ---: |
| Classifier correct | 13/18 | 10/18 |
| External intent sent to chat | 0/8 | 8/8 |
| Local intent sent to preview | 5/10 | 0/10 |
| Recall correct | 16/16 | 11/16 |
| Correct abstentions when evidence was absent | 6/6 | 1/6 |
| Coding matched fixture | 9/10 | 10/10 |
| Cold short total, one sample | 7.001 s | 7.936 s |
| Warm short first token, median / p95 | 0.883 / 1.002 s | 0.557 / 0.981 s |
| Warm short total, median / p95 | 1.205 / 1.362 s | 3.991 / 4.446 s |
| Warm short generation, median | 62.17 tokens/s | 58.66 tokens/s |
| Generated tokens per warm short reply | 19 in every run | 200 in every run |
| Ollama model VRAM | 2,886,677,298 bytes | 3,877,571,133 bytes |

Qwen requested thinking off and neither model emitted thinking chunks in the measured streams. Qwen reached the 200-token output cap on every warm short prompt, which materially affects total reply time. Gemma's one coding mismatch again used `n > 0 or n == 0` in place of `n >= 0`. Each model completed all 90 persona turns, with manual scoring pending. Near-context calibration still produced no samples. The voice pass measured Whisper at 1.068 s and Piper first chunk at 0.591 s, both medians over two samples on this run.

Keep Gemma 2 2B as the default. Gemma 3 4B matched its measured routing, recall and coding counts and took 1.205 s versus 0.695 s median for warm short replies across the two runs. Qwen3 4B led the coding fixture, but routed all eight deferred external questions to chat and selected a source in five of six recall cases without evidence.

## Windows Gemma 2 9B run

The upload covered `gemma2:9b` Q4_0 at digest `ff02c3702f322b9e075e9568332d96c0a7028002f1a5a056e0a6784320a4db0b` using the same case data, laptop, Ollama version and benchmark revision as the smaller runs.

| Measurement | Gemma 2 9B |
| --- | ---: |
| Deferred classifier correct | 17/18 |
| Local intent sent to preview | 1/10 |
| External intent sent to chat | 0/8 |
| Recall correct | 16/16 |
| Correct abstentions when evidence was absent | 6/6 |
| Coding matched fixture | 10/10 |
| Cold short first token / total, one sample | 5.945 / 9.092 s |
| Warm short first token, median / p95 | 0.711 / 1.339 s |
| Warm short total, median / p95 | 4.264 / 7.568 s |
| Warm short generation, median | 6.88 tokens/s |
| Ollama model VRAM | 0 bytes in all 11 measured short samples |

Ollama reported CPU-only placement for every measured short sample. Gemma 2 9B made four fewer classifier errors than Gemma 2 2B and matched one additional coding fixture. Recall was unchanged. Its median warm short reply took 4.264 s on CPU, compared with 0.695 s for Gemma 2 2B on GPU and 1.472 s for that model's earlier CPU baseline. Keep Gemma 2 2B as the default for interactive use. Gemma 2 9B can be evaluated further where classifier accuracy takes priority over response time.

Near-context calibration again produced no samples. The upload did not include a Qwen3 8B run or 9B voice or persona results.

## v0.1 regression checks

Use the original `recall` and `coding` suites for comparison with the historical scores. Additional suites use separate case files and the same JSONL and Markdown report formats.

```powershell
python -m evaluation --models gemma2:2b --suite routing recall restart coding edits turns performance
python -m evaluation.recall_benchmark
```

- `restart` needs the memory dependencies and locally installed `all-minilm`. A child process saves synthetic turns in temporary Chroma storage and exits. A fresh session reopens that store and asks through the production router. A tentative answer counts as a miss.
- `edits` adds two multi-line changes and two invalid requests. Expected rejection requires the specified error and unchanged file bytes.
- `turns` measures elapsed time from text input to the full reply, and separately from a synthetic WAV through transcription, routing, reply generation and the first nonempty synthesized chunk. It excludes microphone capture, playback and adapter initialization. Voice samples require cached assets. Component sums under `voice` are estimates.
- Near-context calibration uses a bounded search over padding length. A measured sample must occupy at least 80% of context and leave room for the configured output. A probe can report its prompt count without producing visible text. A timed reply still requires visible output.

### Synthetic recall performance

The isolated Linux checks used Python 3.12.16, temporary Chroma storage, deterministic 384-dimensional vectors and a common vocabulary across records. Each run loaded metadata once, then measured one first lookup and four warm lookups. Times include vector search and ranking. Embedding inference, model selection and user data were excluded.

| Records | Metadata before / after (ms) | First lookup before / after (ms) | Warm median before / after (ms) |
| ---: | ---: | ---: | ---: |
| 1,000 | 14.30 / 14.39 | 11.58 / 11.70 | 11.29 / 4.24 |
| 10,000 | 185.55 / 175.10 | 139.98 / 145.13 | 104.54 / 48.44 |
| 50,000 | 2,908.35 / 2,650.26 | 569.37 / 693.40 | 574.14 / 292.69 |

The [initial run](https://github.com/Light172006/nova/actions/runs/52175735704) and [cached run](https://github.com/Light172006/nova/actions/runs/52176213666) ran on separate hosted workers during the regression tests. The first ranking builds the per-session term cache. Repeated queries were faster at all three sizes, with a higher first-query cost and additional memory usage. The 50,000-record warm median still exceeds 100 ms. Windows hardware and model latency require a separate run.
