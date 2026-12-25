# Install and run TRION on Windows

## Prerequisites

Use a standard Windows desktop account. This release targets Python **3.12** and the Vite Node engine range **20.19+ on Node 20, or 22.12+**. Local verification used Windows build 26300, Python 3.12.10, Node 24.14.0, npm 11.9.0 and installed Edge. The project lives at any writable checkout path, including paths with spaces. Launchers resolve paths relative to their own directory.

1. Open the repository in PowerShell. Run `.\setup.ps1 -Development` to install runtime and test packages in `.venv` and install the frontend lockfile when `node_modules` is absent. Add `-Assistant` only for the optional ADK/Gemini packages. If rebuilding an existing frontend dependency tree, run `npm.cmd ci` from `frontend`.
2. Run `.\start-trion.ps1`. It verifies loopback health and opens the local dashboard. Add `-NoBrowser` for unattended startup. The first backend startup creates `data/telemetry.sqlite3`, applies additive SQLite migrations, and generates a separate owner key. A per-database collector lock protects against duplicate writes.
3. To unlock System Memory, read the key locally with `.\.venv\Scripts\python.exe -m backend.memory_access` and paste it only into the local owner field. Keep the key private. Use the System Memory lock control when done.
4. Use `.\stop-trion.ps1` for launcher-managed services. Reused services stay running. The managed backend follows the FastAPI lifespan shutdown, which releases voice resources and cancels pending actions. If a managed shutdown is unconfirmed, review its ignored log under `data/launcher/`.

## Manual equivalent

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m backend
```

In a second PowerShell terminal:

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

Keep both terminals open and use Ctrl+C in their original terminals for graceful shutdown. This path also works where local script execution is restricted. TRION does not change Windows execution policy. The backend accepts `--database`, `--port`, retention and sample interval flags. The frontend defaults to `127.0.0.1:5173`, and its proxy defaults to `127.0.0.1:8000`. Set `TRION_BACKEND_PORT` for a different local port. The launchers can test an isolated database using `-Database` with different ports, such as `-BackendPort 8001 -FrontendPort 4173` on both start and stop.

## Optional configuration

The backend reads process environment variables. [The sample environment file](.env.example) lists the Gemini settings. The file is an example and is not automatically loaded. Configure `TRION_ENABLE_GEMINI=1`, an account-available `TRION_GEMINI_MODEL` and the key securely in the backend environment only after explicit consent. The HUD also requires a per-view opt-in for external requests. Keep keys out of source, browser variables and shared transcripts. Web research is disabled.

English voice uses an installed local Windows desktop recognizer and voices. Open the AI Assistant, unlock ownership, explicitly enable push-to-talk and review the transcript. Microphone permission and audible playback need manual acceptance. Hey Trion and Malayalam are unavailable.

## Verification and troubleshooting

- Run `pytest` through the local Python executable. In `frontend` run `npm.cmd test`, `npm.cmd run typecheck` and `npm.cmd run build`. For live Edge cases set `$env:TRION_VERIFY_LIVE='1'` while default local services are running.
- Use `Invoke-RestMethod http://127.0.0.1:8000/health` and the same path on port 5173 to check the direct service and proxy.
- An occupied port or collector lock often means an instance is already running. Use the healthy existing instance or stop it from its original terminal. Preserve the lock file and database.
- For missing Windows speech components or microphone access, keep using the text assistant and follow the [owner acceptance checks](ACCEPTANCE_TESTS.md). No network speech service is required.

The Windows Python constraints pin transitive versions verified together. Additional packages remain opt-in through requirements-assistant.txt. Setup and the launchers were exercised separately in disposable directories and ports.

## Native Windows desktop preview

From the checkout, keep the existing Python environment and run `build-desktop.ps1`. This builds the React production assets and prints the path to the versioned Windows executable under `data/desktop-build/`. Keep the original services running during the build. A verified backend using the same checkout and database can be reused, subject to the owner upgrade checks below.

For the unsigned win-x64 portable archive, extract the complete ZIP. Install Python 3.12, .NET 10 x64 Desktop and ASP.NET Core runtimes, and the Microsoft Edge WebView2 Evergreen runtime if needed. Run install-desktop.ps1 inside the extracted directory. Add -DesktopShortcut if desired. No Node.js or Vite is needed at runtime. The source checkout needs Node.js to build the assets. The archive documentation describes the separate user archive, in-place updating, and shortcut removal. Normal uninstall preserves all owner data. See [portable instructions](desktop/PORTABLE.md).

## Coding tool integrations

Unlock **API Manager**, start **Gateway**, then open **Integrations**. For supported OpenCode installations, choose **Connect OpenCode**, review the preview and approve it. Select the default model option only if you want to change the current-user default. Restart OpenCode normally after the change when needed. Project, custom and managed settings can override the resulting default. TRION does not change those scopes. Automatic setup requires Windows npm OpenCode 2.2.1 and one unambiguous global config. The verified virtual model is `trion-auto`. The integration sets OpenCode's output limit to 512 tokens and uses the configured gateway context allowance. A working completion still needs an authorized route with adequate model context and tool support.

| Tool | Setup |
| --- | --- |
| OpenCode 2.2.1 | Automatic on supported Windows npm installations. Uses the v2 providers map and a Windows-protected file reference. [OpenCode](https://opencode.ai/docs/providers/) |
| Cline | OpenAI Compatible provider with a scoped API key, endpoint and model. [Cline](https://docs.cline.bot/provider-config/openai-compatible) |
| Continue | Local YAML model with `provider: openai`, `apiBase`, `model: trion-auto` and an `apiKey` secret reference. Keep the token out of committed YAML and project files. [Continue](https://docs.continue.dev/customize/model-providers/top-level/openai) |
| Aider | Set session-local `OPENAI_API_BASE` and `OPENAI_API_KEY` and select `openai/trion-auto`. Avoid a persisted global environment override. [Aider](https://aider.chat/docs/llms/openai-compat.html) |
| Roo Code | OpenAI Compatible provider with the loopback endpoint, scoped key and model. [Roo Code](https://docs.roocode.com/providers/openai-compatible) |
| Kilo Code | Add a custom OpenAI Compatible provider in the VS Code extension. Select Chat Completions. [Kilo Code](https://kilo.ai/docs/ai-providers/openai-compatible) |
| Custom client | Chat Completions and authenticated model discovery under `http://127.0.0.1:8765/v1`. Use the token for that client only. |
| Cursor, Claude Code, Codex CLI, Windsurf | Detection candidates. Compatibility remains unverified. |

For manual clients, use **Copy endpoint**, **Copy model ID** and **Create client token**. Paste the one-time scoped token into the application's supported secret field. Model discovery marks the connection only after an authenticated model-list request. Protocol support does not establish full editor or live-inference compatibility.

**Disconnect** revokes the token. TRION restores the original automatic configuration only if the file still matches the applied hash. After newer external edits, review and remove the TRION provider/default reference manually. The DPAPI backup remains local.


## Day 25 controlled owner upgrade

Verify the actual TRION desktop and collector by executable ancestry, start identity, database path and loopback health. Check active gateway connections and archive preferences, encrypted vault material if present, coding-tool configuration and authenticated model files. Make a SQLite online backup inside a protected owner-only directory. Check integrity and validate a migration on a separate copy. Never transplant live SQLite sidecars.

Before any stop, verify the precise rollback desktop, backend runtime and compatible database snapshot. Obtain explicit restart approval. Exit only the identified TRION instance gracefully, then start the validated build. Check schema, single collector, advancing sample timestamps, owner authentication and service compatibility. Check gateway restoration only if it was previously enabled. If activation fails, stop the new managed processes gracefully, preserve the failed database and its sidecars, and restore a validated pre-migration copy with the matched prior build. Preserve records collected since backup for owner review. Never delete locks or rewrite owner preferences. The Day 25 rehearsal on an isolated copy passed schema 3 to 7.


## Day 26 · Owner activation decision

The previous WinForms executable and managed assembly match the archived 1.1.0-rc.1 copy byte for byte. The prior portable Python candidate started on an isolated schema 3 backup clone, advanced telemetry, enforced owner authorization and exited gracefully. Its frontend assets were present. That check does not establish which Python sources were imported by the running owner backend. The live process came from a mutable checkout with no recorded source or build fingerprint. There is no validated exact rollback pair, so keep the live service on schema 3.

The fresh backup holds 24,303 rows and passed integrity and content checks against the owner's recorded prefix and a schema 7 clone. Before a future upgrade, take a new owner-only online backup and snapshot compatible sidecars, settings and integration configuration if present. Obtain explicit approval for a brief TRION-only interruption after exact rollback validation. On a failed migration, stop the new instance gracefully, preserve its entire archive and sidecars, and restore the compatible pre-migration copy with the verified prior runtime. Review any newer observations or owner records separately before importing. Do not start the previous runtime on schema 7.


## Day 27 · Compatible recovery and activation

The owner backend is PID 16804, started December 16, 2026 at 15:22:25 UTC. WinForms PID 25032 owns its Python process chain. The owner listener and Vite proxy are loopback only. The gateway port had no listener. Python 3.12.10 runs the `scripts.native_backend manage` entrypoint from the checkout with the owner database. The API announces version 0.1.0 across both older deployments, which cannot identify a source commit. The running native executable and managed assembly match the archived 1.1.0-rc.1 copies byte for byte. The remaining Python provenance evidence is in the protected local runtime inventory.

The previous portable runtime matched its archive across 89 application files. All 64 Python files in that recovery payload match Git commit `d2af30a`, the latest recorded commit before the owner collector started. The recovery API matched all 73 paths and 96 fixed-window historical rows. It preserved the full 24,903-row prefix and owner tables, enforced fixture-key authentication and passed reuse, graceful shutdown and restart. The old desktop also passed 19 native checks on a protected owner clone. Its installed Python version matched. Pip differed between the on-disk environments and the owner environment also contained additional packages. OpenAPI and selected read parity leave untested behavior and the exact loaded Python sources unresolved. The source schema lacks Vault, gateway clients and quota tables. There was no native preferences file to restore. Treat this portable build as a compatible rollback option only after the owner separately accepts that uncertainty.

The tagged preview also started its real collector on a disposable owner copy and migrated it from schema 3 to 7. It preserved the original rows and then recorded two new observations. The rollback rehearsal archived that schema 7 copy separately and successfully started the earlier collector with a fresh schema 3 copy. [SQLite Online Backup API](https://www.sqlite.org/backup.html)

After both approvals, verify the same owner PID and process start identity. Confirm the owner has saved work, then exit through the verified native tray so it releases its backend. Leave Vite running. Confirm port 8000 has no listener and capture a final SQLite online backup into the protected directory. Validate the backup before launching the verified preview from the checkout against the existing data. A short interruption of roughly 30–90 seconds is an estimate, not a measured upgrade time. Check schema 7, owner authorization, preserved history, advancing samples, collector singleton status, native app and Vite proxy. Leave providers, microphone and capture disarmed.

For recovery, gracefully exit the preview. Take a separate consistent backup of the migrated database and preserve any changed encrypted state and post-migration owner records for review. Keep the failed archive intact and bring up the accepted 1.1.0-rc.1 runtime against a working copy of the final schema 3 backup in an isolated recovery directory. Retain the owner archive and key in place until the recovery decision is confirmed. Verify recovery health and history before replacing any paths. Never open schema 7 with the previous runtime or delete collector locks. Review newer records for a compatible import before merging.


## Day 27 · Completed owner cutover

The owner separately accepted the compatible legacy recovery option and the controlled restart. The pre-stop and final online snapshots verified 25,096 and 25,139 rows, respectively. The shutdown used normal window close after temporarily clearing hide-on-close. The temporary file was archived before preview launch, preserving the owner's original default desktop preferences. Vite was reused.

The verified tagged preview started against the owner archive, migrated schema 3 to 7, preserved the final database prefix and owner state, and continued sampling. The recovery build and last pre-migration copy remain available. They were not needed for the successful cutover. Owner-assisted physical tests stay separate from deployment.
