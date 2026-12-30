# NOVA desktop milestones 01–02 engineering handoff

## Scope and source

Milestones 01 and 02 are implemented in part and **not accepted**. Do not start milestone 03. The foundation is already committed at `59e9665aafe71cccd528e3193f6137d285f8a70d` on `feat/nova-desktop-foundation`; the Windows follow-up is currently uncommitted in a separate detached worktree at that commit. The branch is already checked out in `D:\nova`. Preserve both worktrees and inspect their status before transferring changes. No commit or push is authorized yet.

Read [the plan](ui-plan.md), [baseline](desktop-baseline.md), [shell procedures](desktop-shell.md), [verification report](desktop-verification.md), and [single-instance design](desktop-single-instance-design.md). The newer Windows follow-ups in those documents supersede historical Linux statements. The latest result is **REQUEST CHANGES**, not milestone acceptance.

## Architecture and changed files

The existing Python CLI, orchestration, and Ollama adapter are separate from the new desktop. React/TypeScript renders a static Vite shell bundled into a Tauri 2 Windows host using WebView2. The release has no desktop Python worker, inference integration, application IPC commands, installer, or milestone 03 service. The CSP and local assets are configured in `desktop/src-tauri/tauri.conf.json`; they are not proof of a complete network isolation audit.

| Files | Responsibility |
| --- | --- |
| `setup.bat`, `desktop/scripts/setup.ps1` | Windows prerequisite check, explicit release preparation, cache fingerprint and launcher; invalidates the old stamp before a rebuild. |
| `desktop/package.json`, `package-lock.json`, `tsconfig.json`, `vite.config.ts`, `index.html`, `src/` | Locked frontend tooling and static shell. |
| `desktop/src-tauri/Cargo.toml`, `Cargo.lock`, `build.rs`, `tauri.conf.json`, `icons/`, `src/main.rs` | Locked native host, embedded assets, window and CSP settings. |
| `desktop/src-tauri/src/instance_windows.rs` | Windows per-user ownership, security checks and same-session focus; non-Windows fallback retains the plugin. |
| `nova/ollama.py`, `requirements-core.txt` | Local inference adapter and direct certifi dependency; cache the verifying TLS context and reuse a fresh client within a generation to reduce first-token latency. |
| `tests/windows_desktop_instance.ps1` | Windows single-instance, malformed-object, focus and recovery integration checks. |
| `tests/conftest.py`, `tests/test_ollama.py`, `tests/test_interruptions.py` | HTTP-client, model verification and interruption/cleanup regression tests. |
| `.gitignore` | Excludes private config, virtual environments, local results, dependencies and build caches; the npm and Cargo lockfiles remain tracked. |
| `docs/ui-plan.md`, `desktop-baseline.md`, `desktop-shell.md`, `desktop-verification.md`, `desktop-single-instance-design.md`, `desktop-handoff.md` | Plan, procedures, evidence, security boundary and this handoff. |

The foundation commit contains the first version of the shell and its lockfiles. The follow-up diff modifies `.gitignore`, `desktop/scripts/setup.ps1`, both Rust dependency files and `desktop/src-tauri/src/main.rs`, three existing milestone reports, the Ollama adapter and core requirements, and three Python test files; it adds the Windows instance source, its design document and native test. This handoff is also updated. `.codex/environments/environment.toml` is untracked environment-specific configuration, excluded from the proposed commit and left untouched.

## Implemented, verified and unverified

- **Implemented and exercised on Windows:** release build and cached launcher; stale-cache and interrupted-preparation rejection; source path with spaces; normal closure and cleanup; native SID-scoped instance ownership, same-session focus and selected crash-recovery/security cases. Rust formatting, locked check and test passed; the Rust test target contains zero unit tests. The native PowerShell suite passed for the release hash in the verification report.
- **Verified Python regression:** Windows isolated environment, `401 passed`, one optional PySocks warning. The tests include local model rejection, TLS verification, client ownership and interruption cleanup.
- **Measured, not a complete acceptance pass:** three isolated GPU Gemma 2 2B baseline runs and three empty-shell hardware trials. Three 20-sample paired tests after the client fix met the proposed 10% short-prompt p95 overhead limit; a no-GPU-polling confirmation gave +16.11%, +7.05% and +10.08%. Significant maximum outliers remain. One near-context block was overlapped by a `pip check`. The results use a static shell rather than an integrated worker.
- **Unverified or incomplete:** actual same-user cross-session behavior, different-user isolation, exhaustive races and early closure, independent security review, compositor-attributed peak GPU use, consistent relative first-token latency, and future integrated-mode budgets. The current platform has only one interactive user session. The last attempt at a larger stage-timed comparison completed only the first headless block (50 short and 30 near-context samples); the test host exited during startup before any shell block. It failed and cannot be used as a paired result. The private server exited; the pre-existing shared Ollama service was still running, with no resident models at the final check.

## Single-instance design and limits

The approved design is **implemented**, not merely proposed. A global mutex keyed by the current user SID marks lifetime ownership; a session-local protected record identifies the owner PID. Explicit protected DACLs allow the user SID and SYSTEM, and ownership/security validation fails closed. In the same session, the duplicate validates SID, session, executable digest and window PID before requesting restore and focus. With a global owner but no local record, it displays a switch-session-or-retry message and does not bypass session isolation. Kernel handles provide crash recovery after all holders release them. Same-user code can deny service or tamper with the record, and is within the stated trust boundary. See [the design](desktop-single-instance-design.md) for full limitations and tested cases. A simulated absent-local-owner test is not evidence of a real second-session test.

## Continue locally

The local feature branch and worktree already exist. Review both statuses before moving a patch or changing branches; never overwrite untracked files. The proposed follow-up patch is based on `59e9665aafe71cccd528e3193f6137d285f8a70d` and excludes local configuration and generated files. If transferring it to a clean worktree at that exact commit, review the patch first and substitute its actual path:

```powershell
git status --short --untracked-files=all
git rev-parse HEAD
git branch -avv
git apply --check C:\path\to\nova-desktop-follow-up.patch
git apply C:\path\to\nova-desktop-follow-up.patch
git diff --check
git status --short --untracked-files=all
```

Do not apply it on top of existing overlapping changes. Review and resolve conflicts rather than forcing it. A future approved commit and push would be separate actions. The patch does not include ignored raw evidence or the test-only helpers in `desktop/.cache`; preserve those separately if required, after reviewing their contents. Do not copy the private model directory, user configuration, virtual environment, node modules or Rust build output into a commit.

On the target Windows host, inspect the environment and rerun checks as appropriate:

```powershell
$PSVersionTable
Get-CimInstance Win32_OperatingSystem
Get-CimInstance Win32_Processor
nvidia-smi
git status --short --untracked-files=all
git rev-parse HEAD
.\setup.bat -Check
.\setup.bat -Prepare
cargo fmt --manifest-path desktop\src-tauri\Cargo.toml --check
cargo check --manifest-path desktop\src-tauri\Cargo.toml --locked
cargo test --manifest-path desktop\src-tauri\Cargo.toml --locked
.\tests\windows_desktop_instance.ps1 -Exe .\desktop\src-tauri\target\release\nova-desktop.exe
$env:ANONYMIZED_TELEMETRY = 'false'
$env:HF_HUB_OFFLINE = '1'
.\.venv-desktop-test\Scripts\python.exe -m pytest -q --tb=short
```

The virtual environment is local and must be created separately with approved test dependencies if absent. `-Prepare` may download locked npm and Cargo dependencies; request approval before installing missing system prerequisites. For performance investigation use the procedures and limitations in the baseline and verification reports. The regular evaluation harness can unload its selected model on the shared Ollama service: **do not run its cold phase against another application's model**. Use a reviewed isolated server and verified private model copy, inspect other services, retain raw data separately, and stop if safe isolation cannot be verified. Investigate the failed larger-run host startup before repeating it. Test real cross-session behavior only if a second session for the same user is available. Update evidence and acceptance decisions without treating simulations or partial runs as passes.
