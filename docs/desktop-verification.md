# Milestones 01 and 02: verification report

**Recommendation: BLOCKED.** The requested target Windows machine and its GPU are not available in this workspace. No Windows build, launcher, model measurement, or empty-shell resource acceptance result is claimed. This report records Linux checks and inspection; it does not substitute for target hardware evidence.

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
