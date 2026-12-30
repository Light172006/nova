# Windows closure review for milestones 01 and 02

30 December 2026 · **REQUEST CHANGES**. Milestone 01 has the baseline evidence specified in [the plan, section 9](ui-plan.md). Milestone 02 has a working release and measured headroom. Repeating a cached launch under confirmed network denial remains an explicit open gate. No deferrals are approved. No milestone 03 code was added.

## Provenance and scope

Native Windows 11 Home Single Language 10.0.26300 on JARVIS, PowerShell 7.6.9 invoking Windows PowerShell for the launcher, Ryzen 7 7435HS (16 logical processors), RTX 4050 Laptop GPU 6141 MiB, driver 610.88, WebView2 159.0.4402.78. AC power, system DPI 96. The prior display observation was 1920×1080 at 144 Hz. No change to power settings or other applications. Browser, live wallpaper, overlay and other WebView2 processes were present. These are measurements on a working laptop.

Detached HEAD `f8e6dacc2e8e21120a7e5758d32a378b2927f737`, initially clean tracked files with untracked `.codex/environments/environment.toml`. This report covers uncommitted changes in the Codex worktree. The separate D drive checkout was untouched. Final release SHA-256 `ee53b4d2125633609dc95ed869c87c1742f7527e9fc548e36f7ecdc2d762ad9f`. Unchanged `nova/ollama.py` SHA-256 `e87551ccac9f4b5106d4e55f1a6d7848fc646d6d36d0797e4dcb6f1e93d61926`.

Reviewed the plan, baseline, shell, instance design, handoff, historical verification, launcher, React/Vite entry and generated assets, Tauri config, capabilities, host and Windows ownership source, Cargo configuration, local adapter, evaluation timing path, Windows tests, prior raw latency rows and shell samples. Changes are in `desktop/scripts/setup.ps1`, `desktop/src-tauri/src/instance_windows.rs`, `tests/windows_desktop_instance.ps1`, new `tests/windows_shell_resources.py`, this report and the desktop documentation. Local helper `desktop/.cache/closure_warm.py` and raw results are ignored. They stay on this laptop and are unavailable in a fresh Git checkout.

## Acceptance matrix

Scope follows steps 01–02 in section 9, the launcher requirements in section 4 and the relevant proposed budgets in section 7. PASS applies to the stated scope only. The last column describes technical dependencies, without authorizing the next milestone.

| Requirement | Status | Evidence or limitation | Prevents safe 03 implementation? |
| --- | --- | --- | --- |
| 01 CLI regressions and fixtures | PASS | 401 Windows tests, existing synthetic evaluation cases | No |
| 01 Core-only text without desktop packages | PASS | Prior core-only fake local CLI turn, no desktop import in adapter, certifi declared directly. No new minimal install tested | No |
| 01 Endpoint inventory and local checks | PASS | [Baseline](desktop-baseline.md), fixed loopback show/chat/embed and evaluation endpoints, remote rejection and interruption coverage | No |
| 01 Model identity, cold and warm headless GPU and latency baseline | PASS | Three earlier isolated GPU runs, short and near-context, same digest confirmed here. Earlier CPU-only run kept separate | No |
| 02 Preflight, missing tools/runtime/locks, explicit locked preparation | PASS | Real toolchain and release, PATH and registry lookup fixtures, both locks removed separately. Tool detection does not guarantee service availability | No |
| 02 Preparation download estimates and optional groups | PROPOSED DEFERRED | D1. Launcher warns of downloads but gives no sizes or group selection | No |
| 02 Local static release without installer, launch from another directory and path with spaces | PASS | Matching copied cache launched in disposable path. No Python worker, Vite or Node in sampled runtime tree | No |
| 02 No runtime dependency downloads | PASS | Cached path runs no package manager, launches with build tools absent from PATH. No dependency install observed | No |
| 02 Repeat with network access denied to the whole tree | NOT TESTED | D2. Proxy and resolver settings did not isolate WebView2 | No for isolated backend development. Required for shell sign-off |
| 02 No unexpected external connections across the desktop tree | FAIL | D2. WebView2 browser process established HTTPS. No NOVA host socket observed | No for isolated backend development. Review before exposing private content |
| 02 Missing/stale cache and failed/interrupted preparation | PASS | Source mutation, failing npm and interrupted stub removed eligibility, restoring source alone still rejected. Real preparation rebuilt and launched. No full rebuild inside the interrupted fixture | No |
| 02 Same-session focus, concurrent starts, wrong build, stale records and crash recovery | PASS | Final release integration results below, including copied image | No |
| 02 Same SID in two real sessions | NOT TESTED | D3. Only services and console present. Simulated absent record passed | No for isolated development. Required before relying on cross-session exclusivity |
| 02 Different-user isolation and forced OS foreground denial | NOT TESTED | D4. Unexpected ACL and wrong executable tested. Earlier focus error does not prove OS denial | No within the single-user scope |
| 02 Normal/early close, tracked cleanup and 15 s recovery | PASS | Both launch fixtures exited 0. Three resource trials, no tracked survivors | No |
| 02 Empty shell cost and reassessment | PASS | Sampled startup/steady RAM under 450/350 MiB. Earlier five-minute idle/minimized CPU below 1/0.5%. Keep Tauri | No |
| 02 Measured warm static-shell short TTFT and throughput | PASS | Four pairs and pooled comparison meet 10% / 5% thresholds. No offload | No |
| 02 Definitive compositor-inclusive VRAM, adapter engine deltas and sustained reserve | PROPOSED DEFERRED | D5. Empty-shell observations below, full attribution unavailable | No. Measure again with owned workload |
| 02 CSP, local assets, exposed commands and private file exclusions | PASS | Source and generated-file inspection below. Network finding tracked separately | No |

## Decisions requested

- **D1** — Dependency cache state and target-specific downloads vary. The shell has one locked desktop build and no optional runtime groups yet. Risk is unexpected transfer cost. Add estimates and group selection at first-run setup before distribution, by step 16. This does not affect the service protocol.
- **D2** — Keep the offline repeat open for 02. A test-only browser proxy is insufficient. An approved isolated Windows network environment or a user-coordinated disconnect is needed to deny egress without disrupting other applications. Verify the actual rendered view, cached launch and cleanup there. Trace the separate online WebView request and decide whether to accept or restrict runtime background traffic before step 05 and before sending private data to the renderer. Risk is undisclosed runtime traffic or hidden reliance on connectivity. No evidence establishes the payload. This does not prevent isolated 03 service work. It prevents unconditional 02 approval.
- **D3** — Propose a two-session test on a supporting Windows host before 03 ownership acceptance. Start the same build in A, launch in B with the same SID, verify the switch-session notice, one owner, no cross-session focus, then exit A and retry in B. Risk is duplicate resource owners or false refusal. Do not depend on the mutex alone for service ownership.
- **D4** — Propose a separate account and a controlled foreground-policy test by step 06. Neither condition was available as a controlled fixture. Risk is spurious denial or an untested identity boundary. No elevation or session-policy changes were made.
- **D5** — Global compositor allocation is shared. A static shell lacks the matching owned worker and audio workload. Recheck reserve (≥384 MiB) with the owned service at 03, compare 60 s engine deltas (≤3 idle and ≤8 active percentage points), compositor-inclusive 150/250 MiB and sustained behavior at 10–11, then audio at 14–15. Risk is reduced headroom, offload or contention. The earlier static comparison cannot establish these integrated limits. Stop feedback, wake, model swaps, animated modes, long drift and release stress cycles belong to later plan gates.

## Startup, steady state and shutdown

The new sampler starts four seconds before process creation, follows the host and observed descendants using psutil, reads Windows PDH GPU Process Memory dedicated bytes and NVML device 0 usage, and closes the verified window after 22 s. Median interval 100 ms, largest observed gap 114 ms. First process samples at 14, 12 and 13 ms. Startup covers the first 5 s, steady covers 10–22 s. Values in MiB. Host and helper peaks are independent maxima. Working set includes shared pages and is separate from private memory.

| Trial | Startup peak host / WebView2 / combined private | Steady median host / WebView2 / combined private | Working set startup peak / steady median | CPU startup / steady % |
| --- | --- | --- | --- | --- |
| 1 | 5.59 / 171.22 / 176.81 | 5.59 / 170.45 / 176.04 | 335.68 / 335.80 | 1.730 / 0.016 |
| 2 | 5.57 / 172.09 / 177.66 | 5.57 / 171.90 / 177.46 | 338.47 / 338.67 | 1.888 / 0.025 |
| 3 | 5.44 / 172.00 / 177.44 | 5.44 / 171.16 / 176.60 | 338.82 / 338.51 | 1.710 / 0.016 |

CPU is the change in total sampled user plus kernel seconds over elapsed seconds and 16 logical processors. Short-lived processes can be missed. Startup is outside the idle limit. Prior three 303 s trials of the same frontend reported idle 0.0052–0.0077% and minimized 0.0019–0.0035%. Those long trials predate the native activation changes. No long-duration retest is claimed.

| Trial | Device baseline median | Tree dedicated startup peak / steady median | Device delta startup peak / steady median / full peak | First empty tree after close s | Device delta at 14.94 s |
| --- | ---: | --- | --- | ---: | ---: |
| 1 | 1755.85 | 48.30 / 48.30 | 58.02 / 54.18 / 58.02 | 1.70 | -6.19 |
| 2 | 1754.04 | 48.30 / 48.30 | 96.15 / 57.02 / 97.15 | 0.39 | +0.75 |
| 3 | 1754.73 | 48.30 / 48.30 | 56.34 / 54.21 / 94.90 | 0.39 | -10.38 |

Per trial, 45/50 startup and 120/120 steady samples had tree GPU data. Missing counters remained null. The DWM process total rose 32.08 MiB at startup peak and steady median in each trial. This is a correlation across the whole desktop. Do not add it to the process figures as exclusive NOVA usage. Process counters sum reported adapters. Device changes include other apps. None of the sampled whole-device increases exceeded 100 MiB, and the sampled shell fits the proposed limits. Sub-interval peaks and compositor ownership are unresolved.

Raw local file `evaluation/results/shell-20261230-162323/samples.jsonl`, SHA-256 `a0264c00524fe44c84aeb11aeed734be2bbbc7f4ce67d6eaf02f4771af8852a8`. Each process array holds name, private MiB, working set MiB and CPU seconds.

## One controlled warm campaign

Gemma 2 2B digest `8ccf136fdd5298f3ffe2d69862750ea7fb56555fa4d5b18c04e3fa4d82ee09d7`. Verified private manifest and blobs, one job-contained Ollama server on loopback port 58892, listener PID checked. The disposable evaluation copy points to that port. No shared service was started or unloaded. No other Ollama process at the boundaries. Shared listener checks around each sample and other-server inventory at block boundaries are sampled safeguards. No private listener, NOVA host, identified profile helpers or Ollama process remained at final inspection.

Same synthetic short prompt, 8192 context, output cap 200, temperature 0.8, top-p 0.9. Four pairs H/D, D/H, H/D, D/H with 25 measured prompts per block. Initial model warm-up and one unmeasured conditioning prompt per block. No measured rows dropped. Identical timing wrappers around the local check and first content. No GPU polling, builds, installs or unrelated diagnostic jobs during sampling. AC, 2.4% system CPU immediately before, 4.3% at later cleanup. Other applications remained open. This is a warm comparison and does not characterize first use after idle.

| Metric | Headless | Visible desktop | Desktop minus headless | Relative |
| --- | ---: | ---: | ---: | ---: |
| TTFT p50 ms | 59.567 | 53.062 | -6.505 | -10.92% |
| TTFT p95 ms | 72.542 | 73.942 | +1.399 | +1.93% |
| TTFT p99 ms | 73.270 | 77.227 | +3.957 | +5.40% |
| TTFT max ms | 82.362 | 78.135 | -4.227 | -5.13% |
| Median generated tokens/s | 92.157 | 91.879 | -0.279 | -0.30% |
| TTFT above 100 ms | 0/100 | 0/100 | 0 | undefined |

Median and nearest-rank upper percentiles, differences calculated before rounding. 100 ms is a descriptive tail cutoff only. Each of 200 rows reported full GPU placement at 2,074,429,358 bytes. Per-pair p95 changes were +5.66%, -1.55%, +1.93%, +2.57%. Median throughput losses were 0.69%, 0.32%, 0.18%, 0.22%.

Recounting the earlier paired files found **all 11 short samples over 100 ms at repeat 1** (six with polling and five without). The prior interrupted headless-only run also had one 108 ms observation at repeat 31. Earlier cold transitions, service checks and prompt history differed. The current warm-up and lighter inventory checks changed those conditions together. This is evidence of a block-start effect, not proof of a particular driver, GPU or TLS cause. The new check-stage p50/p95 was 23.49/35.94 ms headless and 13.97/35.89 ms visible. Stream-to-content was 35.93/38.57 and 38.10/40.62 ms. The worst headless row spent 46.02 ms in verification. Ollama prompt evaluation p95 was similar (26.34 vs 26.23 ms). No repeatable over-budget warm regression warrants further tuning. Keep the verifying TLS cache and per-generation model check. The previous unexpected host exit did not recur and the old run lacked an exit code for diagnosis.

Local raw file `evaluation/results/isolated-windows-baseline/closure-warm.jsonl`, SHA-256 `2f6db68ca833d84b4d77a8ae213c49f8ef7bd1a40bd8ce05c6b8c670d9105016`. Earlier comparison inputs are `latency-reuse-paired.jsonl`, `latency-reuse-no-sampler.jsonl` and `latency-large-stage.jsonl` in that directory.

## Remediation and security review

- Cached launch previously executed tool probes including Node and Ollama. Only explicit check/preparation probes build tools now. Check uses a fixed loopback inventory request without proxy or redirects. No CLI-selected external inventory address. Service unavailable is reported separately. Lockfiles must exist. A real preparation failed resolving Get-FileHash in Windows PowerShell. The precise module-resolution cause is unknown. Direct .NET SHA-256 hashing resolved it. Traversal now skips generated directories before descent and checks source links. The fingerprint format changed, so older caches need one explicit preparation. This protects freshness within a trusted checkout, not binary authenticity.
- The Windows code checks owner SID, protected DACL and exact access mask on both named objects. The non-inheritable global marker is never locked. Its last handle determines lifetime. Drop the local record first to avoid exposing a stale record to the next primary. A duplicate or same-user holder can delay recovery. Holding the process handle before checking session reduces PID reuse exposure. WaitForSingleObject checks liveness without conflating exit code 259 with a live process. PID-only records cannot prove original creation time. On-disk image comparison rejects a different build and is not signing or protection from same-user substitution. Untrusted object tests fail closed. Same-user denial of service remains possible.
- A duplicate on an intermediate build displayed the focus-denied message. Immediate inspection can race a cross-thread foreground change. The final implementation requests asynchronous restore only for minimized windows, checks process and window identity again and allows up to 500 ms for actual foreground confirmation. No session bypass or forced focus. Both focus cases passed on the final release. It is unclear whether the earlier message reflected timing or OS policy.
- Final Windows integration covered same-session restore, matching copy in a spaced path, modified executable rejection, forced termination after startup and at 0/100/500 ms, five simultaneous starts with one primary and no secondary errors, invalid marker/record policies, pre-existing owner mapping, wrong executable, stale PID, recovery and simulated absent owner. Two Rust tests exercise access policy, last-handle lifetime, exclusivity and record publication. No claim of exhaustive races or independent external review.
- Generated capabilities were empty. No custom invoke handlers, worker, cloud keys or renderer API calls in the shell. CSP restricts scripts and styles to self, connections to IPC, and blocks objects, frames and base changes. Built HTML referenced only the local JS and CSS. React documentation and W3C namespace strings in JS do not show a fetch. A limited credential-pattern scan across 22 candidate files found no matches. Git ignores local environment/config, test venv, results, caches, dependencies and builds. Those paths were absent from tracked files.
- Two six-second socket observations in disposable spaced paths showed a WebView2 browser process connecting to `[2603:1046:c04:104a::2]:443` both normally and with background networking disabled, a loopback proxy and resolver override requested. The browser carried the proxy flag. No sampled NOVA host or launcher egress, no Node/Vite descendant, no evidence of a renderer fetch. Socket ownership cannot identify payload or exclude short-lived activity. No system network setting changed. A visible window under these conditions does not certify disconnected operation.
- Fixture details: remove each lock in turn, hide build tools using a child PATH, substitute an absent WebView registry key in a copy with a recomputed stamp, mutate HTML, return npm exit 9 or stop the fixture PowerShell during a waiting npm stub. Restore the original HTML and verify cache rejection. With the matching cache and no build-tool PATH, normal and first-observed-window close both returned 0 and no sampled descendant survived. Real release preparation passed separately. No installer or system software removed.

## Commands and results

Selected commands from the repository root. Local test helpers require their original evidence directories and refuse overwrite. Do not run cold evaluation on the shared service.

```powershell
$PSVersionTable
Get-CimInstance Win32_OperatingSystem
Get-CimInstance Win32_Processor
nvidia-smi
git status --short --untracked-files=all
git rev-parse HEAD
git diff --stat
.\setup.bat -Check
cargo fmt --manifest-path desktop/src-tauri/Cargo.toml --check
cargo check --manifest-path desktop/src-tauri/Cargo.toml --locked
cargo test --manifest-path desktop/src-tauri/Cargo.toml --locked
$env:ANONYMIZED_TELEMETRY='false'
$env:HF_HUB_OFFLINE='1'
.\.venv-desktop-test\Scripts\python.exe -m pytest -q --tb=short
.\setup.bat -Prepare
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tests/windows_desktop_instance.ps1 -Exe desktop/src-tauri/target/release/nova-desktop.exe
py -3.12 tests/windows_shell_resources.py
.\.venv-desktop-test\Scripts\python.exe desktop\.cache\closure_warm.py
git diff --check
```

Preflight passed with unavailable shared inventory. Locked preparation ran npm ci, TypeScript, Vite production build and Tauri release without bundling. npm warned about the esbuild install script. Final fmt/check/test passed (2 Rust tests), native suite passed, Python 401 passed in 27.14 s with one optional PySocks warning. Additional inline Python fixtures used psutil 7.2.2, WTS enumeration, sampled TCP/UDP tables, Git ignore checks, asset scanning and JSONL analysis. The final WTS inventory was session 0 Services and session 1 Console only.
