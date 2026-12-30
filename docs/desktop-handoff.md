# NOVA desktop milestones 01–02 engineering handoff

**Current Windows evidence** — Milestone 01 is accepted. Milestone 02 is accepted with the D2 development exception. D1, D3, D4 and D5 are approved on the [closure review timelines](desktop-closure.md). The [targeted D2 report](desktop-network.md) records the unresolved runtime finding. Current work is in the [milestone 03 report](desktop-owned-service.md).

## Scope and source

The original foundation and 17-file follow-up were committed and pushed through `f8e6dac`. The closure review and D2 work are on `feat/nova-desktop-network-closure`. The authorized milestone 03 work branches from `2c43451` on `feat/nova-owned-ollama-service`.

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

See the closure review for the new launcher, Windows activation, test and documentation changes. Local environment files and raw evidence are excluded from Git.

## Verification

The [current matrix](desktop-closure.md) distinguishes verified behavior from outstanding decisions. The interrupted benchmark is historical. The subsequent 200-sample warm comparison completed.

## Single-instance design and limits

The approved design is **implemented**, not merely proposed. A global mutex keyed by the current user SID marks lifetime ownership; a session-local protected record identifies the owner PID. Explicit protected DACLs allow the user SID and SYSTEM, and ownership/security validation fails closed. In the same session, the duplicate validates SID, session, executable digest and window PID before requesting restore and focus. With a global owner but no local record, it displays a switch-session-or-retry message and does not bypass session isolation. Kernel handles provide crash recovery after all holders release them. Same-user code can deny service or tamper with the record, and is within the stated trust boundary. See [the design](desktop-single-instance-design.md) for full limitations and tested cases. A simulated absent-local-owner test is not evidence of a real second-session test.

## Continue locally

Check `git worktree list`, `git status --short --untracked-files=all` and `git rev-parse HEAD` before transferring files. Preserve ignored benchmark evidence separately.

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

The virtual environment is local and must be created separately with approved test dependencies if absent. `-Prepare` may download locked npm and Cargo dependencies; request approval before installing missing system prerequisites. For performance investigation use the procedures and limitations in the baseline and verification reports. The regular evaluation harness can unload its selected model on the shared Ollama service: **do not run its cold phase against another application's model**. Use a reviewed isolated server and verified private model copy, inspect other services, retain raw data separately, and stop if safe isolation cannot be verified. The subsequent campaign completed. Retain the previous unexplained startup exit in the record. Test real cross-session behavior only if a second session for the same user is available. Update evidence and acceptance decisions without treating simulations or partial runs as passes.
