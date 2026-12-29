# NOVA desktop foundation handoff

## Scope and status

This handoff contains the milestone 01 baseline and the partially implemented milestone 02 shell. **Neither milestone has passed its Windows acceptance gates.** Do not start milestone 03 until those gates and the single-instance decision are resolved. The supplied plan is preserved at [ui-plan.md](ui-plan.md); the more detailed evidence and procedures are in [desktop-baseline.md](desktop-baseline.md), [desktop-shell.md](desktop-shell.md), and [desktop-verification.md](desktop-verification.md).

The source baseline is commit `980082d40d429d29d72bd2c5585de4a2a5009e91` on branch `feat/nova-desktop-foundation`. The handoff changes are uncommitted at preparation time. No installer, worker, dedicated Ollama service, model connection, or animated globe has been implemented. Existing CLI and Python behavior were not intentionally changed.

## Architecture and files

The existing `python -m nova` CLI loads settings, creates a `ChatSession` and `Orchestrator`, and routes local model requests through the existing `ModelManager` and Ollama adapter. The desktop is separate: `desktop/src/main.tsx` and `style.css` render an accessible static placeholder, and Vite produces static assets for the Tauri host. `desktop/src-tauri/src/main.rs` starts the window and registers the single-instance plugin. There are no application IPC commands, Python worker, or inference integration. `tauri.conf.json` specifies local bundled assets, a restrictive CSP and no installer bundle; these are configuration claims pending native runtime verification.

| Files | Responsibility |
| --- | --- |
| `.gitignore` | Exclude local desktop dependencies, Rust build products, generated Tauri files and desktop cache, in addition to existing private files and Python artifacts. |
| `setup.bat`, `desktop/scripts/setup.ps1` | Windows preflight, explicitly requested preparation, source fingerprint and cached release launch. The previous stamp is invalidated before rebuilding; Windows verification is pending. |
| `desktop/package.json`, `desktop/package-lock.json`, `desktop/tsconfig.json`, `desktop/vite.config.ts` | Locked React/Vite tooling and TypeScript build configuration. |
| `desktop/index.html`, `desktop/src/main.tsx`, `desktop/src/style.css` | Static local shell and status text. |
| `desktop/src-tauri/Cargo.toml`, `Cargo.lock`, `build.rs`, `src/main.rs`, `tauri.conf.json`, `icons/` | Locked Rust/Tauri host, native entry point, window/CSP configuration and local icons. |
| `docs/ui-plan.md`, `docs/desktop-baseline.md`, `docs/desktop-shell.md`, `docs/desktop-verification.md`, `docs/desktop-handoff.md` | Original supplied plan, baseline, shell operation, acceptance evidence and this handoff. |

No existing regression tests were removed or changed. No new tests were added in these milestones. Build outputs and the temporary local verification environments are deliberately not part of the proposed commit.

## Verified and unverified

**Verified on Linux:** `npm ci --offline` from the workspace cache and `npm run build` passed; `cargo fmt --check` passed after rustfmt was added to the workspace-local toolchain; the full Python pytest suite passed 391 tests with one optional PySocks warning. A core-only CLI text turn succeeded with a fake local Ollama server. A narrow generated-asset scan found no selected credential assignments or remote script tags. Selected ignore patterns were checked. These results do not establish Windows, WebView2 or GPU behavior.

**Implemented but unverified on Windows:** launcher and preflight, actual cached release launch, release asset isolation, native app build, application window behavior, offline relaunch and cleanup. `cargo check` and `cargo test` did not reach NOVA host code on Linux because GLib development files were missing; no Windows binary or Rust test result exists. The launcher stamp fix has only been inspected, not exercised in Windows PowerShell. The supported Node major-version allowlist in the preflight is static and needs review against current LTS support. No complete secret scan or runtime network audit has been performed.

**Not measured:** the target laptop's installed model inventory and digests, current headless Gemma latency and GPU use, shell CPU/RAM/GPU usage and process cleanup. Prior documented numbers are historical and are not acceptance measurements for this build. Empty-shell measurements cannot establish the later paired inference gate.

## Single-instance decision

The locked Tauri plugin's Windows implementation uses a session-local named mutex and signals an existing session window. Its callback attempts to restore and focus the window, but this has not been tested on Windows. It does **not** meet one-instance-per-user across separate Windows sessions; automatic cross-session focus is not established. It also lacks an explicit fail-closed check for a null mutex in the inspected plugin path.

A proposed, unimplemented design uses a machine-wide named mutex keyed by the current token SID, with an appropriately restricted DACL, fail-closed behavior and tests for races, object squatting, abandonment and abnormal exit. Same-session activation needs authenticated signaling. For an existing instance in another session, the proposed alternative is a clear message instructing the user to switch sessions; Windows foreground and session isolation prevent assuming cross-session focus. This changes the observable behavior and requires user review and approval before implementation. See the verification report for caveats.

## Continue on the Windows laptop

Obtain the reviewed branch through an authorized transfer. Until a commit is approved and a remote push is separately authorized, this branch exists only in the Cloud checkout. A binary-capable patch of the proposed staged diff can be transferred without a commit; on a clean checkout at the exact base, from PowerShell, create the branch and apply the patch (replace the patch path):

```powershell
git status --short --branch
git rev-parse HEAD
git switch -c feat/nova-desktop-foundation
git apply --check --index C:\path\to\nova-desktop-foundation.patch
git apply --index C:\path\to\nova-desktop-foundation.patch
git status --short --branch
git diff --cached --stat
```

Do not run this over unrelated staged or working changes. The patch targets the base commit above; review conflicts rather than forcing it onto a different revision. If a reviewed commit later becomes available through an authorized remote, use the normal Git workflow instead. Do not commit or push without the user's authorization.

First read `docs/ui-plan.md` and the three milestone reports. On the target laptop, check prerequisites independently and run `setup.bat -Check`; do not silently install prerequisites or pull models. `setup.bat -Prepare` explicitly downloads locked npm and Cargo dependencies as needed and attempts a release build without an installer. The following are commands to run after checking the machine and reviewing the side effects:

```powershell
py -3.12 --version
node --version
npm --version
rustup show active-toolchain
rustc -vV
cargo fmt --version
ollama --version
ollama list
nvidia-smi --query-gpu=name,driver_version,memory.total,memory.used --format=csv
.\setup.bat -Check
.\setup.bat -Prepare
Push-Location desktop
npm ci
npm run build
cargo fmt --manifest-path src-tauri/Cargo.toml --check
cargo check --manifest-path src-tauri/Cargo.toml --locked
cargo test --manifest-path src-tauri/Cargo.toml --locked
Pop-Location
python -m pytest -q --tb=short
```

Check Visual C++ tools, Windows SDK and WebView2 independently and compare against the script. Use a disposable path containing spaces and isolated test fixtures for missing prerequisites; never uninstall working system components. Test the complete cache/failure/duplicate-launch matrix, including restoration after interrupted preparation, and inspect process trees for Node, Vite, watchers, Python workers and unrelated Ollama processes. Test no privileged IPC, local-only release assets and outbound network behavior. Follow `docs/desktop-shell.md` for three release-shell trials and counters.

For the missing headless baseline, use the checked-in synthetic performance fixture and an already-installed Gemma 2 2B model. **The harness unloads that model on the shared `127.0.0.1:11434` service for the cold sample**; coordinate first and never terminate an unrelated service. Run only after reviewing this impact:

```powershell
python -m evaluation --models gemma2:2b --suite performance --runs 20
```

Repeat as described in the baseline report, preserve raw ignored result files separately, and record machine, model digest, placement, settings and unavailable counters. Record three shell trials and compare against the plan's budgets. Resolve failures and seek review before any milestone 03 work.
