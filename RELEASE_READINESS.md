# Day 14 release readiness

| Capability | Status | Evidence or release boundary |
| --- | --- | --- |
| Local telemetry, diagnostics, text assistant | Implemented and live verified | Loopback API and Edge workflows used real Windows data and local evidence. |
| Owner System Memory and feedback | Implemented and automatically verified | The live archive was read-only during verification. Mutating and deletion workflows used disposable data. |
| Obsidian HUD and Settings | Implemented and live verified | Desktop and mobile captures, keyboard focus, viewport and reduced-motion checks. |
| English push-to-talk and local synthesis | Implemented but awaiting owner acceptance | Windows inventory, in-memory recognition and device-free synthesis plus mocked microphone lifecycle. Physical capture, audible playback and self-trigger checks remain pending. |
| Hey Trion | Unavailable | Windows phrase grammar produced false matches and missed exact matches. No verified custom model was available. |
| Malayalam speech | Unavailable on tested configuration | No Malayalam recognizer or voice was installed. A multilingual third-party model was considered but not downloaded. |
| Registered action engine | Implemented and live verified for Calculator | Other installed targets resolved. External sites and private application contents were left untouched. |
| Lock, shutdown and restart | Implemented and automatically verified | Mocked dispatch, timeout, replay, expiry, lock and countdown tests. Live disruptive and sleep tests require separate owner approval. |
| Gemini and web research | Disabled | Mocked ADK, explicit opt-in boundaries and live local fallback verified. Live Gemini unverified. |
| Statistical and Isolation Forest candidates, CPU/RAM/storage forecasts | Experimental | Fresh unlabelled replay is descriptive. Formal readiness gates remain unmet. |
| Operational ML and predictive alerts | Disabled | Gates preserved. No retraining or promotion. |
| Portfolio publication, remote deployment, mobile | Deferred | Outside the Day 14 engineering scope. |

**Day 15 decision**. A local-first portfolio demonstration can show the verified routes and controls after owner review. Market hands-free, Malayalam, live Gemini and operational ML only after their corresponding acceptance gates are met. Treat physical voice acceptance as a medium-priority blocker for claiming working voice on the owner's hardware. Failed wake reliability is a high-priority blocker for a hands-free claim. Known dependency scans passed after the project-local pip update. Evidence of absence is limited to the checks documented in SECURITY.md and PROGRESS.md.

The owner runbook and measurement conditions are in [ACCEPTANCE_TESTS.md](ACCEPTANCE_TESTS.md) and [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md).

## Day 15 local release decision

The verified functionality and reproducibility checks support the local Windows MVP. Physical voice and live provider acceptance continue as optional follow-up. Hands-free voice, Malayalam and operational ML remain unavailable or disabled as shown above. External publication remains pending owner approval and license selection. Check [release notes](RELEASE_NOTES.md) and the [source manifest](RELEASE_MANIFEST.md) before publishing.

## Native desktop release candidate

The package is an unsigned prerequisite-dependent preview. Do not promote it to final before verifying real sign-in behavior, audible voice, and installation on another eligible Windows environment. Operational ML, Hey Trion, Malayalam, live Gemini and web research remain gated or unavailable. See the native verification entries in [Progress](PROGRESS.md).


## Day 25 · v2.0 internal preview only

| Capability | Classification | Boundary |
| --- | --- | --- |
| System monitoring and diagnostics | Verified on actual Windows | Owner telemetry and local diagnostics passed through Edge. The updated owner instance awaits activation. |
| Statistical anomaly detection and Isolation Forest | Experimental | Frozen candidates replayed chronologically. Coverage and labels remain insufficient. |
| CPU, RAM and storage forecasting | Experimental | CPU and RAM have preliminary holdouts. Storage has no fresh pairs. Operational outputs stay disabled. |
| Adaptive recommendations and System Memory | Verified with isolated fixtures | Real archive remains empty. Ranking requires distinct attempted cases with usable feedback. |
| API Vault and API Gateway | Verified with isolated fixtures | Windows current-user DPAPI and gateway policy checks passed. Hosted routes are mock-only and paid dispatch is disabled. |
| OpenCode | Verified with isolated fixtures | Installed CLI completed against a mock upstream. Owner configuration hash matched. Other coding-tool connect flows remain at their documented integration status. |
| TRION Live and floating orb | Verified on isolated Windows | Verified text while the WebView was suspended. Handoff releases screen and Workbench permission. |
| English voice | Awaiting owner acceptance | Installed en-US recognizer and voice, in-memory recognition and device-free synthesis verified. |
| Malayalam, Manglish, Hey Trion and acoustic barge-in | Unavailable | No validated language or wake model. Mixed input routed on supported English keywords only. |
| TRION Vision | Verified with isolated fixtures | Consented dashboard capture and revoke paths. Physical picker, multiple monitors and native target overlays await acceptance or implementation. |
| Cloud audio and multimodal reasoning | Disabled | No authorized adapter with verified usage and billing constraints. |
| Computer Use and agentic workflows | Verified on isolated Windows | Only the owned Workbench supports bounded input and multistep workflows. General application adapters are disabled. |
| Emergency stop | Verified on isolated Windows | Orb stop and a targeted native shortcut message. Physical hotkey and sleep or lock recovery await the owner. |
| Windows startup | Verified with isolated fixtures | Real sign-in and updated owner activation await approval. |
| Security and performance | Verified on isolated and owner Windows scopes | See dependency, privacy and measured coverage limits in [Security](SECURITY.md) and the [performance report](PERFORMANCE_REPORT.md). |

High blockers for stable release are pending owner activation, an exact rollback pair, physical audio and Windows lifecycle acceptance, and floating capture/control if claimed. Medium blockers include provider authorization and billing verification, the untested cross-account DPAPI isolation check, and sustained active audio, Vision and Workbench performance. Native shortcuts and multi-monitor usability still need owner checks. No critical defect was identified in the exercised scope. Package the next build for internal preview and keep all gated modes explicit.


## Day 26 · 2.0.0-preview.1

Fresh-install qualification and activation of the owner archive are separate decisions. The older portable candidate ran and verified its schema 3 snapshot in isolation. Exact provenance for the running owner's Python backend remains unavailable, so owner activation stays blocked. Keep physical acceptance entries pending until the owner tests the updated application. The preview is for internal use with a separate archive. Public distribution also requires owner approval, license selection and resolution of full-history privacy findings.


## Day 27 · Activation gate

Day 27 verified the prior portable runtime against the protected schema 3 owner archive and matched the existing service's OpenAPI contract and selected reads. This qualifies as a compatible recovery candidate. Exact source identity remains unknown. Both compatible-recovery acceptance and restart authorization are pending. Owner desktop, physical audio, Vision, Workbench, emergency stop and Windows lifecycle acceptance remain pending. The existing internal preview package and tags are unchanged.


## Day 27 · Owner activation verified

The tagged preview is running on the owner archive with schema 7 and a single loopback collector. Prior owner history and protected files passed preservation checks. The desktop dashboard and owner-key API checks passed. The compatible schema 3 rollback remains available. Exact provenance for the prior running Python process remains unknown. Physical acceptance still requires the owner's observed results. Internal preview classification and release tags remain unchanged.

The final acceptance preflight passed live API and browser route checks. Owner acceptance remains open at the native floating-orb check, followed by microphone, playback, Vision, Workbench, physical emergency stop and desktop lifecycle checks.

## Day 28 · Development build

The owner accepted Day 27 deployment. Owner-reported audible playback passed. The original CPU recognition attempt failed and the physical retest stopped at the owner's request. Physical CPU and RAM recognition, echo, mute and capture release remain open. The microphone stays off.

The companion is verified in an isolated native build. Deployment needs separate restart authorization. Visual capture and Workbench control retain dashboard consent. The non-activating orb can display task state and request scoped controls, but a live capture or control lease ends on handoff. The recognition trial remains gated on download approval. General application control is outside this build.

## Day 29 · Isolated build

The Day 28 desktop candidate is staged and the running backend exposes the required Live routes. Full history needs the matching backend. The owner deployment remains pending approval. The Day 29 development build passed isolated application checks. Native Calculator and browser fixtures are available for further evaluation. Existing Notepad sessions are excluded, VS Code editing is disabled and independent floating Vision remains unavailable. Physical voice acceptance and the optional model trial remain open.
