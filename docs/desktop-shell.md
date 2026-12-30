# Milestone 02: empty desktop shell

**Current Windows evidence** — See the [closure review and acceptance matrix](desktop-closure.md). It supersedes earlier status and recommendations below. The warm short-prompt comparison passed. Two [disconnected launches](desktop-network.md) passed. Runtime traffic remains open. Real cross-session verification is deferred under D3.

## Status

This remains an incomplete milestone, although a Windows release build, headless baseline, shell measurements, and several lifecycle tests have now been performed. The source contains a React/TypeScript/Vite placeholder and a Tauri 2 host. It embeds production Vite assets and exposes no application commands or Python/model integration. The release configuration uses the installed WebView2 runtime and does not produce an installer. See [the verification report](desktop-verification.md) for current evidence and open gates; earlier checks further down this document are historical.

The Windows host now uses a SID-scoped global ownership mutex and a protected session-local owner record. Same-session duplicates validate the owner process and try to restore and focus its window. A duplicate without a local owner record reports that NOVA may be running in another session or still starting. Native tests cover several same-session races and forced exits, but actual separate sessions for one user have not been tested. See [the instance design](desktop-single-instance-design.md) for the access policy, same-user trust limitation, and remaining checks. The Tauri single-instance plugin remains the non-Windows fallback.

## Source launch

From any working directory, call the repository's `setup.bat`. The script derives its paths from its own location. `setup.bat -Check` reports Python 3.12, supported Node LTS lines, npm, Rust stable MSVC, Visual C++ tools, Windows SDK, WebView2 and Ollama. If Ollama is present, preflight queries the fixed loopback inventory without proxies or redirects. An unavailable service is reported separately. Preflight uses tool output and installed registry/SDK files; success is not proof that compilation will succeed. In particular, Node LTS detection is currently a maintained allowlist of majors 22, 24 and 26, not a live release schedule. It must be reviewed as support dates change.

On a prepared machine, `setup.bat` starts only a previously built executable when the source fingerprint matches. It does not start Node or Vite. Only explicit check and preparation probe build tools. WebView2 and both lockfiles remain required. The revised fingerprint format requires one fresh preparation for older caches. If there is no valid cache, normal launch stops without installing or rebuilding. After reviewing prerequisites and network use, explicitly run:

```bat
setup.bat -Prepare
```

Preparation runs `npm ci` with the committed npm lockfile and `tauri build --no-bundle -- --locked` with the committed Cargo lockfile. Downloads may be required; exact download sizes are not currently calculated. It does not install Node, Rust, SDKs, Python, Ollama or models. It records a SHA-256 fingerprint of desktop sources, lockfiles, launcher, and configuration only after a successful build and refuses to cache if sources changed mid-build. Generated artifacts and caches are excluded. The hash is a change detector, not an integrity or signing guarantee; build outputs must remain in a trusted workspace. A failed or interrupted build is not marked current. A changed source requires explicit preparation again. Existing cache output is ignored by Git.

For a separate developer workflow, in `desktop/` run `npm ci` and `npm run tauri -- dev` after installing prerequisites. This development command runs Vite and is not the offline release launcher.

## Checks performed here

- Linux x86-64, Node 24.22.3, npm 11.19.1, project-local Rust 1.101.0: `npm run build` passed TypeScript and Vite and emitted bundled assets.
- `cargo generate-lockfile`, `cargo fetch --locked`, and `cargo metadata --locked --offline --no-deps` completed. `cargo fmt --check` could not run because the local minimal toolchain has no rustfmt component. `cargo check --locked --offline` stopped before checking the host because Linux `glib-2.0` development files are missing; WebKitGTK development files are also unavailable. No Windows MSVC compilation or executable was produced. The Windows release build and lock compatibility with the target's Rust stable version are pending.
- Core regression smoke: `tests/test_foundation.py tests/test_voice_cli.py` passed (18 tests) with the milestone 01 offline guard.
- A headless Chromium attempt requested the generated page and assets but did not finish; it does not establish a UI or accessibility pass. No Tauri window was tested.
- The batch and PowerShell launchers, missing-prerequisite handling, fingerprint behavior, offline relaunch, paths with spaces, duplicate launch, and process cleanup have **not** been executed on Windows. No RAM, CPU or GPU measurements were collected. No budget pass is claimed.

## Windows acceptance procedure — pending

Use the actual target laptop, a disposable checkout whose path contains spaces, and an account with no other NOVA desktop session. Record commit and dirty state, Windows and WebView2 versions, display scaling, power mode, GPU/driver, installed model digest and relevant background activity. Prepare prerequisites separately, without changing the system Ollama service. Run `setup.bat -Check` and record every result; also test an isolated environment where each prerequisite is unavailable. Record preparation output, then run the following from a different working directory, substituting the actual checkout path:

```bat
cd /d C:\
"C:\path with spaces\nova\setup.bat" -Check
"C:\path with spaces\nova\setup.bat" -Prepare
"C:\path with spaces\nova\setup.bat"
```

Disconnect the network after preparation and rerun the normal command. Confirm the cached window appears without package downloads; change a source file and verify a normal launch refuses the stale cache, then restore it. With the first window minimized, launch again and check that the original is restored and focused, and only one host exists. Test simultaneous starts and separately test sessions for the same user; the known cross-session limitation above must be resolved for full acceptance. Inspect process trees after normal launch and closure: no Vite server, Node process, build watcher, or NOVA host should remain. Confirm no installer, Python worker, or model was started. Test WebView2 missing, build tools missing with an existing cache, and missing lockfiles in a disposable checkout. Restore the test environment afterward.

## Empty-shell resource measurement — pending

Record the exact machine and model configuration from milestone 01. On AC power, compare an otherwise idle desktop immediately before and after opening the release window. Use Process Explorer or Windows Performance Monitor to attribute private bytes and CPU time to the NOVA host and its associated WebView2 renderer/helper processes; avoid double-counting shared pages. Identify WebView2 helpers by process tree and profile, and record attribution uncertainty. Measure idle for five minutes, then minimized for five minutes; sum CPU time divided by elapsed wall time and logical CPU count. Record steady and peak private bytes, plus working set separately. Use Windows GPU process/engine counters or GPUView and `nvidia-smi` at 200 ms where supported; report device-wide and per-process GPU memory, integrated/discrete adapter assignment, idle and peak, and background noise. Repeat at least three starts and preserve raw samples. Report missing counters rather than zeroes.

Compare shell-only values against the proposed UI RAM (350 MiB steady / 450 MiB peak), CPU (1% idle / 0.5% minimized), and GPU memory (150 MiB steady / 250 MiB peak) targets; investigate and reassess the shell if exceeded. The real paired headless-plus-desktop inference comparison cannot yet be performed with the same owned worker because that worker belongs to milestone 03. Do not equate an idle shell comparison with that later acceptance test or with a hardware pass.

## Follow-up verification

The cache stamp is now removed immediately before a rebuild begins, so an interrupted build cannot retain a stamp for an executable it may have overwritten. This change has not been executed in Windows PowerShell and requires the interrupted-build and source-restoration tests above. The local Rust toolchain subsequently acquired rustfmt in the workspace; `cargo fmt --check` passed. Native compilation and Rust tests still stop on missing Linux GLib development files before reaching NOVA's host. Frontend build and the existing Python regression suite passed again. See [the verification report](desktop-verification.md) for the current matrix, proposed cross-session alternative and remaining blockers.
