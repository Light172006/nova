# Milestones 01 and 02: verification report

Milestone 01 is accepted. Milestone 02 is accepted with the D2 development exception. The user approved D1, D3, D4 and D5 on their proposed timelines. See the [targeted D2 investigation](desktop-network.md) for offline verification, unresolved runtime traffic and required reassessment.

**Current Windows evidence** — See the [closure review and acceptance matrix](desktop-closure.md). It supersedes earlier status and recommendations below. The warm short-prompt comparison passed. Two [disconnected launches](desktop-network.md) passed. Runtime traffic remains open. Real cross-session verification is deferred under D3.

## Short-prompt latency follow-up

This follow-up supersedes the earlier statement that the cause was unknown. On this Windows host, staged diagnostic measurements put the median local model check at approximately 242–256 ms and the subsequent time to first streamed content at approximately 261–284 ms. Each operation constructed an HTTPX client and repeatedly loaded the TLS certificate bundle. In a separate 30-sample alternating microbenchmark, default client construction took 212.24 ms median and 220.49 ms p95; construction using a cached equivalent TLS context took 0.45 ms median and 0.93 ms p95. The cached context requires certificate validation, checks hostnames, and loaded 113 CA certificates. Raw measurements are in ignored `evaluation/results/isolated-windows-baseline/tls-context-micro.json` and `latency-stage-diagnostic.jsonl`. This identifies substantial avoidable client-side latency, but does not establish the cause of every remaining shell/headless difference or outlier.

`nova/ollama.py` now caches the verifying TLS context and creates one fresh local HTTP client per generation, reusing it for the required local-model check and stream. Model checks still run for each generation, remote models are rejected, environment proxies and redirects remain disabled, and responses and owned clients are closed on completion or interruption. Caller-supplied clients do not replace the independent local-model check. `certifi` is declared directly in `requirements-core.txt`. Windows regression tests passed: **401 passed**, with one optional PySocks warning, using the isolated Python environment with telemetry disabled and Hugging Face offline mode. Additional tests cover certificate verification, fresh clients, remote-model rejection, caller-supplied clients and interruption cleanup.

A diagnostic run also compared the default WebView2 configuration with GPU acceleration disabled only for the test process. The relative short-prompt p95 changes were inconsistent; disabling acceleration did not reliably resolve the difference. No rendering configuration was changed in the product.

The actual implementation was measured on a private Ollama server and private verified Gemma 2 2B model copy, using the same short and near-context prompts and settings as the earlier paired comparison. Each of three cycles included 20 warm samples per shape and mode, with visible static shell and headless blocks alternated; all 240 samples reported full GPU model placement. The tested Python source SHA-256 was `E87551CCAC9F4B5106D4E55F1A6D7848FC646D6D36D0797E4DCB6F1E93D61926`; the unchanged shell executable SHA-256 was `F383990EF91669B66E428FEC582E89836FC578F9458ABE4B37E6E4CABD088FC9`. P95 uses nearest rank, so with 20 samples it is the 19th ordered value and excludes the maximum.

| Cycle | Shape | First-token p95 headless / shell ms | P95 difference | Median throughput loss | Device-wide median VRAM difference MiB |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | short | 74.7 / 75.4 | +0.91% | -0.82% | 47 |
| 1 | near-context | 1583.1 / 1682.7 | +6.29% | 1.31% | 49 |
| 2 | short | 74.5 / 76.0 | +2.02% | 0.99% | 54 |
| 2 | near-context | 1608.3 / 1613.9 | +0.35% | 1.07% | 51.5 |
| 3 | short | 72.4 / 75.4 | +4.16% | 0.37% | 52 |
| 3 | near-context | 1685.6 / 1679.1 | -0.39% | 0.72% | 52 |

All measured paired p95 differences were below the proposed 10% threshold and median throughput losses below 5%. A `pip check` overlapped part of cycle 1's shell near-context block and could have affected that block; it did not overlap that cycle's short-prompt block. Short-prompt maximum first-token times were 347.8/614.4, 536.2/545.4, and 460.6/480.5 ms headless/shell across the three cycles, showing that the small-sample p95 omits substantial outliers. Raw samples and summary are in ignored `evaluation/results/isolated-windows-baseline/latency-reuse-paired.jsonl` and `latency-reuse-paired-summary.json`.

A separate short-prompt confirmation removed per-sample NVIDIA polling. Its headless/shell p95 values were 70.9/82.3 ms (+16.11%), 72.5/77.6 ms (+7.05%), and 75.4/83.0 ms (+10.08%). Median throughput losses were -1.03%, 0.91%, and 0.49%. Its maximum first-token times were 77.3/365.6, 459.3/425.6, and 132.8/354.4 ms. Each mode again used 20 samples per cycle, all reporting full GPU placement. Thus the absolute latency improved markedly, but the relative 10% limit was not consistently met in this confirmation; more investigation and larger samples are needed. Raw results are in ignored `evaluation/results/isolated-windows-baseline/latency-reuse-no-sampler.jsonl` and `latency-reuse-no-sampler-summary.json`.

The test service was job-contained and stopped afterward. Checks of the shared service and periodically discoverable other services found no resident external model during these runs; monitoring was sampled, not continuous. No shared-service model unload was requested. At final inspection only the existing shared Ollama process remained, its inventory reported zero resident models, and no NOVA host process remained. Device-wide VRAM differences include other applications and cannot establish compositor-attributed peak usage. The comparison uses a static shell, not a future integrated worker, audio, or later UI modes.

A fresh Windows session enumeration found only session 0 (services) and session 1 (console, Debjit). No second interactive session was available, so real same-user cross-session behavior remains unverified. The earlier no-local-owner case was a simulation. The earlier native same-session focus and crash-recovery results below remain applicable to the unchanged shell executable. **Recommendation: REQUEST CHANGES** for inconsistent relative short-prompt p95 confirmation and outliers; actual cross-session verification, compositor-attributed GPU limits, and later integrated-mode acceptance also remain open.

## Windows single-instance follow-up

For the subsequent verification request, Windows Terminal Services enumeration reported session 0 (services) and one interactive session, session 1 (`JARVIS\Debjit`, console). No second session for that user was available, so no real cross-session behavior is claimed. The earlier no-local-owner test remains a simulation.

The new-host measurement environment was Windows 11, Lenovo model 83JC, 25,439,199,232 bytes physical RAM, RTX 4050 Laptop GPU with NVIDIA driver 610.88 and 6141 MiB total, 1920×1080 at 144 Hz, Balanced power plan, and battery status 2 (external power). The tested release SHA-256 was `F383990EF91669B66E428FEC582E89836FC578F9458ABE4B37E6E4CABD088FC9`. New measurements use ignored `desktop/.cache/new-host-hardware-trials/`, separate from the old-host data. Per-process GPU counters and device-wide readings have different attribution limits.

Three new-host trials each sampled idle and minimized operation for more than 300 seconds between first and last process samples. CPU sums host and identified WebView2 descendant CPU time and divides by elapsed time and 16 logical processors. Private memory is the sampled sum for that process tree; GPU process memory is the sampled sum of Windows dedicated-memory counters across reported adapters. Device-wide GPU utilization and memory include unrelated activity. Raw CSVs, event times, and `summary.json` are in the ignored trial directory.

| Trial | Phase | Span s | CPU % | Private median / sampled peak MiB | Process GPU median / sampled peak MiB | Device GPU memory median / peak MiB | Device GPU utilization mean / p95 % |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | idle | 303.24 | 0.0077 | 176.03 / 180.55 | 48.30 / 48.30 | 1580 / 1647 | 4.89 / 13 |
| 1 | minimized | 302.92 | 0.0035 | 175.52 / 176.55 | 48.29 / 48.29 | 1557 / 1606 | 9.58 / 23 |
| 2 | idle | 303.10 | 0.0052 | 174.78 / 178.61 | 48.29 / 48.30 | 1556 / 1605 | 5.01 / 13 |
| 2 | minimized | 303.02 | 0.0019 | 174.28 / 176.13 | 48.29 / 48.29 | 1560 / 1607 | 10.16 / 23 |
| 3 | idle | 303.12 | 0.0055 | 174.78 / 179.36 | 48.29 / 48.30 | 1561 / 1607 | 4.77 / 12 |
| 3 | minimized | 303.01 | 0.0026 | 174.42 / 175.28 | 48.29 / 48.29 | 1562 / 1610 | 9.59 / 23 |

The observed CPU values meet the proposed idle (≤1%) and minimized (≤0.5%) shell-only thresholds, and sampled steady private memory is below 350 MiB. The 5-second process sampling starts after startup and cannot certify the 450 MiB startup/peak limit. Per-process GPU samples are coarse and omit compositor attribution, so they do not by themselves establish the ≤150 MiB steady/≤250 MiB peak added-UI VRAM gate. Device-wide GPU readings are noisy and do not establish added GPU load. The process-ID sets at the first and last sample matched in every phase. The per-process GPU sampler logged one invalid counter sample between trials, after trial 1 closed; it recovered and logged no errors within measured phases. Each stopped NVIDIA logging process left one truncated final CSV row; the summarizer discarded those malformed rows and retained the raw files. Buffered post-close NVIDIA data was not retained for these long trials; separate cleanup checks follow. All three hosts exited within 15 seconds of a close request, and the tracked process IDs were absent at each subsequent 15-second check.

Three separate short cleanup checks then sampled device-wide GPU memory directly before and after normal shell closure, with no shared Ollama model resident at each start. The ten prelaunch samples had median 1494 MiB in all three checks and ranges of 1487–1495, 1490–1494, and 1486–1494 MiB. The last post-exit readings at 14.15, 14.09, and 14.06 seconds were 1490, 1494, and 1492 MiB, respectively: differences of -4, 0, and -2 MiB from their prelaunch medians. Every recorded post-exit reading at approximately 1, 5, 10, and 14 seconds was within 100 MiB of its prelaunch median. These are device-wide snapshots, not compositor-attributed or continuous readings, and do not establish model-loaded cleanup. Raw readings are retained in ignored `desktop/.cache/new-host-hardware-trials/closure-gpu.csv`.

An additional test-only comparison alternated headless and visible static-shell blocks on a private Ollama server with a private verified copy of the supplied Gemma 2 2B digest. Each of three cycles measured 20 warm short and 20 warm near-context prompts in each mode, using the same synthetic prompts, settings and 8192-token context; block order was reversed for cycle 2. All 240 samples reported full GPU placement. The shared service was checked before and after every sample, and discoverable local Ollama servers were inspected periodically; no resident other-service model was observed. The private server was contained in a kill-on-close job and was gone afterward. Monitoring is sampled and cannot rule out a transient undiscovered external service. No request to unload a model was sent to the shared service.

| Cycle | Shape | Median throughput loss with shell % | First-token p95: headless / shell s | First-token p95 regression % | Device-wide median VRAM difference MiB |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | short | 0.09 | 0.572 / 0.681 | 19.03 | 68 |
| 1 | near-context | 0.90 | 2.233 / 2.313 | 3.58 | 65 |
| 2 | short | 1.08 | 0.549 / 0.664 | 20.87 | 54 |
| 2 | near-context | -0.34 | 2.102 / 2.277 | 8.35 | 52 |
| 3 | short | 0.13 | 0.547 / 0.719 | 31.42 | 52 |
| 3 | near-context | 0.30 | 2.155 / 2.245 | 4.19 | 52 |

Short-prompt p95 exceeded the proposed 10% regression limit in all three cycles, while the observed median throughput changes stayed within the proposed 5% loss limit. The cause is not established: the timed first-token measurement includes client work and the NVIDIA polling instrumentation, not only Ollama's prompt evaluation. The largest sampled whole-device GPU memory was 4115 MiB, leaving 2026 MiB of the reported 6141 MiB at that sampled point; this is not a continuous reserve guarantee. The 52–68 MiB device-wide median differences include other GPU activity and do not establish compositor-attributed peak overhead. This is a static-shell test, without the future desktop worker, audio, or other later modes, and cannot satisfy their paired acceptance gate. Raw samples and a derived summary are retained in ignored `evaluation/results/isolated-windows-baseline/new-host-paired.jsonl` and `new-host-paired-summary.json`.

To investigate instrumentation, a separate private-server diagnostic repeated only the short prompts in three alternating cycles without the per-sample NVIDIA polling thread. Each mode had 20 samples per cycle, and every sample reported full GPU placement. Headless versus shell first-token p95 values were 0.524 / 0.553 seconds (+5.50%), 0.530 / 0.736 seconds (+38.86%), and 0.536 / 0.591 seconds (+10.22%). Median throughput losses were -1.74%, 0.42%, and 0.15%, respectively. Removing the polling thread did not consistently eliminate the p95 regression; the cause remains unresolved. This diagnostic did not collect device GPU memory and is not a replacement for the complete paired gate. Its ignored raw and derived files are `evaluation/results/isolated-windows-baseline/new-host-no-sampler.jsonl` and `new-host-no-sampler-summary.json`. The private server and test windows exited afterward; the shared service was still running and reported no resident models at the final check.

The Windows host now uses the SID-scoped global mutex and protected session-local PID record described in [desktop-single-instance-design.md](desktop-single-instance-design.md). This replaces the session-local plugin on Windows; the plugin remains the non-Windows fallback. The implementation checks the owner and protected DACL on both objects, validates the recorded process SID, session, executable digest and window PID before direct same-session focus, and fails closed on verification or access errors. It does not send arguments or window messages across sessions. The same-user trust limitation and version-mismatch behavior are documented in the design.

The Windows release executable was rebuilt with `setup.bat -Prepare`; SHA-256: `F383990EF91669B66E428FEC582E89836FC578F9458ABE4B37E6E4CABD088FC9`. `cargo fmt --check`, `cargo check --locked`, and `cargo test --locked` passed; the Rust test target contains zero unit tests. The native integration suite `tests/windows_desktop_instance.ps1` passed on that release:

- Same-session duplicate restored and focused a minimized primary; an identical executable copied to a path with spaces did the same. A modified executable image was rejected with a different-build message.
- Five near-simultaneous starts left one primary, with no secondary error dialogs in that run.
- A forced termination after window startup and terminations at 0, 100, and 500 ms during startup were followed by successful new primaries.
- A pre-created global mutex with an unexpected DACL, a pre-created local owner record, a local record with an unexpected DACL, and a correctly protected record pointing at another executable were rejected. A new primary started after the test objects were removed.
- A valid global object with no local owner record produced the switch-session-or-retry message. This was a **simulation**, not a test involving two Windows sessions.

No actual separate-session test, different-user isolation test, foreground-denial test, exhaustive startup-race test, or independent security review was performed. The PID record is writable by same-user processes, which are within the stated trust boundary. A different build cannot activate the running window and is told to select it manually. An earlier intermediate-build recovery test observed a process that did not exit promptly after an immediate close request. On the final release, three additional trials sent a close request immediately when the window appeared and each host exited within 15 seconds; this does not rule out every startup timing. No NOVA or NOVA-profile WebView2 processes were found in the final cleanup check.

The historical shell resource measurements further below were collected before the native instance implementation; the newer measurements above apply to the current release. Actual cross-session behavior, exhaustive startup/early-close behavior, compositor-attributed GPU budgets, and later owned-worker performance remain open. See the short-prompt latency follow-up above for subsequent investigation and current recommendation.

## Windows follow-up, 2026-12-30

The remote `feat/nova-desktop-foundation` was checked out at `59e9665aafe71cccd528e3193f6137d285f8a70d`. The following are target-machine observations, separate from the historical Linux report below. Acceptance remains **BLOCKED** pending the remaining native build and runtime checks.

The user later supplied a Windows Gemma 2 2B run: one cold and 20 warm samples for each prompt shape. All 41 performance rows report CPU-only placement and zero model VRAM. The exact digest and measurements are recorded in [desktop-baseline.md](desktop-baseline.md); the supplied raw files are preserved under ignored `evaluation/results/user-provided-performance-2xhzqmlo/`. This is one run and is not evidence of GPU inference or the three-cold-run procedure.

The first longer shell trial sampled the existing release binary for about five minutes idle and five minutes minimized. Its first-to-last process sample span was 295.4 seconds per phase. Observed aggregate CPU was 0.1283% idle and 0.0026% minimized; median/peak private memory was 207.47/249.77 MiB idle and 207.81/208.52 MiB minimized. Median/peak working set was 371.02/376.52 MiB idle and 373.31/374.05 MiB minimized. Device-wide GPU memory median/peak was 2324/2452 MiB idle and 2360/2586 MiB minimized; GPU utilization mean/p95 was 7.57%/23% idle and 8.98%/22% minimized. Those device-wide readings include unrelated activity and are not attributable to NOVA. Process tree sampling was approximately five-second intervals; raw files are under ignored `desktop/.cache/hardware-trials/`. A per-process GPU sampler began only during the minimized phase, so GPU attribution for the first idle phase is missing. These results are for the original session-local plugin, not a revised implementation.

The trial script initially sent `CloseMainWindow` after minimization; Windows selected the plugin's blank helper window, not the NOVA window, so the host was still running after 15 seconds. Inspection identified the actual minimized NOVA window, and a separate `WM_CLOSE` to that window exited the host within 15 seconds. The original 15-second cleanup test was therefore invalid, not evidence of a normal NOVA-window close failure. Subsequent trial code retains and closes the actual NOVA window handle.

Three trials of the existing Windows release shell have now been recorded. The process samples span approximately 295–298 seconds per phase, just short of the full five-minute sampling interval. Below, private memory is the median and observed peak for the host and identified WebView2 descendants; CPU is their summed CPU-time delta divided by elapsed time and 16 logical processors. Per-process GPU memory is a coarsely sampled sum of Windows dedicated-memory counters across reported adapters, not a compositor-inclusive paired delta. `desktop/.cache/hardware-trials/summary.json` and the CSV files retain the measurements.

| Trial | Phase | CPU % | Private median / peak MiB | Process GPU median / peak MiB | Device GPU memory median / peak MiB | Device GPU utilization mean / p95 % |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | idle | 0.1283 | 207.47 / 249.77 | unavailable | 2324 / 2452 | 7.56 / 23 |
| 1 | minimized | 0.0026 | 207.81 / 208.52 | 51.64 / 51.64 | 2360 / 2586 | 9.02 / 22 |
| 2 | idle | 0.0676 | 210.70 / 246.28 | 74.62 / 84.59 | 2310 / 2462 | 6.35 / 21 |
| 2 | minimized | 0.0056 | 211.40 / 212.03 | 74.61 / 74.61 | 2310 / 2343 | 5.15 / 18 |
| 3 | idle | 0.0148 | 177.77 / 181.50 | 52.08 / 52.08 | 2309 / 2338 | 3.84 / 13 |
| 3 | minimized | 0.0039 | 177.58 / 178.68 | 52.08 / 52.08 | 2331 / 2511 | 4.93 / 18 |

The observed CPU and private-memory values fall below the proposed shell-only thresholds, but the sampling duration is slightly short and this is the old host. Do not mark the performance gate passed. The per-process GPU sampler started late in trial 1 and terminated with an invalid Windows counter sample near the end of trial 3. Its samples do not include compositor attribution, and device-wide readings include unrelated workloads. The paired headless-versus-desktop GPU and inference budgets remain unverified. Trials 2 and 3 sent `WM_CLOSE` to the retained NOVA window handle and the host exited within 15 seconds; trial 2's tracked process IDs were absent at a subsequent check, without an exact child-exit timestamp.

Three isolated GPU headless benchmark runs completed after the shell trials. The private model and server were isolated from the shared Ollama service; each run measured 1/1 cold, 20/20 warm short, and 20/20 warm near-context samples, all reporting full GPU placement. Results and limitations are recorded in [desktop-baseline.md](desktop-baseline.md). The private server and listener were absent after its job closed; the shared service remained running and reported no resident models.

In the earlier same-session duplicate test of the **original plugin**, the primary was minimized, the duplicate exited within 15 seconds, the original was restored and observed in the foreground, and one matching host remained. The actual NOVA window then closed within 15 seconds. This did not establish cross-session uniqueness, authenticated activation, concurrency, or crash recovery. The normal cached launcher also displayed a NOVA window inside the network-restricted execution sandbox with the shared Ollama inventory unavailable; this is not proof that the WebView2 process tree was fully offline. The later Windows implementation and its tests are recorded above.

A separate interruption test copied the launcher and cached binary into a disposable path, modified a source file, and used a harmless `npm.cmd` stub that slept rather than building. After preparation invalidated the old stamp, its PowerShell process was forcibly stopped while the stub was running. Restoring the source did not restore the stamp; a normal launch exited 1 and rejected the cache. The short-lived stub child was allowed to finish and the fixture was removed. This verifies stale-cache rejection after an interrupted preparation, not a subsequent successful rebuild.

- Windows 11 Home Single Language 10.0.26300, AMD Ryzen 7 7435HS (8 cores, 16 logical processors), NVIDIA RTX 4050 Laptop GPU, driver 610.88, 6141 MiB reported dedicated memory. Initial device-wide memory use was 2139 MiB and GPU utilization 5%; these are not NOVA shell measurements.
- PowerShell 5.1, Python 3.12.10, Node 24.21.0, npm 11.19.0, WebView2 159.0.4402.78 and Ollama 0.40.8 were detected. `gemma2:2b` was installed (short ID `8ccf136fdd52`); `ollama ps` reported no models loaded at inspection time.
- `setup.bat -Check` outside the restricted sandbox reported Rust stable MSVC, Visual C++ Build Tools and Windows SDK missing and exited 1. `setup.bat -Prepare` also exited 1 before dependency downloads for those missing prerequisites. The same preflight inside the sandbox aborted early because the Python launcher could not see installed Python and PowerShell treated stderr as a terminating error.
- System Python `py -3.12 -m pytest -q --tb=short`: 377 passed, 8 failed, 6 skipped. Several failures explicitly reported missing tree-sitter; the restart test also failed and needs diagnosis. This is not a passing regression result.
- The user approved installation of the missing native build prerequisites and an isolated Python test environment. No model was unloaded and no Ollama service was terminated. The baseline harness can unload its selected model on the shared service, so its cold run requires protection against affecting another application's model.
- With approved requirements installed in `.venv-desktop-test`, Windows pytest passed: **391 passed, one optional PySocks warning** in 20.77 seconds. `ANONYMIZED_TELEMETRY=false` and `HF_HUB_OFFLINE=1` were set. The initial system-Python failures above reflect that environment and are retained for traceability.
- Windows `npm ci --no-audit --no-fund` and `npm run build` passed. npm reported an esbuild install-script warning. A copied launcher ran its preflight from a path containing spaces and rejected a missing release cache; an actual release launch and offline cached launch remain untested.
- `setup.ps1` now catches native Python and Rust version-query failures so a failing tool does not abort the remaining preflight. In the restricted sandbox, the Python launcher remains unavailable but the preflight continued and reported other prerequisites.
- After user-approved installation, `setup.bat -Check` passed outside the sandbox: Rust 1.101.0 stable MSVC and rustfmt, Visual Studio 2022 C++ Build Tools, and Windows SDK 10.0.26100.0 were found. `cargo fmt --manifest-path desktop/src-tauri/Cargo.toml --check` passed. A release preparation was started; its result is recorded separately below when known.
- `setup.bat -Prepare` completed a locked Windows MSVC release build in 2m 22s and launched `desktop/src-tauri/target/release/nova-desktop.exe`. The window title was NOVA. A `CloseMainWindow` request exited that host; its six observed WebView2 descendants were still present immediately afterward but no longer present at the subsequent check over 20 seconds later. This observation does not establish the 15-second cleanup target.
- `cargo check --locked` passed. `cargo test --locked` passed compilation but discovered **zero tests**, so it does not verify application behavior.
- A copied matching cache launched successfully from a path containing spaces. Modifying a copied source caused stale-cache rejection. With a fake `npm.cmd` returning an error during preparation, the old stamp was removed; restoring the source still caused the normal launcher to reject the unstamped cache. This is a simulated build failure, not an interrupted-process test. A second host closed within 15 seconds; child cleanup was not timed in that trial.
- Three exploratory 10-second shell samples, each after a five-second startup, are saved in ignored `desktop/.cache/short-shell-trials.csv`. Trial 1: 0.010% CPU, 173.68 MiB private, 331.89 MiB working set, device GPU memory 2259 to 2311 MiB, GPU utilization 9% to 2%. Trial 2: 0.495%, 252.39 MiB, 347.38 MiB, 2299 to 2182 MiB, 21% to 4%. Trial 3: 0.787%, 230.01 MiB, 343.12 MiB, 2189 to 2232 MiB, 9% to 1%. All three hosts accepted normal close and exited within 15 seconds. Process totals include the observed host and WebView2 descendant tree; GPU figures are device-wide snapshots and include unrelated activity. These short, noisy measurements lack the prescribed five-minute idle/minimized runs, peak and GPU attribution, and are **not a budget pass**.


## Historical Linux handoff report

The following section records the earlier cloud environment and is retained for provenance. Its statements about target availability and untested Windows steps describe that earlier session; the Windows follow-up above supersedes them where evidence exists.

**Historical recommendation: BLOCKED.** The target Windows machine and GPU were unavailable in that workspace. No Windows build, launcher, model measurement, or empty-shell resource acceptance result was claimed in the historical report.

## Revision and scope

Original and current HEAD: `980082d40d429d29d72bd2c5585de4a2a5009e91` (`main`). The working tree was already dirty with the milestone 01 report and milestone 02 shell before this follow-up; `git diff` alone does not show those untracked files. This follow-up preserved them, amended `desktop/scripts/setup.ps1` to invalidate a previous build stamp before rebuilding, updated the two milestone reports, and added this report. It did not change the npm or Cargo lockfiles or core Python. No commit was created.

Inspected the supplied `ui-plan.md`; `docs/desktop-baseline.md` and `docs/desktop-shell.md`; `setup.bat`, `desktop/scripts/setup.ps1`; `desktop/package.json`, npm lockfile, `desktop/src-tauri/Cargo.toml`, Cargo.lock, host source and Tauri config; frontend source, `.gitignore`, Git status and tracked diff; `evaluation/__main__.py` and `evaluation/performance.py`; and the locked `tauri-plugin-single-instance` 2.5.5 Windows source. No explicit capability definitions exist in the desktop tree. These are source inspections, not proof of runtime isolation.

## Environment and checks

The available environment is Linux x86-64, kernel 6.18.64, Python 3.12.14, Node 24.22.3, npm 11.19.1 and a workspace-local Rust 1.101.0. PowerShell, Ollama, NVIDIA tooling, Windows MSVC, Visual Studio, Windows SDK, WebView2 and the target GPU are not available here. This does not establish whether any prerequisite is installed on the target laptop. No Windows version, CPU, RAM, driver, model digest or placement was observed. Install or repair missing prerequisites only after checking the target using the commands in the milestone reports; this environment cannot name target-specific missing packages.

| Command or inspection | Result and limit |
| --- | --- |
| `npm ci --offline --cache /workspace/npm-cache --no-audit --no-fund` | PASS on Linux with already cached packages; npm warned about the esbuild install script. Does not verify Windows installation. |
| `npm run build` | PASS: TypeScript and Vite production assets built on Linux. No native application was run. |
| `cargo fmt --check` | PASS using rustfmt installed into the workspace-local Rust toolchain. |
| `cargo check --locked --offline` | FAIL to complete on Linux: missing `glib-2.0` development package; application host code was not verified. |
| `cargo test --locked --offline` | FAIL to complete for the same Linux GLib dependency; no Rust tests ran. |
| `ANONYMIZED_TELEMETRY=false HF_HUB_OFFLINE=1 PYTHONPATH=/workspace/nova-test-guard /workspace/nova-baseline-venv/bin/python -m pytest -q --tb=short` | PASS: 391 passed, one warning for optional PySocks, 18.00 s. This is Linux regression evidence, not Windows validation. |
| Static asset scan | No selected Gemini/Tavily credential assignments or remote script tags found in `desktop/dist`. This narrow pattern check cannot prove absence of all secrets or network activity. |
| `git check-ignore` | Confirmed ignored examples for frontend dependencies, output assets, Rust target, desktop cache, `.env`, and private config. This is not a comprehensive secret scan. |

`setup.bat -Check`, `setup.bat -Prepare`, actual MSVC build and all Windows tests were **NOT TESTED**. The previous Linux harness run had 0/1 cold and 0/20 each warm short and near-context samples because no Ollama inventory was available. There are no new raw hardware measurements to attach. The model commands and caveat about unloading a model on the shared service are in [desktop-baseline.md](desktop-baseline.md); empty-shell procedure and target budgets are in [desktop-shell.md](desktop-shell.md).

## Acceptance matrix

| Requirement | Status | Evidence or blocker |
| --- | --- | --- |
| Target Windows prerequisites and model inventory | NOT TESTED | Target machine is unavailable. |
| Gemma 2 2B headless baseline and raw GPU samples | NOT TESTED | No Ollama model, NVIDIA GPU or Windows target available. |
| Windows MSVC release binary without installer | NOT TESTED | Linux host; Rust build blocked before NOVA code. Bundle is disabled in configuration only. |
| Launcher: path with spaces, preflight, preparation, offline cache, stale or missing files, interrupted build, missing tools/WebView2 | NOT TESTED | Windows batch and PowerShell not available. Stamp invalidation fix is inspection-only until tested. |
| Duplicate launch, concurrent launch, minimize/focus and crash recovery | NOT TESTED | Windows session unavailable. |
| Per-user uniqueness across Windows sessions | FAIL by design inspection | The locked plugin names its mutex from the app identifier in the session-local namespace; it does not implement the requested cross-session per-user coordination. |
| Empty-shell CPU, RAM, dedicated/integrated GPU and cleanup, three trials | NOT TESTED | No target device or release binary. No counter is assumed zero. |
| Existing CLI regression tests | PASS on Linux | 391 passed; does not certify Windows behavior or real-model inference. |
| Bundled assets and no privileged application commands | NOT TESTED at runtime | Configuration points to local production assets and host source declares no application commands; executable and WebView were not run. |
| No secret or network exposure | NOT TESTED in full | Limited static scan only; no dynamic network or complete secret audit. |
| Generated and private file exclusions | PARTIAL | Selected ignore rules verified; comprehensive audit pending. |

## Single-instance design for review

The locked plugin's Windows code calls `CreateMutexW` with an identifier-based name without a `Global\\` prefix, locates a hidden window, then uses `WM_COPYDATA` to notify the first instance. The callback ignores arguments and attempts unminimize/show/focus. Its scope is a Windows session, so it cannot establish one instance per user across multiple sessions. The code path observed also does not explicitly fail closed if mutex creation returns null. User identities and cross-session delivery are not authenticated by the current application. This is source analysis, not a Windows race or security test.

A possible change, **not implemented**, is a machine-wide named mutex scoped by the current user's token SID, with an explicit restrictive security descriptor, fail-closed error handling and careful abandoned-owner/race tests. Same-session activation can use a separately secured communication channel that validates the peer's identity. A predictable global object can still be pre-created or denied to cause denial of service; equivalent-user processes remain within the stated trust limitation. Object namespace permissions, terminal services, privilege requirements, lifetime, crash recovery and impersonation must be validated on Windows before relying on it. A mutex alone does not securely identify or activate another window, and Windows session isolation and foreground restrictions mean cross-session focus cannot be promised.

**Alternative requiring review and approval:** enforce one instance per user across sessions, restore/focus only when the existing instance is in the same session, and otherwise show a clear message that NOVA is running in another session and the user must switch to it. If the user requires automatic cross-session focus, feasibility remains unproven and the requirement should remain blocked. No custom coordination implementation has been introduced pending this design decision.

## Remaining work

1. Provide access to the actual Windows target or run the documented procedures there, recording OS, hardware, tool versions and model inventory. Do not install global tools, pull models, or change services silently.
2. Verify the launcher cache-stamp fix and the complete failure and recovery matrix in a disposable path containing spaces; investigate any defects and rerun all relevant checks.
3. Resolve the cross-session requirement with the user, then implement and test any approved coordination design before claiming compliance.
4. Collect the existing harness's headless measurements on the intended model after coordinating its explicit cold unload, retain raw outputs, and run three Windows empty-shell trials with attributable CPU, RAM and GPU counters. If budgets are exceeded, investigate before proceeding.
5. Run Windows MSVC build, Rust tests, `setup.bat -Check` and `-Prepare`, process and network security review, and CLI regression checks. A full paired inference-versus-desktop gate remains future work; an empty shell cannot establish it.
