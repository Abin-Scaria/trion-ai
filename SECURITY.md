# Security and privacy

- Local-first, read-only MVP. Bind API to 127.0.0.1; do not expose ports externally. Restrict CORS to actual local frontend origins and validate Host/Origin as appropriate. Add authentication before any remote access. No wildcard CORS with credentials.
- Never request administrator access merely to collect metrics. Gracefully handle access denied. No arbitrary command execution, registry edits, deletion, service restarts, process termination or automatic remediation.
- Minimize telemetry: no file contents, keystrokes, browser history, environment dumps, command lines, full paths, usernames or host identifiers by default. Event logs optional, selected and sanitized. Explain what is collected and allow collection pause/deletion.
- External AI is opt-in; preview/describe data categories, redact sensitive content, use only necessary fields. No remote database by default. Do not transmit private system data without approval.
- Keep .env, credentials, local data, model artifacts and logs out of Git. Provide .env.example with placeholders only. Avoid logging secrets or prompts containing private information. Rotate exposed keys.
- Validate API inputs; bounded result sizes and sampling queues; parameterized database operations. Reject unexpected tool arguments. Treat logs as untrusted prompt-injection vectors. Do not load untrusted pickle/joblib artifacts.
- Retention configurable; provide local purge with explicit confirmation, not an AI tool. Separate synthetic fixtures from real data. Review staged changes before committing or publishing.
- Codex must not inspect unrelated personal files, bypass sandbox/approval controls, install software without approval or alter system settings. No elevated shell or unrestricted permissions required for normal development.
- Future remediation requires separate design, explicit per-action authorization, allowlists, impact preview, verification and audit trail. Out of scope for MVP.
- Day 9 diagnostic endpoints and typed tools issue bounded local reads. Reports are transient and recommendations are manual. Process names are sanitized labels and must be handled as untrusted data by any future agent. Diagnostic findings use direct telemetry rules; model readiness and research references carry no operational authority.
- Day 10 keeps prompts, tool results, and responses in bounded process memory. Assistant writes affect only that memory and require the local JSON request policy. Tool names, schemas, scope, sizes, and execution budgets are enforced outside the model.
- Gemini requires a backend environment enable flag and explicit consent on each request. The Gemini client connects to Google's configured public service endpoint using a private environment key. Google receives a classified diagnostic intent, tool schemas, bounded arguments and coarse completion receipts. Raw prompts, conversation history, host readings, file paths, process names, and diagnostic artifacts remain local. Provider responses and exceptions cannot authorize actions or supply diagnostic facts. Internet research has no registered provider.
- System Memory requires a locally generated owner capability on every read and write. The backend never serves the key. Obtain it from the owner account with `python -m backend.memory_access`. It resides next to the ignored SQLite file, inherits the workspace ACL on Windows, and is kept in browser session storage after unlocking. Vite's filesystem deny list includes runtime data, key files, and SQLite files. Requests with an Origin header must come from an approved loopback origin. Memory responses are served with `Cache-Control: no-store`.
- Authenticated records can only reference a recent server-generated report. Input checks reject common credential patterns, private paths, and attempts to save the active owner key. Owner input is displayed as text and never sent to Gemini. Keep personal or sensitive information out of notes. The database and downloaded exports are readable to processes with access to those files.
- Individual and bulk deletion remove active record, outcome, and search-index entries. Expired records are filtered from all reads before periodic cleanup. SQLite free pages, its WAL, backups, and user exports can retain copies. Deletion is not forensic secure erasure. Clear does not delete telemetry, models, or the owner's retention and response preferences.
- Feedback uses the same owner capability, origin validation, and input limits. Requests cannot submit fabricated measurement values, and each recommendation must belong to its saved report. A repeated source report or duplicate scope/rule/observation cannot increase ranking counts. Notes remain untrusted local text. Assistant history does not expose notes and checks deletion and expiry before returning feedback.
- Feedback export excludes owner notes. It still includes private identifiers, timestamps, and measured comparisons. Runtime tables and named feedback exports remain out of Git. Feedback and memory remain outside the external provider tool registry.
- The proposed Day 13 action policy must treat spoken input as untrusted text. Risk-sensitive actions need explicit confirmation, an allowlisted target, and a separately authorized execution path. Diagnostic access and a wake phrase grant no Windows action authority.

### Day 13 desktop authorization

The existing owner key and local request-origin checks protect the desktop control routes. Microphone consent and action arming are separate, unlocked-session-bound leases and expire after ten minutes. Lock or desktop loss revokes access. Sensitive action confirmations are single-use and bound to the request, action, target, and session for 30 seconds. TRION checks authorization again before dispatch and power requests have a 20-second local cancellation window. Use standard-user fixed Windows invocations without forced closure, arbitrary arguments, or credential elevation. The bounded local action journal holds sanitized statuses and approved targets. Audio and recognized speech stay local, with no recording file or persistent transcript. A voice or wake phrase provides no identity proof.

### Day 14 audit and remaining boundaries

Verified loopback binding, trusted hosts, origin checks, separate owner capabilities, idle microphone default, cache protection, bounded SQL and artifact loading, and the read-only assistant registry. Added a 16 KiB cap and five-second read limit before mutation JSON parsing. Assistant session metadata and responses are protected from HTTP caching. Disabled Uvicorn request-line logging by default to keep session identifiers and URL queries out of those logs. Confirmation expires against wall and monotonic clocks. Mocked tests cover replay, mismatched targets, lock, sleep discontinuity, pending shutdown cancellation and restart. No live disruptive operation ran.

The Git patch history and nonignored workspace were scanned for seven common credential formats without printing values. No matches were found. The scan has false-negative risk and excludes lockfile patch history. Telemetry, model artifacts, owner data and screenshots remain ignored. SQLite removal may leave copies in free pages, WAL files, backups or exported files. Owner authorization protects interfaces within the local account boundary. Software running with access to the owner's key file is outside this boundary. Package audit findings and manual acceptance status are recorded in PROGRESS.md.

## Release and launcher boundary

The launcher uses the same loopback application server. Its ignored per-port state and single-instance file lock coordinate managed starts and exact stop requests. The supervisor retains only its own Vite child and invokes the backend lifespan shutdown. Already-running healthy services are reused and never stopped by its stop command. Gemini credentials are removed from the managed Vite child environment.

Documentation captures use a disposable fixture database and an empty private archive. Owner telemetry, screenshots, artifacts and credentials are excluded from the Git source manifest. A local tag does not authorize external publication. [Release manifest](RELEASE_MANIFEST.md)
The public release review scans common credential signatures and tracked path classes, then inspects captured visuals separately. Pattern scanning has false-negative risk. The source-only workflow excludes the historical checkout path and existing Git author metadata. No history was rewritten.

## Native desktop boundary

The application gateway binds to an ephemeral IPv4 loopback port, requires a random native-view capability, accepts the exact embedded origin, bounds mutation bodies and forwards only TRION routes to the verified backend. Native IPC is origin-checked and typed. Browser permissions, remote navigation, downloads and host objects are denied. Owner credentials are not written to desktop preferences or WebView storage by TRION. The startup shortcut is explicit, visible and removable. A gateway that cannot verify a compatible backend fails closed. [Desktop architecture](DESKTOP_ARCHITECTURE.md)

## Day 17 · Vault boundary

Provider keys are held in Windows current-user DPAPI ciphertext files alongside the local SQLite database in an ignored .vault directory. SQLite carries labels, generated slot IDs, state and fixed reason codes. Use deliberately non-sensitive labels. Every Vault API operation requires the local owner key. Mutations require the existing origin and JSON checks. Provider key entry uses a cleared password field. There is no plaintext fallback, credential export or assistant/agent tool for the Vault.

Manual consent is required before sending the selected key in an HTTPS authentication header to its fixed provider catalog. Only the key and ordinary request metadata go to the provider. The transport pins a public DNS result, retains normal TLS hostname verification, rejects redirects and bounds the response. The Ollama probe goes to its fixed loopback endpoint without credentials. Custom endpoints are stored as metadata and never fetched. Catalog checks can be subject to provider limits or charges.

Deletion removes the active ciphertext file using ordinary Windows file deletion. Old ciphertext after replacement is queued for retry. Backups and storage remnants are outside the deletion guarantee. DPAPI protects against other ordinary user profiles, within Windows DPAPI guarantees. An attacker executing as the same Windows user or with sufficient machine privilege may access the encrypted data or process memory. Application memory cannot guarantee zeroization. Cross-user isolation has no live acceptance result.

## Day 18 · Client listener and budget boundary

The gateway binds exclusively to IPv4 loopback and rejects browser Origin headers. It shares neither owner authentication nor provider keys with clients. A gateway token is random, shown once and stored as a digest. Revocation cancels the corresponding active requests. Owner writes retain local-origin and JSON checks. The gateway uses a strict text/function schema, bounded bodies, bounded provider events and explicit deadlines.

Provider addresses are fixed. DNS resolution is pinned to a public address for upstream TLS, and standard certificate and hostname verification remain active. Ollama uses only 127.0.0.1:11434, verified installed-model metadata and the configured local daemon trust boundary. Use local model weights with cloud support disabled in the Ollama installation when the environment requires that guarantee. User-supplied URLs, provider headers and model IDs never select network destinations.

External dispatch requires per-route consent. Subsequent external alternatives and assistant/tool history require context-sharing permission. The default spending limit is zero. Cloud dispatch in this build remains blocked because it has no trusted billing-bound source. Paid opt-in and configured daily and monthly limits apply only with an independently verified per-request cost ceiling. Reservations are conservative and are not billed-cost measurements. Local token limits use an admission estimate. Only provider-reported token fields appear as actual usage.

Retry-After, persistent Vault holds and conservative circuit-breaking restrict further traffic. The gateway marks confirmed authentication failures on the associated Vault credential revision. It does not rotate accounts or credentials. Local cancellation closes the upstream connection. A provider may continue work already received. After any streamed output, failures end the stream with an error event and omit the success terminator.

## Day 19 · Third-party configuration boundary

Only the owner API can issue configuration previews and apply them. Its existing local-origin and owner-key rules still apply. Inputs identify a registered tool and an expiring single-use review. Clients have no path or command parameters. Automatic edits stay in the current user's documented OpenCode directory. Custom configuration overrides, ambiguous filenames, reparse points, hard links, malformed files and mismatched hashes fail closed.

Backups can contain other providers' credentials and are encrypted with Windows user-scope DPAPI. The dedicated gateway token is separate from the config. TRION writes it only after Windows confirms a protected owner-only DACL. This scoped token is readable to the current Windows user so OpenCode can resolve the file reference. The config, API status and Activity carry no raw tokens. Manual provisioning returns a token only once to the authorized owner for copying. No upstream provider key is passed to a coding tool. Processes with equivalent owner privileges remain outside this boundary.

The patch stages changes beside the config and uses native replacement to preserve the existing file security. Verification failure reverts TRION's write when the expected contents still match. Disconnect revokes the client even when external changes prevent restoration. Restoration requires the exact installed hash and an owner review. Newer external edits stay in place for manual review.

## Day 20 · Activity boundary

The activity feed, analytics, filtered exports and history controls require the existing loopback owner key. Mutations also require the local-origin and JSON checks. External gateway tokens cannot access these routes. Rejection events are rate-limited and exclude credentials, headers, body fields, prompts and device paths. Event descriptions are derived from allowlisted types. The ledger uses credential IDs rather than aliases. Compatibility views therefore omit old free-text aliases.

History and enforcement tables are independent. Selected deletion and full clear remove displayable activity only after explicit confirmation. Retention defaults to 30 days, supports 1–90 days, and sweeps eligible rows hourly subject to a 100,000-event storage cap at sweep time. Gateway budget reservations, Vault quota holds, credential records and revocations are unaffected.

Exports are capped at 5,000 filtered rows and report truncation. CSV cells that could be interpreted as formulas are escaped as text. Desktop exports can be copied from the sanitized export field while the native download restriction remains in place. SQLite page remnants, WAL files, backups and previous exports may retain prior copies. Application deletion is not forensic erasure.

## Day 21 · TRION Live

Live starts with microphone and action consent off. Audio stays on the device. Bounded turn context remains in memory and clears at session end. Activity records allowlisted events and opaque IDs. Audio, recognized text, prompts and credentials are excluded.

Endpoints use existing local owner checks, origin validation and JSON writes. Windows lock, suspend detection, a six-second heartbeat timeout or the session lifetime stop capture and revoke the Live-owned action lease. Hiding the view requests teardown. Emergency Stop is local. Actions already submitted to Windows may be irreversible. Native tray mute, microphone disable and session revocation end a tracked Live session. A new native session honors tray mute. Cloud audio needs separate consent and trusted billing evidence. The current implementation rejects cloud audio and does not switch providers automatically.

## Day 22 · TRION Vision

Screen consent is independent of microphone and action consent. Sharing defaults off and uses the system picker with video-only capture. Scope mismatch, a changed or muted source, a stale lease or an invalid target stops processing. Pausing stops the media track and requires a new picker consent. Emergency Stop stops the browser track immediately and revokes the local grant. Native hide, lock and power hooks request teardown. The backend also checks interactive desktop state and Live heartbeats.

The app recognizes common secret patterns and selected application label exclusions. It withholds evidence when available UI Automation reports a password field. Window labels and OCR heuristics are incomplete. Monitor capture cannot enforce per-application exclusions. UIA inspection uses a separate explicit window selection and cannot certify an unrelated capture frame. The app never reads UIA values or invokes patterns. The operating system controls secure and protected surfaces. Cloud image dispatch remains blocked regardless of requested consent. Images, private titles, OCR text and questions stay out of Activity Center.

## Day 23 · Computer Use

Computer Control defaults off. Opening the Workbench does not grant action permission. A short owner-approved lease covers only selected low-risk actions and the dedicated workbench. The API rejects arbitrary coordinates, foreign window handles, unsupported shortcuts and sensitive actions. Existing Windows Action Engine confirmations remain separate. Models, OCR and screen text have no route to action execution.

The executor checks an interactive input desktop and current process/window identity. Notes entry and Enter require actual focus. Pointer messages require a foreground HWND match and fresh Windows and accessibility hit testing. Mouse and keyboard messages are sent to the owned HWND only. The workbench uses no global pointer injection or keystroke hook. Its optional registered emergency shortcut exists only while the process is open. Revocation cancels owned work and can close the Workbench. An already submitted UI effect may remain. Action logs exclude notes, screenshots, typed text, window titles and raw commands.

## Day 24 · Companion and workflows

The native companion inherits only the authenticated Live session. Desktop IPC accepts a UUID from the local Live page and checks it against a previously authenticated session. Native close, lock or suspend requests teardown. An expired or disconnected backend closes the companion. Screen and computer-control permissions do not transfer to the floating window. Independent actions, scripts, sensitive workflows and arbitrary application adapters stay outside the automation policy.

Workflows are local, ephemeral and scoped to one Workbench identity and capture lease. Approval binds to one task ID. A changed target, lost permission or unverified step stops the plan. Activity records opaque IDs and event types. It excludes typed notes, transcript contents and credentials. Cancellation does not undo effects already submitted.


## Day 25 local audit

Vault storage uses Windows DPAPI current-user scope. Review covered owner and origin checks, gateway client authorization, revocation and accounting, WebView navigation and native bridge checks, consent expiry, activity redaction, SQL parameterization, local export, and scoped Workbench input. Screen content and model text carry no action authority. Emergency teardown blocks new Live-linked work before asynchronous cleanup. The backup was protected with an owner-only DACL. SQLite logical deletion can leave data in pages, sidecars, backups or exports.

The installed Python package OSV scan covered 65 versions. npm and NuGet audits also found zero known advisories in their queried feeds. Cross-account DPAPI isolation and physical Windows input were outside the authorized scope. No cloud requests, live provider credentials, or paid quota were used. Native browser and editor adapters remain disabled. Review [acceptance](ACCEPTANCE_TESTS.md) before enabling any wider capability.


The combined quota regression retained the quota hold through credential replacement, disabling and re-enabling the credential, deletion, activity clearing and reinitializing the Vault with the same SQLite database. The mocked HTTP gateway check verified that removing and restoring the provider routes preserved the same quota hold, and that cross-provider retries sharing the group did not dispatch. [Microsoft DPAPI documentation](https://learn.microsoft.com/en-us/windows/desktop/api/dpapi/nf-dpapi-cryptprotectdata)


## Day 26 · Release verification

Fresh preview install ran with an isolated profile and disposable shortcuts. Regression exercised owner and client authorization, DPAPI, quota and failover handling, redaction, WebView2 boundaries, consent expiry and emergency stop. Hosted inference and physical audio were outside the exercised scope. npm, NuGet and OSV reported zero known advisories in their queried datasets. Source and package checks exclude private files and inspect known secret patterns, with separate history identity and path findings documented in [the manifest](RELEASE_MANIFEST.md).

The preview package audit found a local checkout path in the Windows DLL's CodeView debug entry. Release builds omit debug entries to avoid carrying that path into the distributable. Debug builds retain their normal symbol settings.

## Day 27 · Owner credential rotation

The exposed System Memory key was revoked under the collector lock. The staged replacement had a protected Windows DACL granting only the owner full control. The same rule was checked after atomic replacement. New desktop and backend processes started with fresh session state. Memory, Vault, Activity, Gateway and Live rejected the old key and accepted the replacement. Cross-origin requests were denied. The Vite proxy also required owner authentication. Provider credentials and client tokens are separate from the owner key.

Unlock in the native System Memory page. In a private PowerShell window outside Codex, from the project root, run `.\.venv\Scripts\python.exe -m backend.memory_access` and enter the value in the masked owner field. Avoid clipboard synchronization, recording, screenshots, chat and logs. Close the private terminal and use the lock control when finished. An old browser tab may still hold the revoked value. Close that tab and reopen the dashboard before unlocking again.

## Day 29 · Application permissions

Application tasks require the owner key, loopback origin policy, an active Live session and explicit confirmation of the reviewed task. The client supplies no executable, filesystem path, HWND, script, coordinates or key sequence. Screen content and model output cannot create application tasks. An armed Windows action session or active Workbench blocks new application approvals. Hidden companion sessions cannot approve or resume tasks.

Browser requests use a fresh context, fixed HTTPS destinations and an explicit search option. Browser search sends the approved query to Google. Page inspection requires a separate selection in the task review. The browser worker blocks unrelated requests, redirects, scripts and downloads. Page text is untrusted and stays in memory. The app excludes task text and page contents from activity records. Temporary files and browser profiles remain outside Git. The experimental editor flow creates a new empty scratch file and never saves to a user-selected path.
