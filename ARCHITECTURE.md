# Proposed architecture

```mermaid
flowchart TD
  OS[Windows telemetry] --> C[Python collector]
  C --> S[(Local persistence)]
  S --> M[ML baseline and forecast]
  S --> D[Diagnostic read-only tools]
  M --> D
  D --> A[AI orchestration]
  A --> I[Incidents and feedback]
  I --> S
  S --> API[FastAPI]
  M --> API
  A --> API
  API --> UI[React dashboard]
```

Start with one local Python service with a collector lifecycle and modular packages, not distributed services. Sampling is independent of HTTP requests. Use bounded queues or serialized writes; WebSocket or polling fallback, no unbounded client buffers. Store aggregated history rather than every process detail indefinitely. Run collector only once; avoid duplicate workers/reload collectors.

## Proposed tree
```
agent/              # telemetry collection
backend/            # FastAPI, persistence, diagnostic tools
ml/                 # feature extraction, training, scoring, forecasting
frontend/           # React TypeScript UI
database/           # migrations/schema
tests/              # unit and integration fixtures
docs/               # evaluation and demo notes
data/               # ignored local runtime data
```

## Data model (logical)
- devices: local random ID, OS family, created_at; avoid hostname by default.
- samples: device_id, timestamp_utc, cpu_pct, ram_pct, ram_used_bytes, disk_volume, disk_used_bytes, disk_total_bytes, network_rx_bytes_per_sec, network_tx_bytes_per_sec, quality flags. Index device/time.
- process snapshots: sample_id, pid, sanitized executable label, CPU%, RSS bytes; no command lines, paths, usernames. PID reuse is possible; do not identify a process solely by PID across time.
- model_runs: device_id, training period, feature schema, parameters, metrics, artifact version.
- anomalies: sample/time, model version, score, evidence, status.
- incidents: ID, category, start/end, status, evidence references, hypotheses.
- outcomes: incident ID, action text, before/after window references, user feedback, timestamp.
- change markers: timestamp, user-described change, source.

## API draft
GET /health; GET /api/v1/metrics/latest; GET /api/v1/metrics/history?start=&end=&limit=; GET /api/v1/processes/top; GET /api/v1/anomalies; GET /api/v1/forecast; GET/POST /api/v1/incidents; POST /api/v1/incidents/{id}/feedback; POST /api/v1/diagnostics/chat; WS /api/v1/metrics/stream. Validate all inputs and cap time ranges/results. Use explicit units, timestamps, data-quality metadata and structured errors. Do not expose arbitrary file or shell endpoints.

## Persistence decision
Prior discussions specified PostgreSQL/Supabase. Recommend SQLite as a proposed local-first MVP option to reduce setup and avoid cloud telemetry, behind a repository interface; PostgreSQL/Supabase remains a future or owner-approved option. Codex must present this tradeoff before implementing persistence; do not silently change the agreed stack.

## Day 9 · Local diagnostics

`DiagnosticTools` captures unified live telemetry and model readiness, a bounded SQLite history window, the latest process snapshot, and rolling collector measurements. Diagnostic evidence handling validates units, sensor flags, capacity pairs, timestamps, and process labels. Pure diagnostic rules produce threshold findings and contributor assessments. A fixed recommendation mapping uses only findings, and report construction assembles evidence links, observations, limitations, and readiness. Equal inputs and settings produce the same report identifier and content. The frontend loads a report on scope changes and explicit refresh; the shared capture is cached for up to one host interval or five seconds, whichever is shorter.

| Rule | Default |
|---|---|
| High CPU and recent spike | Host CPU at least 85%. A spike in the past five minutes has a below-threshold sample on each side. |
| Sustained CPU | At least 80% of valid observations reach 85% across 120 seconds. |
| High memory and growth | Latest RAM at least 90%. Over 15 minutes the three successive median usage bands must rise and the first-to-last increase must reach 512 MiB. |
| Low storage and growth | At most 10% free on the system volume. The same three-median growth rule applies over 60 minutes and requires a stable volume and capacity. |
| Elevated host network | Both the latest reading and the trailing two-minute median must reach the greater of 1 MiB/s and three times the preceding ten-minute P95 for that direction. |
| Process snapshot | Up to ten CPU-ranked rows, of which up to three matching candidates are attached. A candidate uses at least 50% of one logical CPU or has resident memory of at least 10% of host RAM. |
| Telemetry freshness | A sample more than three configured intervals old, or dated after the report clock, is stale. |
| Collector timing | Compare the rolling P95 duration with the host sample interval after ten successful collections. Include median timing and sample cadence when available. |

Window rules require at least three valid observations, at least 80% expected coverage, and gaps and edge offsets no greater than 1.5 sampling intervals. Duplicate timestamps, restart boundaries, and a history cap block sustained and growth assessments. The capture covers at most one hour and 4,096 rows. A nearby process snapshot must precede the host reading by no more than one process scan interval. Its RSS can include shared pages, and its CPU is measured in logical-core equivalents.

Contributor strength is qualitative. Supported co-occurrence requires two directly observed compatible conditions, such as low free space and rising use. Limited evidence covers nearby resource-heavy processes or relative host network changes. Insufficient evidence covers missing, misaligned, or non-supporting measurements. Each factor can carry contradictions, alternatives, and missing information. This surface has no historical process tracing, freeze or hardware fault diagnosis, link capacity measurement, per-process network activity, or model-driven live fault detection.

## Day 10 · Assistant and Obsidian HUD

The assistant validates each message, classifies its diagnostic intent, and requests evidence through a typed registry. The local path calls the matching diagnostic tool directly. With process-wide enablement and a per-view owner opt-in, the ADK runner can select the matching tool through Gemini. It receives minimal receipts and a fresh, in-memory provider session for each request. A common response builder uses typed local tool results and validates evidence references before publishing claims. Model prose never becomes a diagnostic result.

The backend retains eight turns per conversation and up to 16 in-memory conversations for 30 minutes of inactivity. It allows one request per conversation and two globally. Each request has a 20-second limit including the optional 12-second provider budget. The registry uses two worker slots and a four-second wait per tool. Timed-out or cancelled database reads finish within the existing bounded read path while retaining their worker slot. A disconnected client can resume reading the same request with its session ID. The browser stores only the session ID in session storage.

The React HUD reads existing telemetry and centralized readiness. Standby, processing, tool calls, evidence analysis, completion, provider failure, errors, and cancellation reflect the local request lifecycle. The page polls activity only while a request is active. Selective CSS rotations pause when the document is hidden and stop under reduced motion. The audio bay began as a placeholder. The Day 13 section describes its live microphone levels and controls.

## Day 11 · Owner-controlled System Memory

The additive SQLite version 2 migration creates `memory_settings`, `memory_records`, and `memory_outcomes`, with indexes for category/time, incident status/time, and expiration. Outcomes reference a record with cascading deletion and are keyed by the original recommendation ID. When SQLite supports FTS5, insert, edit, and delete triggers maintain the search index transactionally. Existing device, samples, process and collector session tables use their original lifecycle. An earlier backend can still read or collect to those tables without migrating backward.

The diagnostic service holds at most 32 server-generated reports in a process cache. An explicit save can reference one for 30 minutes. Memory projects a trusted report into a bounded snapshot with UTC observation times, units, quality, rule findings, inferences, limitations, provenance, and captured model readiness. It omits raw history and process identities. The detail view checks source coverage against retained telemetry and labels live-only sources separately. Owner notes and outcomes remain distinct from captured observations. Source snapshots remain historical even when their raw inputs expire.

Memory is capped at 500 active records and 24 KiB per captured snapshot. Search uses up to eight quoted terms in FTS5 with BM25 ordering and a creation-time tiebreak. The fallback uses parameterized term matches ordered by match count and creation time. Resource, incident status, type, and date filters are applied before ranking. Related lookup uses resource and recency, with optional unresolved or owner-reported improvement filters. Responses contain relevance reasons and are bounded by pagination or a three-record assistant limit.

The local owner key gates all memory operations. The assistant has a separate read-only local branch. Owner-facing controls confirm writes. The assistant compares matching units from current evidence and a saved snapshot, labels owner-reported outcomes, and filters deleted or expired matches on subsequent session reads. Settings expose an owner-selected response detail preference. Retention filters run on every read, and pruning runs at startup, hourly, and during owner writes that affect retention.

## Day 12 · Feedback and adaptive recommendation ordering

SQLite schema v3 adds `recommendation_feedback`, including immutable report and recommendation references, UTC source and edit timestamps, expiry, target, attempted status, owner-reported rating and outcome, notes, and an optional bounded evaluation snapshot. Linked records cascade with the saved memory. Report-only response feedback can be saved from a recent trusted report without creating an incident. Unique constraints deduplicate by report and rating target, and block repeated recommendation feedback on the same scope, rule, and observation time.

The feedback service validates intent and references separately from evidence assessment. The evaluation module reads two bounded windows and stores a compact comparison with evidence quality and limitations. Readiness and outcome summaries use lightweight row metadata. Reports, comparisons, and feedback share the local owner-key protections. Ranking consumes only approved local history and can reorder current recommendations in an unlocked assistant session. Assistant history endpoints recheck record visibility before returning a saved comparison.

Day 13 separates local wake-word capture, speech-to-text, assistant intent, read-only diagnostic tools, authorized action planning, action confirmation, and speech synthesis.

## Day 13 · Desktop voice and action pipeline

The backend owns one opt-in desktop voice session. A cancellable speech helper runs fixed System.Speech tasks through a child process using bounded local pipes. System.Speech detects initial and trailing silence and emits microphone levels while listening. The runtime holds only one bounded operation and a short-lived review transcript. It passes approved diagnostic text to the local assistant. A separate wake provider contract accepts only the configured Hey Trion phrase and can be tested with a mock. The shipping build has no registered wake provider.

The action engine accepts typed target IDs, checks the owner's lease and active unlocked local Windows input desktop, and resolves trusted install paths or exact registered package IDs. Only allowlisted HTTPS sites and folders can be opened. Sensitive actions bind a short-lived challenge to the current session, request UUID, and exact target and consume it before execution. TRION owns the cancellable countdown. It checks both wall and monotonic time and closes on lock, expiry, interruption, or shutdown. Windows receives `/s /t 0` or `/r /t 0` without `/f`. The 64-record local journal contains sanitized action metadata and distinguishes submission from completion.

Voice and actions are owner-authorized loopback routes outside the ADK tool registry. Speech suppresses new captures and wake detection, and stopping speech cancels only the helper owned by TRION. The HUD displays actual provider, microphone, transfer-free speech, and action state. The collector continues in its original worker and no database schema changes were needed.

## Day 14 · Local boundary and HUD

The ASGI mutation guard caps bytes before FastAPI parses JSON and handles disconnect, streamed bodies and slow uploads. Origin and owner authorization continue to apply to endpoint operations. Assistant session reads and relevant mutation responses are marked no-store. Uvicorn keeps lifecycle logging and omits request lines. The desktop session rejects concurrent capture starts and action confirmations expire by both wall and monotonic time. The locally evaluated Windows wake grammar remains a standalone test. The HUD uses one connection indicator and polls history and process data only on pages that use them.
## v1.0.0 MVP architecture diagrams

### System overview

```mermaid
flowchart LR
    Host[Windows host] --> Collector[psutil telemetry collector] --> Store[(Local SQLite)]
    Store --> Features[Causal features]
    Features --> Models[Experimental ML candidates]
    Store --> Intelligence[Unified intelligence and FastAPI]
    Models -->|Offline evidence| Intelligence
    Intelligence --> Diagnostics[Deterministic diagnostic rules]
    Diagnostics --> Agent[Read-only assistant]
    Agent --> HUD[React Obsidian HUD]
    Voice[Opt-in local push-to-talk] --> Agent
    Voice -->|Reviewed intent| Actions[Authorized Windows Action Engine]
    HUD -->|Owner authorization| Actions
    HUD -->|Owner-approved writes| Archive[(System Memory and feedback)]
    Archive -->|Authorized historical context| Agent
    Archive --> Ranking[Conservative recommendation ranking] --> Agent
    Agent -.->|Explicit opt-in, live disabled| Gemini[Optional ADK and Gemini]
```

### Machine learning

```mermaid
flowchart LR
    Data[Raw telemetry] --> Quality[Validity, gaps and freshness] --> Feat[Causal feature engineering]
    Feat --> Split[Chronological split with rolling resets]
    Split --> Train[Train preprocessing and candidate]
    Train --> Val[Validation]
    Val --> Holdout[Later test and prospective replay]
    Holdout --> Gate[Data and evaluation readiness gates]
    Gate --> Disabled[Operational scores, forecasts and alerts disabled]
```

### Assistant

```mermaid
flowchart LR
    Request[User request] --> Intent[Local intent classification]
    Intent --> Tools[Six typed, allowlisted read-only tools]
    Intent -.->|Explicit opt-in and configuration| ADK[Optional ADK and Gemini]
    ADK -.->|Bounded tool proposals| Tools
    ADK -.->|Unavailable or errors| Tools
    Tools --> Evidence[Local diagnostic evidence]
    Evidence --> Compose[Deterministic response composition]
    Compose --> UI[HUD with evidence references]
```

### Voice and Windows actions

```mermaid
flowchart LR
    Consent[Owner microphone opt-in] --> Capture[Push-to-talk] --> Recognize[Local English recognition]
    Recognize --> Review[Transcript review] --> Intent[Intent routing]
    Intent -->|Question| Assistant[Local assistant]
    Intent -->|Registered action| Policy[Separate armed owner and unlocked session]
    Policy --> Confirm{Sensitive operation?}
    Confirm -->|Yes| Fresh[Fresh exact confirmation]
    Fresh --> Executor[Fixed Windows executor]
    Confirm -->|No| Executor
    Executor --> Report[Sanitized outcome history]
    Wake[Hey Trion unavailable]
```

### Memory and feedback

```mermaid
flowchart LR
    Report[Diagnostic report] --> Save[Explicit owner save] --> Memory[(Local historical memory)]
    Memory --> Retrieve[Authorized historical retrieval]
    Retrieve --> Attempt[Owner recommendation attempt]
    Attempt --> Feedback[Owner outcome or rating]
    Feedback --> Compare[Comparable before and after evidence]
    Compare --> Rank[Conservative ranking of relevant advice]
```

## Native desktop preview

A WinForms host embeds WebView2, places production assets behind a capability-protected loopback gateway, and supervises the existing Python backend over a private process pipe. The React shell exposes a native startup view and Desktop Experience settings through a three-operation bridge. [Desktop architecture](DESKTOP_ARCHITECTURE.md)

## Day 17 · API Vault

API Manager uses the existing owner authorization and loopback proxy for /api/v1/vault. SQLite schema v4 adds credential metadata, bounded activity, retired ciphertext cleanup and durable provider and quota-group holds. Random storage slots bind current-user DPAPI ciphertext to an individual entry. Validation uses fixed catalog requests in bounded worker tasks. Revision checks prevent delayed results from overwriting edited, replaced or deleted records.

The internal selector returns an authorized credential ID only. Provider and account/project must match, the key must be enabled, catalog-verified and readable, and provider and shared-group holds must allow it. Lower numbers have priority. Considering a lower-priority replacement requires separate authorization. Catalog access cannot clear a quota hold, and deleting or swapping a key preserves existing holds. Day 18 must enforce usage-specific permissions at the actual dispatch boundary. No selector endpoint or request dispatch is available today.

## Day 18 · Intelligent API Gateway

The existing FastAPI lifespan owns an optional second listener using the same event loop and database. The listener exposes only the client contract at `http://127.0.0.1:8765/v1`. Owner controls remain at `/api/v1/gateway` on the normal backend. A failed port bind leaves collection and the other APIs available. Starting requires owner action after backend restart. A hidden desktop window leaves the backend-owned listener running.

| Adapter | Discovery and requirements | Verification |
| --- | --- | --- |
| Ollama | Fixed loopback catalog and installed model inspection. Text, streaming and function calls depend on model capabilities. The gateway excludes cloud aliases and remote catalog entries. | Mocked discovery and completions, including real HTTP/SSE between disposable processes. |
| NVIDIA NIM | Hosted OpenAI-compatible catalog and completion endpoints. Requires exact model, verified context, authorized Vault entry and trusted cost bound. | Mocked adapter. Live billing and compatibility pending. |
| Gemini | Google OpenAI-compatible catalog and completion endpoints. Same admission gates. | Mocked adapter. Live billing and compatibility pending. |
| OpenAI | OpenAI Chat Completions. Same admission gates. | Mocked adapter. Live billing and compatibility pending. |
| Other Vault providers | Inventory only. | No gateway adapter. |

The deterministic profile filter, provider priority and request capabilities precede dispatch. Coding, general and reasoning use owner-assigned route profiles. Vision currently rejects before dispatch. Discovery must confirm the exact model and usable context. Remote streaming and tools require catalog evidence for those capabilities. Unsupported catalog metadata stays unavailable.

Failover is capped at three considered routes. Connection failure before transmission and selected explicit HTTP rejections can use another authorized route. A started response, ambiguous server or transport failure after transmission, or a dispatched tool conversation blocks replay. The gateway forwards tool calls and ordered results. Clients own all tool execution. During cooldown, requests skip the affected provider. After expiry, one request checks recovery on demand. Provider and shared quota holds persist independently of credentials.

SQLite v5 adds policy, hashed client tokens, budget reservations and bounded metadata. The newest 500 attempt records contain timing, selected provider/model, credential alias, status and known provider usage. Activity reports unknown usage when missing. Payloads and raw provider errors stay out of the database.

## Day 19 · Integration adapters

The integration registry bounds detection to known Windows launchers, PATH entries and VS Code extension names. Automatic setup supports the npm Windows OpenCode 2.2.1 package. Detection never starts an application. The owner API exposes status, refresh, scoped preview/approval, verification and manual token provisioning. SQLite v6 adds integration mappings, last authenticated timestamps, model-discovery timestamps and a bounded activity feed.

Automatic setup adds the OpenCode v2 `providers.trion` entry and optionally changes the global default to `trion/trion-auto`. Editing preserves unrelated JSON/JSONC content and comments. An expiring single-use preview binds approval to the expected configuration hash. The connector encrypts the preimage with DPAPI, creates a dedicated client and uses OpenCode file substitution for the token. It verifies the real local `GET /v1/models` response before and after applying the change.

The gateway and tray lifecycle remain independent of third-party apps. Protocol verification establishes authentication and model discovery. Connecting an app leaves inference readiness to the existing Gateway policy. The client retains responsibility for tool execution.

## Day 20 · Unified activity

Schema v7 migrates the existing bounded Vault, integration and Gateway event tables into one indexed activity table. Compatibility views preserve legacy read endpoints. A sequence identifies each event and supports incremental polling. A timestamp-plus-sequence cursor orders historical pages. Activity removal updates a revision so open feeds can discard stale rows. The browser polls every five seconds only on the current, visible newest page. It refreshes aggregates at most every 30 seconds during steady polling.

Version 1 events include a UTC timestamp, category, fixed description and status codes, and optional validated identifiers, duration, provider metadata and numeric usage. The correlation ID associates a logical request with its candidate attempts and switching decisions. Assistant events contain turnaround state only. Windows events use fixed action states. ML events represent actual completed candidate builds. Future module event names are reserved in the event contract. Producers for those modules are disabled.

Request counts use one terminal event per authenticated, schema-valid completion request. Attempts retain candidate routing outcomes, a dispatch-or-uncertain flag, and provider-reported usage. Only attempts contribute token counts. Each token field remains null when no provider supplied it. Legacy attempts lack dispatch evidence and legacy logical failures remain unknown. Logical latency derives from completed request processing measurements where present, with nearest-rank p95. Historical switches with uncertain outcomes remain distinguishable from confirmed new dispatches.

## Day 21 · TRION Live

Edge and WebView2 renew a single owner-authorized session through `/api/v1/live`. One cancellable task arbitrates Windows speech resources with push-to-talk. Capture stops before deterministic action routing or reasoning and restarts after playback. Ollama uses fixed loopback transport, local model discovery and the existing request and token ledger. The HUD reports actual runtime states.

Day 22 should use a separate screen-capture consent grant, scope, stop control and lifetime. A Live microphone lease grants no screen access. Future sanitized vision evidence should carry observation timestamps, provenance and viewing scope.

## Day 22 · TRION Vision

The Edge or WebView2 system picker supplies window or monitor video after separate owner authorization. WebView2 consumes a one-time, 30-second picker permit issued after the backend accepts the request. The client requests video only. It sends bounded JPEG frames to loopback on demand or at 8-, 15- or 30-second intervals. One in-flight capture, a 420,000-byte image bound, dimension validation and duplicate suppression limit work. Only fresh OCR text, frame dimensions and UTC timestamps remain in session memory. The screen transcript does not enter the model conversation context.

UI Automation is a separate read-only selection. The owner lists visible, non-minimized windows and selects a short-lived opaque ID. TRION checks HWND, process identity, start time, geometry, DPI and monitor before and after traversal. A typed `ElementReference` describes the inspected window's local physical-pixel rectangle and screen-space origin, including negative coordinates. Its timestamp and scope apply to the UI inspection. It does not identify an element in an independently picked video frame.

Day 23 must revalidate identity, current bounds, visibility, enabled state, DPI and consent before proposing a coordinate-based action. The current reference has inspection scope only. No executor consumes it.

## Day 23 · Computer Use

The local Computer Use route authenticates the owner and binds an expiring lease to one Live session, one active window-capture grant and one TRION-managed Workbench. A Windows accessibility worker observes the Workbench by its owned process, HWND, unique window title and exact AutomationId. The browser picker does not attest that its capture track and the Workbench are the same HWND. Capture authorizes the session lifetime. Separate Workbench identity checks determine the sole execution target.

The deterministic parser creates one typed action with a request ID, approved target, expected result and deadline. Its fixed executor uses UI Automation patterns and bounded HWND-targeted messages. The native workbench confirms known state changes and event counts. The activity ledger receives fixed event codes and opaque action IDs. The HUD receives results and bounded timing metadata. This implements a single action in flight and leaves transaction planning to a later milestone.

## Day 24 · Companion and workflows

The visible Live page requests a native handoff using its existing authenticated session. The desktop host resolves that UUID against the owner-authorized sessions it proxied and verifies the lease over loopback. A singleton WinForms companion then owns a bounded heartbeat while the dashboard is hidden. Restoring the dashboard resumes WebView2 and returns the UI to Live. Screen sharing stops at the handoff. Text and already-permitted voice continue. Workbench capture or control requiring a new grant uses the dashboard.

The workflow engine maps a small deterministic grammar to two to four existing typed Workbench actions. The owner reviews and approves the plan. One task reserves the action dispatcher, validates the current lease for each step and advances only after the native executor verifies the expected result. Task controls pause at verified boundaries and cancel an in-flight action. Unverified effects stop the sequence. Plans and private text stay in memory.


## Day 25 companion handoff

The native orb uses an owner-bound backend Live lease and drives its heartbeat after the window is visible. An abandoned preparation expires after five seconds. Screen intake belongs to the dashboard's WebView2 picker and media track. The handoff releases the vision grant and dependent Workbench plan and control before the WebView is hidden and suspended. Fresh picker and Workbench consent require returning to the dashboard. Native text and stop controls use loopback session requests. Emergency teardown immediately invalidates the Live grant and disarms its dedicated Action Engine before awaiting worker cleanup.

## Day 28 · Companion panel

The non-activating WinForms orb toggles a separate topmost panel with a focusable composer. Dragging moves both windows. Positioning uses the current monitor's working area and device DPI. The panel shares the existing heartbeat. It renders the latest bounded history by turn ID, including repeated questions with distinct IDs. Streaming updates replace the same answer. Collapse hides the panel. Restore and session exit dispose of it.

Live keeps up to 12 previous turns and one current turn in memory. Speech input appears only with transcript consent. Visual turns stay outside the history. Teardown clears the history. The local assistant uses validated current readings for short answers. RAM availability uses total minus used bytes from the same sample. Unavailable metrics remain unavailable.

Vision and Workbench buttons restore the matching dashboard section. The WebView owns the capture picker, media track and permission review. Hiding cancels the active workflow and revokes capture and control. Task progress and cancellation use the scoped workflow identity. Resume requires dashboard review. The orb exposes no confirmation bypass or independent screen capture.

## Day 29 · Application tasks

The Live application service uses an owner-reviewed task ID, a 30-second review window and a 90-second execution lease. It accepts a fixed application and operation with bounded input. It checks the session, target and permission before each step and verifies the outcome before proceeding. Pause takes effect between steps. Resume requires new confirmation within the same lease. Cancel and End Live release the owned adapter. The application service and Workbench cannot run together.

The Windows adapter resolves the registered executable, identifies a newly launched process and checks the HWND, process creation time, application identity, foreground, bounds and DPI. Calculator uses the packaged child of the Windows frame. The executor checks visible UI Automation controls and their supported patterns. The browser adapter uses a fresh Playwright context with a fixed destination policy. It verifies navigation in that context and optionally returns bounded visible text.

The floating panel displays task status and exposes pause and cancellation. Approval and resumption require the dashboard. Vision still uses the dashboard's capture picker and separate consent. The companion has no independent screen capture or authorization path.


### Day 25 provider compatibility review

Official documentation describes Gemini Live 1 for audio/visual turns, Gemini Live Duplex 1 for overlapping audio and visuals, and OpenAI's `gpt-realtime-2.1` for realtime voice. NVIDIA lists `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` as an audio, vision and text understanding candidate. Ollama documents image input for compatible local models, including Gemma 4. These catalog entries do not establish account access, safe spending bounds, local model installation or implemented adapters. No Ollama listener responded on this host during evaluation. Leave external media paths disabled. [Gemini Live](https://aistudio.google.com/docs/live-api) [OpenAI Realtime](https://developers.openai.com/api/docs/guides/realtime) [NVIDIA NIM](https://docs.api.nvidia.com/nim/reference/nvidia-nemotron-3-nano-omni-30b-a3b-reasoning) [Ollama Vision](https://docs.ollama.com/capabilities/vision)
