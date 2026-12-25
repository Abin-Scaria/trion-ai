# TRION AI v1.0.0 MVP

This local Windows MVP integrates workstation telemetry, historical evidence, explainable diagnostics, local read-only assistant tools, owner-authorized system memory and feedback, and an allowlisted Windows Action Engine. Calculator launch was verified live. The refactored HUD and local Settings connect these flows.

**Experimental** — Median/MAD, Isolation Forest, drift and resource forecasts. Offline results are descriptive without anomaly ground truth. Storage lacks supported held-out comparisons.

**Disabled or unavailable** — Operational anomaly scoring, predictions and alerts, live Gemini, web research, Hey Trion wake detection and Malayalam. No provider credentials or speech assets are bundled.

**Owner acceptance pending** — Physical microphone capture, audible playback, real-world recognition, separately permitted sleep/lock checks, unverified app targets and real owner archive workflows. No live power operation was performed. Live Gemini requires separate authorization.

**Installation** — Windows desktop, Python 3.12 and Node 20.19+ on the 20 line or 22.12+. Standard-user privileges and loopback listeners. Start modules from PowerShell or use the launchers. [Installation](INSTALLATION.md)

**Limits** — Local authorization assumes control of the user account and owner key. SQLite deletion does not guarantee forensic erasure. Process scanning has a measurable latency tail, and sustained active voice performance is unmeasured. Overall historical coverage and labelled evidence require improvement. [Readiness](RELEASE_READINESS.md)

**Release scope** — Local source checkpoint and tag. Project license selection and external publication remain owner decisions. Follow the [release manifest](RELEASE_MANIFEST.md) and [roadmap](ROADMAP.md).

## Native desktop preview · 1.1.0-rc.1

The WinForms/WebView2 window hosts the existing TRION UI and production assets. The tray, startup setting, configurable shortcut, optional English greeting and live assessment are provided locally. This release candidate is an unsigned, framework-dependent Windows x64 portable package. Actual sign-in, audible playback, physical capture and device-specific acceptance remain pending. Browser mode and the v1.0.0 tag are retained. [Desktop architecture](DESKTOP_ARCHITECTURE.md)


## 2.0.0-preview.1 Â· Internal Windows preview

Since v1.0.0, TRION added WinForms/WebView2, a current-user DPAPI Vault, a scoped OpenAI-compatible local gateway, OpenCode setup and Activity Center. This preview adds bounded Live, local OCR and UI Automation, a dedicated Workbench with reviewable workflows, and a native text companion that can keep Live open when the dashboard is suspended. Screen capture and Workbench control require fresh dashboard consent after floating.

Use the unsigned, runtime-dependent Windows 11 x64 portable package in a writable directory. Install Python 3.12 x64, .NET 10 Windows Desktop and ASP.NET Core runtimes, and WebView2 Evergreen. Run `./install-desktop.ps1` explicitly for the local Python environment and shortcuts. Node.js and Vite are build-time tools. For install, cleanup and data locations, see `PORTABLE.md` in the package. For owner migrations and rollback, consult [installation](INSTALLATION.md).

Monitoring, evidence-linked diagnostics, local memory and text work without a hosted model. The gateway and OpenCode demo use a mock provider. Experimental anomaly and forecasting reports remain visible under readiness gates. Crossings describe unlabelled model output and do not establish accuracy. Operational ML, hosted audio or vision and arbitrary application control are disabled. Malayalam, Manglish voice, wake-word and acoustic barge-in are unavailable. Physical audio, physical emergency stop, multi-monitor, sleep and lock require owner acceptance.

The owner deployment is held until an exact prior backend rollback build can be independently reproduced and the owner approves restart. Fresh package testing uses a separate archive. Keep the previous version and its compatible SQLite snapshot. Preserve post-migration records separately before rollback. No release asset is authorized for public distribution. See [verification](PROGRESS.md), [performance](PERFORMANCE_REPORT.md), [security](SECURITY.md), and [readiness](RELEASE_READINESS.md).


## 2.0.0-preview.1 · Internal Windows preview

Since v1.0.0, TRION added WinForms/WebView2, a current-user DPAPI Vault, an OpenAI-compatible local gateway, OpenCode setup and Activity Center. This preview includes bounded Live, local OCR and UI Automation, a dedicated Workbench with reviewable workflows, and a native text companion. Screen capture and Workbench control require fresh dashboard consent after floating.

The Windows 11 x64 portable package is unsigned and runtime-dependent. Install Python 3.12 x64, .NET 10 Windows Desktop and ASP.NET Core runtimes, and WebView2 Evergreen. Run `./install-desktop.ps1` explicitly for dependencies and shortcuts. Node.js and Vite are build-time tools. See `PORTABLE.md` for install, cleanup and data locations and [installation](INSTALLATION.md) for owner rollback.

Monitoring, diagnostics, System Memory and Live text work without a hosted model. Gateway and OpenCode acceptance uses a mock upstream. Experimental anomaly and forecast results remain visible under readiness gates. Operational ML, cloud audio, multimodal inference and general application control remain disabled. Malayalam, Manglish voice, Hey TRION and acoustic barge-in are unavailable. Physical audio, emergency stop, multi-monitor, sleep and lock await owner acceptance.

Owner activation requires an exact rollback build and prior approval. Use a separate archive for preview testing. Keep the previous runtime with a compatible SQLite snapshot and preserve post-migration data separately before rolling back. See [verification](PROGRESS.md), [performance](PERFORMANCE_REPORT.md) and [readiness](RELEASE_READINESS.md).
