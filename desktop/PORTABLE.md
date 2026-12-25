# TRION AI 2.0.0-preview.1 for Windows x64

Extract the entire archive into a writable directory. Windows paths with spaces are supported. Install Python 3.12 x64, Microsoft .NET 10 Windows Desktop Runtime and ASP.NET Core Runtime, and Microsoft Edge WebView2 Evergreen Runtime if they are missing. The package uses installed runtimes and is unsigned. No administrator privileges are needed for TRION itself. Follow your normal Windows installer and trust policies for prerequisites.

Use Windows 11 x64. Windows 10 and ARM64 package acceptance are pending. Allow disk space for the extracted package, Python environment and a growing local archive.

In PowerShell, run `./install-desktop.ps1`. Add `-DesktopShortcut` to create a desktop shortcut. Setup installs Python dependencies from the configured index or an owner-provided wheel cache. Network access is required when packages or prerequisite installers are unavailable locally. After setup, monitoring, diagnostics, memory, Workbench and Live text run locally. The production frontend needs no Node.js or Vite at runtime. Launch from Start or open `app/TRION AI.exe`.

The archive has no owner telemetry, memory, feedback, model candidates or credentials. An installed portable copy creates a fresh archive under the current user's LocalAppData/TRION AI on first start. The source-checkout host continues to use the existing checkout database. If the selected backend port is occupied by a service using another database, release that port through its original launcher before opening the portable copy. TRION refuses to reuse that different database.

Exit from the tray before updating in place. Replacing application files leaves the user archive untouched. For uninstall, use uninstall-desktop.ps1 to remove only matching shortcuts, then remove the extracted program directory if desired. Uninstall preserves the user archive and never deletes credentials or historical data automatically.

Sign-in startup, physical audio, screen capture, Workbench input and external requests have separate controls. Physical voice, emergency stop and multi-monitor acceptance are pending. Restore the dashboard and grant fresh consent for screen capture and Workbench after floating. See `RELEASE_NOTES.md` in the package for preview limitations.
