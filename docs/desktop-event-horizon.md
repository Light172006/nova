# Milestone 07 · Event Horizon

The packaged app opens in Local runtime mode. Select **Review** in the header to use the ten synthetic phases. Mission Control identifies the source as **Synthetic data** in review mode. In the composer, enter a message for a short follow-up example, or enter “detailed guide” for lists, code and a citation. **Exit review** returns to the current read-only native status. Only the panel and focus preferences persist locally.

## Component architecture

- `AppShell` owns the layout, modeless inline panels and modal drawers. Width changes select the panel presentation independently of saved visibility. Focus mode hides both panels while retaining the console.
- `state.ts` keeps runtime, fixtures, preferences and console state in one reducer. It imports the generated protocol contracts and uses the existing validated status projection through `runtime-status.ts`. Fixture actions update local state.
- `CustomizationPanel` previews appearance and settings categories. `MissionControl` presents runtime, telemetry and synthetic activity periods. The center uses `ParticleGlobe`, `LatestResponse`, `Composer` and `ApprovalReview`.
- The response formatter constructs React text, paragraphs, emphasis, lists and selectable code. Citation data is displayed as text. Clipboard writes require the Copy action and only copy the visible fixture response. Positive confirmation is disabled. Deny dismisses the fixture locally.

The native window chrome, CSP, origin policy, renderer capabilities and Rust/Python boundary are inherited from Milestone 06. The only renderer command remains `runtime_snapshot`. The D2 exception is limited to the existing status projection and nonsensitive UI content. The font bundle contains Latin WOFF2 subsets of Inter, Space Grotesk and IBM Plex Mono from Fontsource 6.0.2, with system fallbacks and SIL OFL notices in `desktop/public/licenses`.

## Static globe

The renderer seeds a 3D cloud on an organic spherical surface, with denser curved folds and a sparse interior. Broad and fine radial displacement determine the silhouette. Perspective projection, a bounded proximity grid and node degree limits produce irregular filaments. The SVG paints rear filaments and particles before the foreground. It batches paths by depth-derived opacity, color and stroke width. Selective node halos and ice-white highlights give the brighter folds depth while leaving open areas translucent.

The renderer accepts phase, palette, density, reduced-motion preference and an optional normalized audio input for a future renderer. Geometry is cached per density. Phase changes alter the visible nodes, color, lighting and filament emphasis. Text editing does not regenerate the artwork. The SVG is the fallback surface for Milestone 11.

| Milestone 11 phase | Intended motion |
| --- | --- |
| Booting and Shutting down | Assemble particles at startup and disperse them at shutdown |
| Idle | Rotate slowly with gentle organic surface deformation |
| Listening | Form audio-reactive surface ripples |
| Thinking | Shift network connections through the interior |
| Speaking | Expand waves using playback level |
| Executing | Move energy through focused paths |
| Awaiting confirmation | Use restrained, synchronized pulses |
| Error and Reloading | Use a brief degraded disturbance or soften and rebuild the network |

Continuous animation, WebGL, graphics pressure measurements and live audio input belong to Milestone 11. Reduced motion and renderer failure retain the phase label, controls and static fallback.

## Verification

Run `npm test` and `npm run test:ui` from `desktop`. The component suite runs against the Vite production build using installed Microsoft Edge and the packaged CSP. Set `NOVA_UI_SCREENSHOTS` to a local output directory to save its screenshots. Level and period data are deterministic. Rendering tests cover 1× to 2× device scale and reduced work areas. Edge emulation and Windows DPI verification are tracked separately.

From the repository root, prepare and open the release with `setup.bat -Prepare` using the existing isolated desktop Python interpreter in `NOVA_PYTHON_EXE`. Run `python tests/windows_event_horizon.py <output-directory>` while the NOVA window is foreground. This uses the verified release window and checks actual UI Automation names before capturing. The Windows evidence records capture dimensions and native DPI. Close NOVA before running `python tests/windows_offline.py --rehearse` to verify the cached launcher, duplicate activation, worker readiness and shutdown. The launcher fixture now checks Event Horizon, Latest response, worker readiness and unavailable chat controls through UI Automation.

The packaged release was examined at 1440 × 900 and 960 × 640 logical pixels. The capture set covers the default runtime, idle review, focus mode, narrow layout, customization drawer, expanded response, pending confirmation and error. Native UI Automation verified the composer, drawer focus restoration and keyboard denial at 100%, 125%, 150% and 175% using `--check-scale` after selecting the scale in Windows Settings. The display was restored to 125%. The active display's standard scale picker ends at 175%. Native 200% remains open as [M07-01](engineering-backlog.md). The Edge test used all five scale factors, including 200%.

The standard idle sphere contains 835 particles and 1,789 filaments. The low and high presets produced 442 / 874 and 982 / 2,118 respectively. The extracted palette pairs for ordinary text, telemetry, phase labels and active controls exceed 4.5:1 on the main, panel and raised backgrounds. Windows UI Automation and Edge keyboard checks covered the named controls, visible focus, modal focus restoration and Deny. Reduced motion and forced colors were checked in Edge.

The final release SHA-256 was `3127e22cda776b9b1a46ea5fb4ad7c7c549d1304728a8f3f33c8b728da4db132`. The cached launcher rehearsal restored and focused the original window, kept the worker ready, then unloaded the model and emptied the owned job on close. The rehearsal was connected. Milestone 02 remains the offline baseline.

TypeScript and Vite production build passed. Edge passed 12 reducer, geometry and component tests. The accessibility tree exposed polite phase and response live regions. Shared protocol validation passed 28 valid and 22 invalid fixtures. The existing isolated desktop interpreter passed 39 Python protocol tests with the existing optional PySocks warning. The prior 532-test Python result remains the baseline.

## Targeted M07-01 closure attempt

On 1 January 2027, Windows Display Settings showed 1920 × 1080 at 175% before this verification. This gives approximately 1097 × 617 logical pixels before taskbar and window chrome. The standard scale menu ends at 175%. The user entered custom scaling of 200% during inspection. Windows displayed “The custom scale factor won't be applied until you sign out.” The current session therefore still uses 175%. At 200%, the full display is expected to provide 960 × 540 logical pixels, with a smaller available app client area. Measure the actual work area and client dimensions after signing back in.

| Remaining acceptance gate | Status | Evidence |
| --- | --- | --- |
| M07-01 native 200% layout, keyboard, scrolling and screenshot inspection | NOT TESTED | Custom 200% is pending Windows sign-out and sign-in. |
| Restore display settings after native verification | NOT TESTED | Restore the recorded original 175% at 1920 × 1080 after completing the checks. |

Closure is blocked pending the user's Windows sign-out and sign-in. Resume with the prepared release, verify the actual 200% DPI and logical work area, then exercise the composer, both drawers, long response scrolling and keyboard Deny. Restore the recorded original display configuration after verification.

After sign-in, the prepared release launched at 192 DPI. The maximized client measured 1924 × 1039 physical pixels, approximately 962 × 520 logical pixels. The native default-runtime screenshot was captured and inspected. The automation entered review mode but failed its composer-focus assertion, and its cleanup returned to local runtime. The remaining interactive checks and review screenshot are unverified. Display Settings reports that turning off custom scaling requires signing out. The user subsequently requested restoration to 125%.

### Responsive remediation

The next session started at the requested 125% on the 1920 × 1080 display. At a 962 × 520 client, both the packaged release at 125% and the controlled Edge test at device scale factor 2 accepted a pointer click on the review composer. This does not establish the cause of the earlier native 200% focus failure. The Windows fixture now waits for review mode and asserts focus on the editable control itself. It reports the actual focus on failure and checks both drawers, response scrolling, automatic Deny focus and focus restoration after keyboard denial.

The short-window screenshots did reveal an expanded-response defect. The composer extended below the viewport. A 962 × 520 browser assertion reproduced the clipping before the fix. At heights up to 560 CSS pixels, expanded response and approval views now reserve less height for the globe, and the expanded response scrolls within a shorter pane. The default and minimum layout tests, approval focus, drawer behavior, and the 962 × 520 regression passed in the seven targeted frontend tests.

| Remediation acceptance gate | Status | Evidence |
| --- | --- | --- |
| Short-window response clipping | PASS | Reproduced and fixed at 962 × 520. The regression asserts the whole composer input stays in the viewport with the response expanded. |
| Default and minimum layout regressions | PASS | Targeted frontend tests passed at 1440 × 900 and 960 × 640. |
| Corrected packaged release at 962 × 520 and 125% | PASS | Native composer focus, both drawer exits, response scrolling, Deny focus, and keyboard denial with focus restoration passed. Inspected the expanded-response screenshot with the composer fully visible. |
| Final native 200% check | PASS | Corrected cached release passed at 192 DPI and 960 × 518 logical pixels. |
| Display restoration after final check | PASS | After sign-in, Windows reported 120 DPI (125%) at 1920 × 1080. |

### Native 200% closure

The corrected release launched from the cache at native 192 DPI. Windows reported a 1920 × 1080 physical work area, equivalent to 960 × 540 logical pixels. The maximized NOVA client measured 1920 × 1035 physical pixels, approximately 960 × 518 logical pixels.

The Windows fixture exited successfully. The pointer click focused the actual editable composer in idle review. Escape closed each drawer and restored focus to its opener. Tab reached the expanded response, and End scrolled to its closing text. The approval preview focused Deny automatically, kept Confirm move disabled, accepted keyboard denial and returned focus to the review phase picker. Inspection of the native idle, expanded-response and approval screenshots confirmed the globe and controls fit the short client, including the full composer below the expanded response. The previous focus failure did not recur under these checks.

Windows display restoration is complete. After the user signed back in, a per-monitor DPI-aware check verified 120 system DPI (125%) and a 1920 × 1080 physical display.

**APPROVE Milestone 07.** M07-01 and display restoration both passed.
