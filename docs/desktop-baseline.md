# NOVA desktop milestone 01: baseline and fixtures

**Current Windows evidence** — See the [closure review and acceptance matrix](desktop-closure.md). It supersedes earlier status and recommendations below. The warm short-prompt comparison passed. Two [disconnected launches](desktop-network.md) passed. Runtime traffic remains open. Real cross-session verification is deferred under D3.

## User-provided Windows run

The user supplied `performance-2xhzqmlo/summary.md` and `results.jsonl`; copies are preserved under ignored `evaluation/results/user-provided-performance-2xhzqmlo/`. The recorded run was on Windows 11 build 26300, RTX 4050 Laptop GPU with driver 610.88, Ollama 0.40.8, and source commit `980082d40d429d29d72bd2c5585de4a2a5009e91`. The model was `gemma2:2b`, digest `8ccf136fdd5298f3ffe2d69862750ea7fb56555fa4d5b18c04e3fa4d82ee09d7`, Q4_0, with 8192 context tokens and a 200-token output limit.

One cold short, 20 warm short, and 20 warm near-context samples were measured. Cold first token was 4.950 s; warm short first-token median/p95 was 0.4872/0.5072 s and throughput median 22.99 tokens/s; warm near-context first-token median/p95 was 66.4/71.0 s and throughput median 9.858 tokens/s. Every raw sample reports `cpu_only: true` and `size_vram_bytes: 0`; device-wide GPU readings do not establish GPU inference. This is one complete harness run, not the three cold runs requested by the procedure, and does not establish an RTX inference baseline. Do not interpret GPU deltas as model VRAM.

A test-only isolated benchmark helper at ignored `desktop/.cache/isolated_baseline.py` copied the installed model's manifest and blobs into an isolated model directory, verified the copied digests, rewrote the hard-coded loopback endpoint only in a disposable copy of the evaluation code, and started a private server in a Windows kill-on-close job. The installed model used a wrapper manifest, so the private copy used its verified nested manifest whose digest matches the supplied run. The helper checked that the listener belonged to that server before making requests. The helper is not part of the application and does not establish the milestone 03 service design.

On 2026-12-30, three full isolated runs each measured one cold short, 20 warm short and 20 warm near-context samples using the same Gemma digest and settings. Ollama reported 2,074,429,358 bytes in VRAM in every measured sample, with neither CPU-only nor partial CPU placement. The shared Ollama service had no resident models when inspected and was not sent unload requests. After the private job closed, the private server and its listener were absent and the shared service was still running. Raw JSONL and per-run summaries are under ignored `evaluation/results/isolated-windows-baseline/evaluation/results/`; the derived `evaluation/results/isolated-windows-baseline/summary.json` retains per-trial figures. Device-wide NVIDIA readings include other workloads and do not isolate the model or establish paired desktop overhead.

| Trial | Cold first token s | Cold device VRAM before / peak MiB | Warm short first-token median / p95 s | Warm short median tokens/s | Near-context first-token median / p95 s | Near-context median tokens/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 3.340 | 2262 / 4751 | 0.522 / 0.530 | 90.56 | 2.133 / 2.236 | 70.10 |
| 2 | 3.349 | 2255 / 4742 | 0.524 / 0.529 | 92.38 | 2.076 / 2.201 | 65.10 |
| 3 | 3.338 | 2254 / 4741 | 0.527 / 0.547 | 92.22 | 1.988 / 2.093 | 71.39 |

These GPU runs supersede neither the supplied CPU-only evidence nor the later paired headless-versus-desktop test. They establish a headless baseline for this isolated verification configuration, not the performance of an owned production desktop service.

## Scope and status

The remainder of this section records the earlier Linux handoff; its statements about pending Windows measurements are historical and are superseded by the Windows evidence above where applicable. Inspection and Linux checks used commit `980082d40d429d29d72bd2c5585de4a2a5009e91` on `main`, initially clean. That environment was Linux x86-64, kernel 6.18.64, glibc 2.41, Python 3.12.14; it was not the target laptop. No models were downloaded and no global service was changed in that earlier work.

The isolated core environment installed `requirements-core.txt` only; key resolved versions were Pydantic 2.14.4, httpx 0.29.0, PyYAML 6.0.5 and tree-sitter 0.25.2. Requirements use ranges, not a lockfile, so future installations may resolve differently. The separate test environment used the CI web and memory requirements plus pytest; see regression results below.

## Execution path

`python -m nova --text` (`nova/__main__.py`) loads YAML and dotenv through `nova/settings.py`, creates `ModelManager`, `ChatSession`, and `Orchestrator`, then sends each input to `Orchestrator.respond`. Routing in `nova/orchestrator.py` handles slash commands, clocks and other deterministic paths; `/chat` leads to `ChatSession.respond`, while ambiguous inputs can use `LocalChat.is_conversational` when both web permissions are enabled. The session assembles persona and bounded context, optionally retrieves memory, calls the lazy `ModelManager.chat` adapter (`LocalChat`), and commits successful conversation turns. `LocalChat` checks `/api/show`, then streams `/api/chat`; the CLI receives a collected `AgentResponse`, not incremental text. `agents/chat/agent.py` delegates to the same CLI. Coding and source selection use structured local model calls. Web research is separately routed to `agents/web/agent.py`, a lazily created Gemini agent and its tools; existing explicit `/web` dispatches immediately when permitted. Automation and some profile paths also execute immediately today. These paths are existing behavior, not evidence that the planned authorization gate is satisfied.

## Endpoint, client and configuration inventory

| Caller | Endpoint / transport | Purpose |
| --- | --- | --- |
| `nova/ollama.py` | `POST http://127.0.0.1:11434/api/show` | Check installed local model before requests; reject reported remote models. |
| `nova/ollama.py` | `POST .../api/chat` | Stream ordinary replies; non-streaming structured classification, source selection and coding proposals. |
| `nova/ollama.py` | `POST .../api/embed` | `all-minilm` embeddings; `agents/chat/memory.py` imports `embed` directly for stores and queries. |
| `evaluation/__main__.py` | `GET .../api/version`, `GET .../api/tags` | Version, inventory, model digest and quantization. |
| `evaluation/performance.py` | `GET .../api/ps`, `POST .../api/chat` | Residency and size/VRAM; explicit `keep_alive=0` unload for cold sample. Generation also uses `LocalChat` and `/api/show`. |
| `agents/web/tools` | Tavily SDK, Wikipedia API, arbitrary validated public HTTP(S) pages | Optional research. Uses Tavily/requests and httpx; page fetch validates public addresses and redirects. `ModelManager.web` uses the Gemini SDK through LangChain. |

The local adapter uses httpx with `trust_env=False`, redirects disabled, a 180-second timeout and 5-second connect timeout. Windows uses a dedicated client/thread for interruptible waiting. Evaluation inventory and residency create their own httpx clients/requests with the same proxy and redirect restrictions. The local address and diagnostic text are hard-coded in `nova/ollama.py`; the evaluation modules separately hard-code the same port. Nova does not configure this endpoint through an environment variable. Ollama's own service configuration is external to Nova. The embedding model name is also fixed in code.

`load_settings` reads `config/config.yaml` or defaults, plus repository `.env` via `load_dotenv` (existing process environment takes precedence). Relevant environment inputs include `GEMINI_API_KEY`, `TAVILY_API_KEY`, `NOVA_TIMEZONE`, and Windows `SystemRoot` for shutdown. Optional third-party SDKs can have additional environment behavior. Do not capture environment values or credentials in benchmark artifacts. Defaults: `gemma2:2b`, context 8192, max output 200, coding max 1024, memory/web/cloud/automation/activity/profile off; generation uses temperature 0.8 and top-p 0.9. The performance harness constructs `Settings(local_model=...)` from defaults; it does **not** load private YAML. Record any intended deviations explicitly rather than assuming CLI config applies.

Core dependencies are Pydantic, python-dotenv, PyYAML, httpx, tzdata and tree-sitter with C/C++ grammars. Optional groups in `requirements-web.txt`, `requirements-memory.txt`, `requirements-voice.txt`, and `requirements-automation.txt` support their respective features; voice and memory imports are lazy. No React, Tauri, Rust, or other desktop package is needed for CLI text mode.

## Observed checks

- Core-only venv: `/chat Hello` produced `Synthetic reply.` through a temporary loopback fake implementing `/api/show` and `/api/chat`, then exited 0. No optional or desktop dependencies were installed in that venv. With no fake or real service, the same CLI returned the expected connection error and exited cleanly. This verifies integration with a fake, not inference on a real model.
- Ollama executable and `nvidia-smi` were absent; TCP connection to `127.0.0.1:11434` was refused. Installed model names, digests, actual quantization and Ollama version are **unknown**, not an empty inventory.
- `python -m evaluation --models gemma2:2b --suite performance --runs 20` produced 0/1 cold, 0/20 warm short and 0/20 near-context measurements, all `not run` due to inventory `ConnectError`. No GPU memory, latency or throughput was measured. `evaluation/results/` is git-ignored; the generated run is `performance-ff_hej85` in this workspace.
- Regression suite: **391 passed, 1 warning in 19.91 s** on Linux with pytest 9.2.0. The warning reports optional PySocks missing from urllib3; no test failed. Command: `ANONYMIZED_TELEMETRY=false HF_HUB_OFFLINE=1 PYTHONPATH=/workspace/nova-test-guard /workspace/nova-baseline-venv/bin/python -m pytest -q --tb=short`. The temporary `sitecustomize.py` guard matches `.github/workflows/` CI: it denies Internet socket connect/send and DNS lookups. The test venv contained `requirements-web.txt`, `requirements-memory.txt` and pytest (including their core dependencies); no optional voice or Windows automation packages. Linux results do not validate Windows-specific paths or physical devices.

## Target Windows reproduction (pending)

On the actual target laptop, use a trusted PowerShell session at the same commit. Record the Windows version, power mode, display scaling and refresh rate, GPU assignment, background workloads, available disk and memory, driver, and running Ollama version. Use only an already-installed local model; do not pull it implicitly. Record the following output without environment variables or private prompts:

```powershell
git rev-parse HEAD
py -3.12 --version
ollama --version
ollama list
nvidia-smi --query-gpu=name,driver_version,memory.total,memory.used --format=csv
(Invoke-RestMethod http://127.0.0.1:11434/api/tags).models | Select-Object name, digest, details | Format-List
Invoke-RestMethod http://127.0.0.1:11434/api/ps | ConvertTo-Json -Depth 8
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:11434/api/show -ContentType 'application/json' -Body '{"model":"gemma2:2b"}' | ConvertTo-Json -Depth 8
```

Review model metadata before sharing it. `ollama list` often truncates digests; `/api/tags` supplies full values. Record the model digest, quantization, context and output settings along with raw artifacts. A missing service, model, NVIDIA utility or counter is a pending check, not a zero measurement. Install prerequisites only through an explicit user-approved preparation step.

From an environment with `requirements-core.txt` installed, use the checked-in non-sensitive `evaluation/cases/performance-v1.json` and run:

```powershell
python -m evaluation --models gemma2:2b --suite performance --runs 20
```

The harness writes an ignored `evaluation/results/performance-*` directory containing `summary.md` and `results.jsonl`. Preserve those files and the exact resolved dependencies (`python -m pip freeze`) with the machine record. It collects one cold short sample, 20 warm short and 20 warm near-context attempts, first visible token and wall time, server token counts/durations and generated tokens/s; it samples device-wide NVIDIA memory and reports `/api/ps` model residency and placement. Its 50 ms wait is between separate `nvidia-smi` calls, not a guaranteed sampling interval; peak memory can be missed and device-wide deltas include other processes. Near-context calibration may fail and must be reported as such. p95 is nearest-rank when at least 10 samples are measured. Repeat the full run three times for three cold samples and retain each raw run; do not pool dissimilar workloads without reporting them separately.

**Before running:** the cold sample unloads `gemma2:2b` on the service at `127.0.0.1:11434`. Coordinate with other users and workloads and run only when that disruption is acceptable. The harness does not yet target a dedicated desktop-owned service and cannot establish desktop overhead, stop latency, WebView cost, or job cleanup. Later paired headless/desktop acceptance requires the same model digest, settings and workload, alternating modes on AC power, as well as the additional lifecycle and VRAM checks in the plan.

## Milestone 02 blockers and open gates

- Target Windows baseline, installed model digest, real GPU placement, latency and VRAM remain unmeasured; shell budget comparisons have no current paired reference.
- Windows preflight and toolchain availability (Node LTS, Rust MSVC, C++ Build Tools, Windows SDK and WebView2) are unverified. Empty-shell cost, offline repeat launch, path-with-spaces and duplicate-window behavior require Windows tests.
- The performance harness uses the shared fixed-port service and can unload its selected model. Endpoint injection and isolated service ownership belong to milestone 03; do not treat this harness as proof of isolation.
- Existing source dependencies are range-based; reproducible desktop toolchain/dependency locks and licensing still need to be established at their applicable milestones.

## Follow-up verification

The follow-up environment remains Linux, not the target Windows laptop. No new model inventory, latency, throughput, GPU placement or VRAM samples were obtained. The 391-test core regression suite was rerun with the same offline guard and passed in 18.00 s with the same optional PySocks warning. Windows hardware evidence and the milestone 01 acceptance gate remain **NOT TESTED**. See [the verification report](desktop-verification.md) for the current decision and commands.
