# Milestone 03 implementation and Windows verification

## Basis

Milestone 01 was approved. Milestone 02 was accepted with the scoped [D2 exception](desktop-network.md). Verified GitHub branch `feat/nova-desktop-network-closure` at `2c43451d05d7da2ab66def8bb1dfc8b424c6d3ba`, then created `feat/nova-owned-ollama-service` at that revision. The owner defined the initial support scope as native Windows desktop, one user, one interactive session and local inference. D3 is a deferred prerequisite for multi-session support. See the [engineering backlog](engineering-backlog.md).

## Lifecycle and boundaries

- The Windows host creates a non-inheritable kill-on-close Job Object. It passes the job with the Windows process creation attribute before a suspended child exists, checks membership, then resumes. If creation, membership or resume fails, the child cannot continue. Job assignment at creation avoids an orphaned suspended process if the host dies before resume. General handle inheritance is disabled. The current worker has no application protocol or renderer IPC. There is no user application launch path in this milestone.
- A supervised preparation child copies installed Gemma 2 2B and optional all-minilm manifests and hash-verified blobs into `desktop/.cache/owned-models`. This is a persistent private snapshot, currently requiring about 1.6 GB plus the embedding model. The private Ollama service has pruning and cloud disabled and receives its address and store in its child environment. No pull request is issued. The source store is only read. Interrupted copies can leave private partial files, which subsequent preparation replaces. There is no automated size management.
- The host reserves a high IPv4 loopback port and releases the reservation just before starting Ollama. Python holds an OS process handle and checks the IPv4 listener table before each scoped request. It requires the exact spawned server PID on 127.0.0.1. If a foreign listener is observed during startup, Rust terminates the attempted job, verifies it is empty, and tries again, with three total attempts. The PID check does not authenticate a same-user adversary or make bind and connect atomic.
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

At the initial milestone 03 delivery, the Python suite passed **405 tests**, with one existing optional PySocks warning. Windows collision coverage then used an occupied loopback socket with a different OS owner. An injected HTTP warm failure verified no ready state. The native missing-source case covered startup cleanup. The initial run did not reproduce a bind-handoff race or a real Ollama runner warm failure. The supported-scope follow-up below supersedes the initial scope and test status.

Rust formatting, locked checking, both existing Rust unit tests, Vite production build and locked Windows release preparation passed. The normal source launcher was exercised with a verified cached release and remained open until explicitly closed. It reported successful unload and an empty job. Release SHA-256 was `35f1aa145cc00812683c0e62f8e7f03a63c1d710e15ad40ce1aa27f330c3651b`. WTS enumerated Services and the single Console session. Final process inspection found no NOVA desktop or Ollama process.

## D3 cross-session follow-up

**DEFERRED — TARGET ENVIRONMENT UNAVAILABLE.** On 30 December 2026 at 17:58:43 local time (UTC+05:30), Windows Terminal Services enumeration on JARVIS at `fb26962` showed session 0 (Services, no user) and session 1 (active Console, `JARVIS\Debjit`). There was no second interactive session for that Windows account. The owner declined a VM and revised the milestone 03 acceptance requirement. Native single ownership and handoff across sessions remain unverified.

The [D3 lab runbook](desktop-d3-lab.md) retains the two-session setup and evidence requirements. Complete that test before claiming multi-session Windows support.

## Supported-scope closure follow-up

The checkout is based on `d8690ad` on `feat/nova-owned-ollama-service`. This pass preserves the SID-scoped global mutex, protected local owner record and cross-session refusal. Simulated session IDs exercise current, different, unknown and zero-PID cases. The existing tests exercise matching and unexpected descriptor SIDs against actual Windows kernel objects. They do not log on under a different user. The existing absent-local-owner fixture simulates the cross-session notice.

Rust uses a separate job for each service attempt. A controlled foreign listener occupied the original port after reservation release. The fixture verified recovery on a different port, no connection to the foreign listener or port 11434, explicit unload, empty job and listener removal. The fixture left the foreign socket open while verifying recovery. A fast server exit, an HTTP 500 on warm-up and an abruptly terminated worker each reached failed status and left no tracked children or owned listener. Each subsequent scenario could start its own primary. When a ready primary received a duplicate launch, the test observed the same primary job PIDs, ready status and listener. The duplicate exited without spawning children.

The verified release now handles confirmed `WM_ENDSESSION` on its window and cleans up through Tauri's exit callback as well. The window-only test first sent a canceled message and verified the service stayed ready. It then sent a confirmed message and verified explicit unload, an empty job, listener removal and a normal host exit. No Windows sign-out was performed. Job kill-on-close remains the fallback if Windows ends the process before graceful cleanup can finish. [Microsoft message behavior](https://learn.microsoft.com/en-us/windows/win32/shutdown/wm-endsession)

The worker resolves and rejects overlapping installed and owned model-store paths before writing. A regression test covers a same-store alias. The owned endpoint maintains proxy bypass, refusal to follow redirects, remote-model verification and per-request local listener checks. Those checks are subject to a check-to-connect race against deliberate local interference. See the backlog for the scope limit and future evidence.

An earlier concurrent run reported an empty job without confirmed unload. It exposed the need to keep processing other model unloads after a transient HTTP failure and to distinguish graceful unload from forced job cleanup. The worker now retries within the shutdown budget, preserves an error type and HTTP status on failure, and only reports success after observing empty residency. The retry behavior is unit tested. A fixture request timeout during the independent CPU model warm-up was corrected separately.

The isolated real-model rerun passed. The independent fixture kept all-minilm CPU-resident on 11434 with unchanged inventory while NOVA's dedicated service ran Gemma fully on the GPU and verified chat and embeddings. Its device-wide readings were 1,564 MiB before the NOVA launch, 4,228 MiB loaded, and 1,570 / 1,564 / 1,564 / 1,560 / 1,564 / 1,564 MiB after exit. The owned service reported empty residency, the job was empty, and the independent service stayed alive until fixture teardown. These readings include other desktop GPU usage. They do not establish simultaneous GPU residency on two servers.

Full Python regression suite: **407 passed**, with the existing optional PySocks warning. Rust formatting and **3 Rust tests** passed. The latest outstanding work and evidence criteria are in the [engineering backlog](engineering-backlog.md). Milestone 04 remains on hold.

The final release's forced-host-kill trial warmed Gemma with full GPU placement. No tracked descendants survived. Device-wide VRAM was 1,611 MiB before launch, 4,103 MiB loaded and 1,576 / 1,610 / 1,610 / 1,569 / 1,573 / 1,573 MiB afterward. A forced kill cannot confirm an explicit unload request. The separate normal-close trials cover that path.

Locked release preparation, production frontend build and the prepared launcher passed. Final executable SHA-256 `621d090c218d4660f2954b5bf3aafb5c52373adbcc210ea91c76634828810d1a`. The Windows native ownership suite passed same-session focus, matching copy, modified image refusal, recovery after forced termination and at three boot timings, five simultaneous launches with one primary and no secondary dialogs, malformed or unexpected records, simulated missing record, stale PID and post-fixture recovery. Those ownership-only runs used a missing-model fixture. The ready-primary duplicate scenario separately verified service exclusivity.

**Milestone 03 approved by the owner** for native Windows desktop with one user, one interactive session and local inference. D3 remains deferred, and real cross-session verification is required before claiming multi-session support. The other outstanding items retain their backlog acceptance criteria. Milestone 04 remains on hold.
