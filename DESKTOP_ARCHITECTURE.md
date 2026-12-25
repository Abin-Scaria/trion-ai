
# Native Windows desktop · 1.1.0-rc.1

## Framework decision

TRION uses .NET 10 WinForms and the installed Edge WebView2 Evergreen runtime. The development machine had the .NET SDK, Desktop and ASP.NET Core runtimes, and WebView2. A single pinned WebView2 NuGet dependency supplies the host integration. Tauri also uses WebView2 on Windows, but would require an additional Rust and MSVC build setup here. Electron would ship a separate browser runtime. WinForms supplies native window chrome and NotifyIcon. Win32 RegisterHotKey supplies a single registered chord. A visible current-user Startup folder shortcut uses the standard Windows sign-in mechanism. Native resource measurements apply to this implementation and do not rank other frameworks. [Tauri prerequisites](https://v2.tauri.app/start/prerequisites/) · [WebView2 overview](https://learn.microsoft.com/en-us/microsoft-edge/webview2/) · [Windows startup applications](https://support.microsoft.com/en-gb/windows/experience/startup-boot/configure-startup-applications-in-windows?nochrome=true)

## Lifecycle and application boundary

The host starts a private loopback Kestrel listener, serves the React production build, and forwards only scoped API requests to loopback FastAPI. A random per-run request capability is injected by WebView2 into the local origin. An ordinary browser request lacks that capability. The host never starts Vite.

The Python companion verifies the exact loopback listening PID, known TRION module, checkout directory, selected SQLite path and healthy FastAPI identity before reuse. It refuses an unrelated or ambiguous service on that port. On an empty port it starts the existing FastAPI server. The database byte-range lock remains authoritative against duplicate collectors. An owned backend receives its normal lifespan cleanup when the companion input pipe closes. A reused backend stays running. The health watchdog can recreate the connection after a previously working backend exits.

A per-user instance pipe carries only the activation signal. Normal close or minimize can hide the window and suspend WebView2. Tray Exit revokes desktop-session voice/action leases and gracefully stops only owned services. Window bounds and preferences are saved locally. The source host uses the existing checkout archive. The portable build uses the current user's LocalAppData archive and preserves it across in-place updates.

## Startup and controls

Startup progress reports observed service checks. System Memory and the Action Engine are reported as owner-locked when their protected endpoints reject an unauthenticated read. The optional startup assessment combines real current readings with observed diagnostic findings and limitations. Startup does not trigger voice listening, scoring or corrective actions. The English greeting requires an explicit preference, real readiness and nonzero volume. Sign-in tray startup is quiet. Preferences include a name supplied by the owner, delay, motion, mute and shortcut. A startup shortcut is created only after a native owner confirmation.

## Security

The WebView accepts only the application origin and fixed page routes. External user-initiated HTTPS windows open in the default browser. Web permissions, downloads, frames, remote WebView requests and host objects are denied. The three IPC operations are read preferences/status, save validated preferences and retry service checks. There is no shell or filesystem bridge. An unlocked owner key stays in renderer memory, with bounded ephemeral native retention only for cleanup of sessions that the view already authorized. Backend owner checks and exact power confirmations still apply. [WebView2 security guidance](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/security)

The Windows package is unsigned and framework-dependent. See [installation](INSTALLATION.md), [acceptance](ACCEPTANCE_TESTS.md) and [profiling](PERFORMANCE_REPORT.md).
