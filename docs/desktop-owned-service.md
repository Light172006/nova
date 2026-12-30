# Milestone 03 implementation and Windows verification

## Basis

Milestone 01 was approved. Milestone 02 was accepted with the scoped [D2 exception](desktop-network.md). Verified GitHub branch `feat/nova-desktop-network-closure` at `2c43451d05d7da2ab66def8bb1dfc8b424c6d3ba`, then created `feat/nova-owned-ollama-service` at that revision. D3 remains open until real cross-session ownership is verified.

## Lifecycle and boundaries

- The Windows host creates a non-inheritable kill-on-close Job Object. It passes the job with the Windows process creation attribute before a suspended child exists, checks membership, then resumes. If creation, membership or resume fails, the child cannot continue. Job assignment at creation avoids an orphaned suspended process if the host dies before resume. General handle inheritance is disabled. The current worker has no application protocol or renderer IPC. There is no user application launch path in this milestone.
- A supervised preparation child copies installed Gemma 2 2B and optional all-minilm manifests and hash-verified blobs into `desktop/.cache/owned-models`. This is a persistent private snapshot, currently requiring about 1.6 GB plus the embedding model. The private Ollama service has pruning and cloud disabled and receives its address and store in its child environment. No pull request is issued. The source store is only read. Interrupted copies can leave private partial files, which subsequent preparation replaces. There is no automated size management.
- The host reserves a high IPv4 loopback port, releases the reservation just before starting Ollama, and never attaches to another server. Python holds an OS process handle and checks the IPv4 listener table before each scoped request. It requires the exact spawned server PID on 127.0.0.1. A collision during handoff fails the launch. Relaunch selects a fresh port. The PID check is local process attribution. It does not authenticate a same-user adversary or make bind and connect atomic.
- A desktop worker explicitly scopes the endpoint to chat, model checks, structured requests, embeddings and diagnostics. Windows interruptible calls carry the request context into their worker thread. CLI and ordinary evaluation retain `127.0.0.1:11434`. HTTPX certificate verification, proxy bypass, redirect refusal and remote-model verification remain in place.
- The worker checks version, installed inventory and local model metadata, performs a bounded empty Gemma warm request, and verifies running digest, byte count and placement. `--owned-smoke` runs synthetic chat and embedding checks. Diagnostics in `desktop/.cache/owned-status.json`, `owned-pids.txt` and `owned-cleanup.json` contain lifecycle data. The placeholder has no readiness UI or inference controls.
- The Windows event loop returns on close. The Rust host stops the worker, gives a separate supervised Python child up to six seconds for unload and running-list checks, then terminates the job and polls it for exit. Hard host termination relies on the job limit. Early close cancels preparation or boot. No process is terminated by executable name. WebView2 keeps its existing lifecycle.

## Usage and evidence

Use the normal Windows source launcher from this branch. Provide a Python executable with `requirements-core.txt` installed. The desktop looks for `.venv/Scripts/python.exe`, then Python on PATH, or an explicit absolute `NOVA_PYTHON_EXE`. Windows verification used the existing isolated test environment. The default model source is `%USERPROFILE%\.ollama\models` and the ordinary Ollama binary is found on PATH. Absolute `NOVA_MODEL_SOURCE` and `NOVA_OLLAMA_EXE` can select an installed source and executable.

```powershell
$env:NOVA_PYTHON_EXE = (Resolve-Path .venv-desktop-test/Scripts/python.exe).Path
.\setup.bat -Prepare
# Close the app before starting the integration runner.
py -3.12 tests/windows_owned_service.py
py -3.12 tests/windows_owned_service.py concurrent
```

Native Windows on JARVIS with RTX 4050 and Ollama 0.40.8. The installed 2B tag reported manifest digest `985918c0857f267b3eea901613a81096c546bd6db5ede6ad04c0cb55ceebd481` with the earlier `8ccf136f…` manifest as a nested layer. The worker verified the installed wrapper as reported by the private server and its resident model. Context 8192. Gemma reported 2,074,429,358 bytes fully GPU-resident. Synthetic chat succeeded and all-minilm returned 384 dimensions. The native suite sampled the job PID list and checked known worker, server and runner descendants against it.

| Scenario | Evidence | Device-wide dedicated GPU memory, MiB |
| --- | --- | --- |
| Normal close | Explicit unload confirmed empty residency, then empty job and no sampled surviving descendants | 1524 baseline, 4190 loaded, 1525 / 1525 / 1520 / 1524 / 1524 / 1520 afterward |
| Close during preparation | Closed while state was preparing. No sampled survivors | 1524 baseline, 1538 before close, 1539 / 1531 / 1531 / 1531 / 1520 / 1525 afterward |
| Missing installed source | Failed closed. No sampled survivors | 1525 baseline, 1586 before close, 1531 / 1531 / 1531 / 1525 / 1525 / 1519 afterward |
| Forced host kill after warm | No sampled survivors. Job cleanup did not depend on graceful unload | 1524 baseline, 4066 loaded, 1538 / 1538 / 1538 / 1538 / 1535 / 1533 afterward |
| Concurrent default-port service | Separate real Ollama fixture stayed alive with unchanged empty model inventory. Owned server passed chat, embeddings and unload | 1528 baseline, 4197 loaded, 1538 / 1538 / 1535 / 1532 / 1533 / 1527 afterward |

One NVIDIA sample per second after exit and process checks. Device totals include background and compositor allocation. These measurements show recovery near the prelaunch range on this host, without establishing exact per-process VRAM attribution. The concurrent fixture used an empty store, so these results do not establish that two actively loaded models fit in VRAM.

Full Python suite outside the sandbox passed **405 tests**, with one existing optional PySocks warning. Windows collision coverage uses an actual occupied loopback socket with a different OS owner. An injected HTTP warm failure verifies no ready state. The native missing-source case covers startup cleanup. A real Ollama runner warm failure and a deliberately scheduled bind-handoff race have not been reproduced. Existing process locks, shell network policy and the D2 exception carry forward. Cross-session ownership and session-end shutdown require interactive verification before acceptance. The Windows job kill limit provides fallback if graceful shutdown cannot run.

Rust formatting, locked checking, both existing Rust unit tests, Vite production build and locked Windows release preparation passed. The normal source launcher was exercised with a verified cached release and remained open until explicitly closed. It reported successful unload and an empty job. Release SHA-256 was `35f1aa145cc00812683c0e62f8e7f03a63c1d710e15ad40ce1aa27f330c3651b`. WTS enumerated Services and the single Console session. Final process inspection found no NOVA desktop or Ollama process.

## D3 cross-session follow-up

**NOT TESTED.** On 30 December 2026 at 17:58:43 local time (UTC+05:30), Windows Terminal Services enumeration on JARVIS at `fb26962` showed session 0 (Services, no user) and session 1 (active Console, `JARVIS\Debjit`). There was no second interactive session for that Windows account. Cross-session single ownership and handoff after shutdown therefore remain unverified.

When a second supported session for the same SID is available, start NOVA in session A and wait for the owned Ollama service to become ready. Launch in session B and verify the switch-session notice, the original host and listener, and the absence of a second owned service. Close A normally and verify its unload, empty job and listener removal. Relaunch in B and verify a new owner and a ready dedicated listener. Record session IDs, process IDs and cleanup evidence from both sessions. D3 stays open until this sequence passes.
