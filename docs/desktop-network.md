# Milestone 02 · D2 network review

Windows 11 build 26300, WebView2 159.0.4402.78, 30 December 2026. Milestone 01 accepted. Milestone 02 accepted with a documented D2 development exception. D1, D3, D4 and D5 were approved for the timelines in the [closure review](desktop-closure.md). The unresolved runtime finding below retains its technical status.

The tested release SHA-256 was `ee53b4d2125633609dc95ed869c87c1742f7527e9fc548e36f7ecdc2d762ad9f`, matching the previous review. The application was not rebuilt. The branch includes the previous uncommitted closure work and this targeted review.

| Check | Result | Basis |
| --- | --- | --- |
| Offline cached launch | PASS | Two disconnected launches, duplicate activation, visible page checks and cleanup passed. |
| Unexpected application-originated traffic | PASS | No unexpected app request identified in the static shell or traced asset loads. Scope is the tested startup and observation windows. |
| WebView2 runtime background traffic | UNRESOLVED | Configuration requests identified. The browser process also connected outside the Chromium log. Purpose and payload of the second pattern are unknown. |

## Online attribution

Compared release NOVA with a standalone local control using the same Wry 0.58.2 and Tao 0.38.0 versions and installed runtime. The control has a native window, `WebViewBuilder::new().with_html("<h1>Local control</h1>")`, and a close handler. No Tauri, NOVA code, scripts, external references or local server. Built only that control with Cargo offline. It isolates NOVA from common Wry/WebView2 behavior.

Used process-scoped WebView2 default-capture NetLog via `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS` and psutil socket snapshots on the observed host trees at roughly 40 ms plus enumeration cost. Fresh runs used separate test-only user data folders. The second comparison used NOVA's existing profile and the previously launched control profile. Times below are first observed socket times after host start. Socket counts need not match HTTP requests. All observed hosts and descendants exited. No traffic interception, TLS changes, unrelated traffic logging, system policy changes or firewall changes.

| Run | Host → WebView2 browser → network utility PID | Remote TCP port 443 | First observations (s) | Chromium evidence |
| --- | --- | --- | --- | --- |
| NOVA fresh, 10 s | 12356 → 7888 → 2392 | `2620:1ec:50::17` | 0.531, 2.313 | Two configuration GETs plus local assets |
| Control fresh, 10 s | 18472 → 3868 → 19384 | `2620:1ec:50::17` | 0.657, 0.891, 2.735 | Two configuration GETs |
| NOVA existing, 16 s | 19024 → 31304 (browser socket) | `2603:1046:c04:89f::2` | 2.734, 2.734 | Local assets only |
| Control reused, 16 s | 1968 → 3900 (browser socket) | `2603:1046:c06:906::2` | 2.625, 2.625 | No URL requests recorded |

The fresh runs each requested `config.edge.skype.com/config/v1/Edge/159.0.4402.78`. A DNS lookup matched the observed utility destination. Microsoft describes this [Experimentation and Configuration Service](https://learn.microsoft.com/en-us/deployedge/edge-configuration-and-experiments) as supplying configuration, feature rollouts and experiments. These GETs are independent of the React shell. No specific update check, diagnostic upload or SmartScreen event was established.

In the earlier [observations](desktop-closure.md), browser PID 2372 (host 29524) and browser PID 20652 (host 15764, test proxy) contacted `2603:1046:c04:104a::2`. The new warmed-profile sockets recurred in both applications at similar times with different addresses. No matching hostname was recovered from the scoped logs or DNS cache. Timing, similar addresses and process identity do not identify the service. The two connection patterns must not be conflated. The minimal control shows that no NOVA application content is necessary to trigger this behavior. No conclusion about transmitted data, necessity or safety follows from socket ownership alone.

Raw NetLogs are local only in `desktop/.cache/d2-{nova1,minimal1,normal,minimal2}/trace.json`. Keep traces, profiles and full command lines out of source control. The table deliberately omits request parameters and identifiers.

## Application review and policy

The cached launcher checks WebView2, source and locks and starts the release. Only explicit preflight queries the loopback inventory. The Tauri entry uses local bundled Vite output, no application invoke handlers, no external navigation logic and no application background network task. The React placeholder and production HTML use local JS/CSS and system fonts. No remote font, analytics loader, API fetch, or external links in the page. NOVA NetLogs showed `tauri.localhost` requests for the local bundles and favicon. The CSP limits scripts/styles to self and connections to IPC. It cannot govern all browser-process traffic.

No production flag, global policy or suppression of security services was applied. Microsoft [discourages production dependence on WebView2 flags](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/webview-features-flags). The [ECS policy](https://learn.microsoft.com/en-us/deployedge/microsoft-edge-webview-policies#experimentationandconfigurationservicecontrol) allows configuration-only or restricted behavior, but is an administrative setting and Microsoft discourages disabling communication. Neither setting establishes control over the separate browser sockets. [WebView2 privacy guidance](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/data-privacy) distinguishes required data, optional diagnostics and SmartScreen. Disabling protection, crash handling or updates to suppress an unidentified connection is unjustified.

Keep local-only rendering, restrictive CSP, the sandbox, TLS, security updates and SmartScreen. Explicitly constrain navigation and new windows before adding untrusted content. Keep secrets out of the webview and require backend authorization for future application egress. The owner accepted the runtime risk for continued development. Reassess before introducing sensitive renderer content, before milestone 05 sign-off and in the milestone 16 security review. Zero-egress claims require additional evidence.

## Cached launch test

**Verified offline on 30 December 2026.** Windows WLAN events 8003 and 8001 bracketed the two launches from 17:01:59 to 17:03:06 local time. The test observed zero physical adapters up and two default routes at all four trial boundaries. This explains why demanding zero routes is unreliable on this laptop. All 68 offline probe rounds from 17:01:59.547 to 17:02:32.156 failed to reach any of the three previously reachable TCP 443 targets (1.1.1.1, 8.8.8.8 and 2606:4700:4700::1111). Loopback succeeded every time. No sampled established external socket in the NOVA/WebView2 trees. These observations establish that startup does not require the online requests or runtime dependency downloads. They do not identify the contents of the online connections.

| Trial | Local interval | Primary / duplicate PID | UI checks and shutdown |
| --- | --- | --- | --- |
| 1 | 17:02:01–17:02:16 | 31880 / 30624 | Visible heading, description and status before and after restore, responsive foreground primary, exit 0, zero survivors |
| 2 | 17:02:17–17:02:32 | 30828 / 33572 | Same checks passed, exit 0, zero survivors |

Both trials ran the real cached batch launcher with only Windows system tools on PATH. The observed trees included six WebView2 processes per primary and no Node, Vite, Python worker or package manager. No monitoring errors. The log is local at `evaluation/results/offline-20261230-170113/events.jsonl` with SHA-256 `48715aedfe7e0dcd96ceb9ac332674c86253ecb844b12781e30fb1223b6027b2`.

`py -3.12 tests/windows_offline.py --rehearse` passed online. UI Automation verified the visible heading, description and status before and after minimize and duplicate activation. The launcher worked with only system tools on PATH. No sampled Node, Vite or Python worker descendant, no surviving tracked process. The Python observer runs outside that tree. Online baseline TCP probes reached both IPv4 targets and the IPv6 target, and loopback worked. A rehearsal cannot establish offline operation.

The first watcher required no default routes and no active physical links simultaneously. Windows recorded Wi-Fi disconnection from 16:58:57 to 16:59:17 but the condition never triggered. No launch occurred in this interval. A subsequent rehearsal exposed a race reading a terminated process through psutil. The revised test holds a process handle through exit and passed its online rehearsal.

`py -3.12 tests/windows_offline.py --wait --notify` waits up to 15 minutes for manual disconnection and displays a completion message. Run without arguments when already disconnected. It checks physical links and probes two IPv4 and one IPv6 address on TCP 443 throughout each trial. All three probes were reachable before disconnect. It also checks loopback and records default route counts at trial boundaries because a virtual route alone does not establish internet access. It never changes network settings. Leave the desktop untouched until both trials finish. Inspect the timestamped `evaluation/results/offline-*/events.jsonl` on the same laptop. Each trial requires visible accessible page elements, one restored foreground primary, responsiveness, normal exit and tracked cleanup within 15 s. Sampled process checks can miss very short-lived children. Accessibility checks do not assess pixel fidelity.
