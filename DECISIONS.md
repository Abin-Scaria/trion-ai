# Decision log

| ID | Decision | Status / reason |
|---|---|---|
| D01 | TRION AI rather than Sentinel or Alpha | Selected by project direction; branding clearance not verified |
| D02 | Windows-first, single-device MVP | Agreed scope; feasible solo and actual laptop telemetry |
| D03 | Personalized diagnosis rather than generic monitoring | Agreed; Windows and AIOps tools already monitor systems |
| D04 | Read-only MVP | Agreed safety boundary; remediation deferred |
| D05 | Codex CLI + context files | Owner chose terminal workflow; no automatic chat synchronization assumed |
| D06 | React/FastAPI/psutil/scikit-learn | Planned stack; installed versions unverified |
| D07 | SQLite for Phase 1 local telemetry | Owner approved and implemented. See the D07 entry below. |
| D08 | Gemini/Google ADK | Planned; external provider optional and explicit opt-in; fallback proposed |
| D09 | Isolation Forest and disk trend regression | Planned; evaluate against simpler baselines; no performance claims yet |
| D10 | 5s sampling, 14-day retention, initial 24h baseline gate | Sampling and retention defaults approved and implemented in Phase 1. The baseline gate remains a proposal for the ML phase. |
| D11 | 15-day roadmap with phase approval | Target, not commitment; real telemetry availability governs ML readiness |
| D12 | Obsidian Orange dashboard design system | Approved by the owner for Day 2 |
| D13 | Loopback dashboard and five-second Fetch polling | Approved Day 2 stack and integration scope |
| D14 | Read-only bounded historical analysis | Implemented for the owner-approved Day 3 scope |
| D15 | Configurable gate for baseline evaluation | Implemented for Day 3 with data integrity, availability, coverage and inferred diversity checks |
| D16 | Separate process scan cadence | Day 4 process scans every 15 seconds by default. Host sampling remains five seconds. |
| D17 | Owner workload sessions and additive collector ledger | Day 4 stores explicit local boundaries separately from existing samples |
| D18 | Causal feature schema with chronological splits | Day 4 versioned features, bounded summaries and local JSONL export |
| D19 | Chronological splits by observed count | Day 5 keeps owner-labelled sessions together and resets rolling state at cuts |
| D20 | Immutable statistical candidates with offline-only scores | Day 5 fits robust profiles from training data and leaves operational scoring disabled |
| D21 | Isolation Forest with fixed train-only preprocessing | Day 6 fits a local experimental model and measures identity versus log1p on validation only |
| D22 | Fresh holdout ledger and authenticated model artifacts | Day 6 preserves inspected cutoffs and existing candidates |
| D23 | Causal walk-forward forecasts with persistence as the benchmark | Day 7 evaluates each resource and horizon separately |
| D24 | Storage date and interval evidence gates | Day 7 withholds unsupported dates and keeps operational predictions disabled |
| D25 | Read-only integration over frozen Day 8 evaluation artifacts | Reuses saved versions, telemetry and readiness rules without automatic fitting or scoring |
| D26 | TRION AI — Obsidian HUD | Owner-approved future AI Assistant design, scheduled for Days 10, 13 and 14 |

For each new decision record date, alternatives, reason, impact, status and owner approval where necessary. Never rewrite history to hide a failed approach.

## D07 · SQLite for Phase 1

Recorded 2026-12-07. The owner confirmed SQLite approval when resuming Phase 1. SQLite keeps telemetry in a local file, requires no database service or cloud credentials, and ships with Python. PostgreSQL and Supabase were the original alternatives and remain available for a future owner-approved migration.

SQLite uses a timestamp index for bounded history, WAL for concurrent reads during sampling, and transactions to keep samples, retention and the latest process list consistent. The application uses one writer per database. Storage operations are isolated from the collector and API so a future backend can preserve the existing data and API contracts.

## D12 · Obsidian Orange

Recorded 2026-12-08. The owner approved the Obsidian Orange enterprise interface and the tagline “Monitor. Learn. Predict. Resolve.” The palette is expressed in shared CSS variables:

| Role | Color |
|---|---|
| Primary brand | `#F97316` |
| Secondary accent | `#FB923C` |
| Active accent | `#EA580C` |
| Main background | `#101010` |
| Card background | `#1B1B1B` |
| Borders | `#303030` |
| Primary text | `#FAFAFA` |
| Secondary text | `#A3A3A3` |

Use orange for branding, active navigation, primary controls and chart emphasis. Green, red and amber convey status alongside text. Inter and JetBrains Mono ship as local font assets with system fallbacks. Lucide icons, a collapsible sidebar, restrained rounding and consistent spacing define the dashboard. A remote font CDN was considered. Local files let the dashboard render the approved typefaces without a network request.

## D13 · Day 2 dashboard integration

Recorded 2026-12-08. The owner approved moving the monitoring dashboard into Day 2. React, TypeScript, Vite, Tailwind CSS, Recharts, Lucide React, React Router and Fetch serve the three functional pages and the upcoming routes. The existing bounded API supports five-second polling without a new streaming endpoint. The Vite proxy keeps calls same-origin and on loopback. The backend, SQLite schema and data location carry forward from Phase 1.

## D14 · Historical analysis and collector measurements

Recorded 2026-12-09. The Day 3 report uses indexed SQLite reads, compact numeric arrays and Python's standard library for exact descriptive statistics over the bounded sample window. Pandas and NumPy were considered and deferred because the current operations fit the standard library and existing dependencies. The API combines dataset, quality, statistics and readiness in one response so all sections reflect one query. A separate rolling collector endpoint keeps short process measurements independent from persisted history. The schema and existing API contracts carry forward.

## D15 · Readiness criteria

Recorded 2026-12-09. Day 3 implements the 24-hour observation proposal from D10 along with minimum sampled duration and coverage, complete-sample count, feature quality, timestamp integrity and inferred CPU workload diversity. A duration-only gate could pass sparse or homogeneous history. The defaults are initial evidence requirements for baseline evaluation, configurable in `TRION_READINESS_CRITERIA`. The evaluation phase can revisit them using representative data. [README.md](README.md)

## D16–D18 · Day 4

Process enumeration dominated the measured collector cost. Day 4 scans less often while keeping a single collector and preserving actual process freshness. Per-process caching was considered. Fresh identity checks avoid associating a reused PID with the old process, and cached names alone had no measured benefit in this run. Less frequent scans can miss short-lived processes.

Day 4 adds two tables in an idempotent SQLite migration. Owner labels and collector lifecycle events remain separate from historical host telemetry. The previous backend can read its original tables without a down migration. Session coverage is a supplemental metric and does not relax readiness.

The versioned feature pipeline uses actual UTC intervals, resets its trailing windows at data and context boundaries, and exports explicit chronological splits. The implementation uses existing dependencies. Time-based splits expose interruptions rather than distributing samples across them to fill every split. [ML_STRATEGY.md](ML_STRATEGY.md)

## D19–D20 · Day 5

The earlier wall-clock validation window landed entirely within a 17.5-hour collection gap. Chronological observed-count targets now determine the cuts, with owner session boundaries preserved. This restores validation observations where possible while exposing gaps through the original coverage metrics. Shuffling and relaxing the coverage gate were both rejected.

Each explicit build writes a new local JSON artifact and updates the latest candidate pointer. Feature selection and profile fitting use training observations only. Held-out threshold crossings are published as descriptive results when both feature availability and partition duration support them. The first candidate's crossing rates and overall coverage warrant further data collection and analysis before activation. [ML_STRATEGY.md](ML_STRATEGY.md) · [PROGRESS.md](PROGRESS.md)

## D21–D22 · Day 6

The baseline replay reproduced the scoreable counts and threshold crossings. Shifted and skewed network measurements motivated log1p for network columns. A raw-input comparison stays on validation. The primary transform and threshold policy are fixed before any fresh holdout scoring. Paired comparisons exclude incomplete inputs from both methods.

The model worker is separate from telemetry collection, and its artifacts are private local candidates. Authentication and checksums let the internal loader verify that Joblib bytes match a locally generated candidate before decoding them. The stored cutoff prevents a later build from treating an examined test partition as fresh. The readiness thresholds and activation boundary carry forward. [ML_STRATEGY.md](ML_STRATEGY.md)

## D23–D24 · Day 7

Simple causal candidates are compared on matching closed-bucket origins. Each build preserves the existing holdout ledger, chooses against persistence on fresh validation, and uses separate calibration and test periods. Empty horizons stay visible. Checksummed forecast JSON keeps the candidate and its evaluation reproducible without introducing a model loader or new dependencies.

Storage dates require supported positive growth and independent evidence against persistence. An apparent slope over a short storage segment does not justify extrapolation. Operational scoring and predictive alerts remain disabled. [ML_STRATEGY.md](ML_STRATEGY.md)

## D25 · Frozen intelligence integration

Day 8 compares saved candidates on chronological evidence after the recorded cutoff and publishes one bounded, checksummed report. Existing data quality, telemetry and session services remain the source of live context. Blocked or missing evidence stays visible, and readiness is separate for both anomaly methods and every forecast resource and horizon. The owner can request offline evaluation explicitly. The dashboard consumes read-only APIs.

## D26 · Approved future Obsidian HUD

The future AI Assistant uses a central circular animated AI core, segmented orange HUD rings and a glowing heartbeat emblem on deep charcoal with amber and orange accents. It will show live CPU and RAM indicators, assistant activity states, a voice-reactive waveform and recent action history. SVG and CSS animations stay lightweight and respect accessible reduced-motion settings. Metrics and assistant states reflect actual functionality.

Day 10 covers the AI Core interface and text-based agentic intelligence. Day 13 covers voice-reactive states and the authorized Action Engine. Day 14 covers HUD refinement, accessibility, security and performance testing. Day 8 records the direction. [ROADMAP.md](ROADMAP.md)

## D27 · Deterministic diagnostics

Day 9 reuses unified telemetry and readiness while assessing resource conditions through reproducible rules. Continuous windows gate pressure, growth, and relative network assessments. A contemporaneous process snapshot can provide limited contributor evidence. Fixed manual advice links to the finding that justifies it. Readiness and frozen evaluation references appear in a separate research context. Reports are transient local reads with no action or memory authority. [ARCHITECTURE.md](ARCHITECTURE.md)

## D28 · Day 10 HUD implementation direction

The approved Day 10 layout uses a large central circular AI core, segmented concentric orange rings, a glowing heartbeat emblem, technical typography, and orange and amber accents on deep charcoal. It will pair text interaction with live CPU and RAM, genuine assistant activity states, and recent action history. Keep SVG and CSS animation lightweight and respect reduced motion. Real voice activity, wake-word detection, and authorized system actions remain Day 13 milestones. [ROADMAP.md](ROADMAP.md)

## D29 · Local evidence with optional provider orchestration

The assistant scopes natural-language requests locally. The deterministic path remains the default, and Gemini can coordinate the same read-only tools after explicit opt-in. Provider output is untrusted and never becomes a resource reading. The provider receives an intent projection and fixed tool receipts. A bounded in-memory conversation can be cleared without touching telemetry history. Search remains an interface only.

## D30 · Obsidian HUD implementation

The AI Assistant route uses deep space `#080B0F`, panels `#111820`, orange `#F97316`, amber `#FFB454`, and titanium `#E2E8F0`. SVG arcs, technical markers, and the heartbeat emblem reflect actual request state with restrained motion. Live CPU, RAM, and storage come from existing telemetry. The voice bay stays visibly planned. Motion pauses when hidden and is disabled with reduced-motion preferences.

## D31 · Separate owner-controlled memory lifecycle

Day 11 uses an additive migration in the existing SQLite database. An explicit save persists a bounded projection of a current server report, which survives the telemetry retention window with its original UTC provenance. Owner notes, incident status, and reported outcomes remain editable separately. FTS5 with a parameterized fallback supports explainable, bounded local retrieval. Owner capability and loopback checks apply before access. The assistant may read authorized historical matches locally; write authority stays in the UI.

The 90-day default applies from record creation. Deleting memory removes its index entries and associated outcomes and does not purge telemetry. A shortened policy requires confirmation when it would expire existing records. Personal exports and database runtime files remain outside Git.

## D32 · Approved Day 14 HUD refinements

Reduce the oversized AI Core heading, use vertical space more efficiently, and keep the conversation input accessible. Remove duplicate connectivity indicators, add restrained technical HUD annotations, refine activity-based visual states, and preserve reduced-motion support. Day 11 retains the approved current HUD. Real voice-reactive visualization remains on Day 13. [ROADMAP.md](ROADMAP.md)

## D33 · Feedback and bounded adaptation

Day 12 records response quality separately from attempted recommendations, owner-reported outcomes, and measured windows. No old outcome is automatically converted to a new label. A same-workload comparison can support an observed trend while cause remains unverified. An adaptive order is limited to currently applicable recommendations and requires three distinct attempted cases per eligible recommendation. Operator scope, safety, and diagnostic rules retain priority. No automatic model updates or operational activation are introduced. [ML_STRATEGY.md](ML_STRATEGY.md)

## D34 · Day 13 voice and action boundary

Voice capture, speech recognition, diagnostic intent, authorization and execution, speech synthesis, and HUD events will have separate responsibilities. Registered targets and explicit confirmation are required for the appropriate action risks. Day 14 remains the comprehensive manual acceptance milestone. [AI_AGENT.md](AI_AGENT.md)

### Day 13 voice and Windows action boundaries

Use Windows System.Speech for English push-to-talk and local synthesis. Leave hands-free activation unavailable until a detector for the actual Hey Trion phrase has been verified. Keep capture opt-in and stop it during synthesis. Actions are exact allowlist matches with a separate owner lease. Sensitive requests use one-time owner-authenticated confirmations bound to the session, request, operation, and target. TRION manages the cancellable countdown and then submits a non-forced Windows request at zero OS delay. A submission status reports only acceptance by Windows. Keep actions outside the ADK tool registry and preserve the existing ML gates.

## D35 · Day 14 voice gate, request bounds and HUD

An exact phrase is insufficient when a constrained grammar can snap other speech to its nearest match. Both existing Windows voices, three rates, and 29 phrase specimens produced 174 in-memory test clips. At the strictest tested threshold, two exact clips passed and ten distractors passed. The experimental grammar stays outside the application. Push-to-talk and separate action authorization remain in place. Use a 16 KiB, five-second mutation request-body limit before JSON parsing, disable backend request-line logging by default, and prevent caching of assistant sessions. Scope chart and process polling to pages that display those feeds.

## D36 · Local MVP and publication

Use a local v1.0.0 tag for the verified MVP scope. Store only labeled fixture screenshots in the release source. Keep project licensing pending and obtain owner approval before publishing. The managed launcher must reuse healthy loopback services and stop through its own process boundary. It never identifies a target to terminate based on port ownership.

## D37 · Native shell and startup

Use the existing .NET 10 and WebView2 runtimes. Keep the Python collector and React production assets intact. Restrict IPC to preference/status operations under the exact local origin. Use the current-user Startup folder with native confirmation, default disabled. Package as an unsigned, prerequisite-dependent portable archive and keep the original v1.0.0 tag.

## Day 17 · DPAPI inventory before gateway

Use Windows user-scope DPAPI with independent randomized slots and SQLite metadata. Reuse the owner authorization and desktop origin. Ship fixed catalog probes before any inference routing. Persist conservative holds independently of credential records so replacement or deletion cannot bypass provider limits. Evidence-backed recovery and dispatch accounting belong to the gateway milestone.

## Day 18 · Listener and replay policy

Keep one backend process and collector. Only the backend owns the optional second loopback listener. Require independent client tokens and policy at dispatch. Use fixed provider endpoints. Admit cloud dispatch only with a trusted billing bound and explicit consent. Preserve the primary response boundary by failing closed after partial output or ambiguous dispatch. Expose the virtual model and capability limits to Day 19 clients.

## Day 19 · Reviewed configuration edits

Support one verified OpenCode schema and configuration scope. Preserve JSONC spans and use a digest-bound review for explicit owner approval. Separate a current-user protected gateway token from the app's config and encrypt backup contents. Stop automated restoration when the file has an external edit. Use documented manual setup for other compatible tools pending client acceptance.

## Day 20 · Activity and enforcement

Use a single typed and indexed display ledger with compatibility views for older reads. Record logical completion outcomes separately from provider attempts. Apply deletion and retention only to the display ledger. Reuse the desktop download restriction and offer sanitized text export there.

## Day 21 · TRION Live

Selected existing local Windows dictation and synthesis for bounded automatic turns. Capture pauses during playback to prevent feedback. The Ollama path reuses loopback discovery and quota enforcement. Native cloud audio requires a provider adapter, separate consent and an enforceable billing bound. Acoustic barge-in and the floating orb remain deferred.

## Day 22 · TRION Vision

Use the system picker for capture scope and a distinct owner selection for UI Automation. Picker metadata does not provide a durable HWND binding for desktop actions. Local English OCR supports evidence without provider access. Windows capture protections stay in force and cloud images stay disabled pending proven capability, independent consent and trusted billing.

## Day 23 · Computer Use

Constrain the initial executor to a TRION-owned native Workbench. Screen and accessibility text cannot supply commands, arbitrary handles or coordinates. UI Automation provides preferred execution and state verification. Pointer messages take coordinates only from freshly verified Workbench controls. Focus-sensitive input requires the actual foreground target. Unknown, sensitive and external actions fail closed.

## Day 24 · Companion and workflows

Hand off Live heartbeat to a native singleton while suspending WebView2. Release screen capture and Workbench authorization during the handoff. Use named deterministic Workbench templates and exact plan approval. Stop on uncertainty and require a fresh owner request for a revised plan.


## Day 25 · Companion and release scope

Use the backend lease for native text while the WebView is suspended. Retain the dashboard's screen authorization boundary for capture and Workbench. Keep browsers and text editors observation-only in authorized inspection. Defer native picker and target overlays until they have their own consent, lifetime, scope and cleanup verification. Keep v2.0 internal while owner activation and physical acceptance remain pending.


## Day 26 · Release and owner activation

Use versioned native build output outside the running owner's desktop directory. Qualify a portable preview with isolated data while keeping owner activation gated on exact previous-runtime provenance and restart approval. Matching the earlier native binaries and proving that a previous portable backend works against schema 3 are useful evidence, but neither identifies the source loaded by the running Python process.


## Day 27 · Compatible rollback evidence

Treat contract equivalence, byte-matched prior native binaries, and verified archive preservation as grounds for a compatible recovery candidate. Exact live Python provenance remains unknown. Require separate acceptance of residual risk and authorization for restarting the owner instance. Preserve post-migration records separately during recovery.

## Day 27 · Speech reliability and exposed owner credential

Keep the Windows dictation confidence floor and final recognition result. Use a small read-only CPU and RAM grammar alongside dictation. Reject out-of-scope local speech before reasoning. Keep action words out of the supplementary grammar and preserve the existing scoped Workbench stop command. Synthetic Indian English input improved in the comparison and remained unreliable. The current preview remains limited to the System.Speech `en-US` recognition path.

Replace the exposed owner key offline. The backend holds the key in process memory and has no rotation API. After explicit approval, stop only the verified collector and desktop. Under the collector lock, stage a freshly generated key in the protected database directory, verify its permissions and replace the sidecar atomically. Restart the backend and desktop, confirm the old key is rejected and verify the replacement in memory. Keep both secrets out of logs and chat. Re-unlock owner controls after restart.

## Day 27 · Local recognition engine selection

The laptop has an Intel Core i5-13420H with 8 cores and 12 logical processors, 15.76 GiB RAM, 3.60 GiB available during inspection and 85.88 GiB free on the project drive. No candidate engine or matching model cache was available in the project environment. The following numbers describe upstream benchmarks and model storage. Local recognition accuracy, latency and CPU load require a separately approved model download and a matched speech test.

| Candidate | Language support | Storage and CPU evidence |
| --- | --- | --- |
| OpenAI Whisper small | Multilingual English and Malayalam. Indian English recognition remains unmeasured. | Approximately 0.5 GB for the weights plus PyTorch and FFmpeg. The reference CPU run used 2,335 MB and took 6 min 58 s. [Whisper](https://github.com/openai/whisper) · [Languages](https://github.com/openai/whisper/blob/main/whisper/tokenizer.py) |
| faster-whisper small, CPU int8 | Same multilingual model family. Test Indian English and Malayalam separately. | 486 MB for the converted model plus runtime. The reference CPU run used 1,477 MB and took 1 min 42 s. [Model files](https://huggingface.co/Systran/faster-whisper-small/tree/main) · [CPU comparison](https://github.com/SYSTRAN/faster-whisper#small-model-on-cpu) |
| Vosk small en-IN | Dedicated Indian English model. The official catalog lists no Malayalam model. | 36 MB download. Small models typically use about 300 MB RAM. Published word error rate is 49.05% on NPTEL Pure. The 1 GB Indian English model reports 36.12% on that dataset. Comparable CPU timing is unavailable. [Vosk models](https://alphacephei.com/vosk/models) |

The Whisper comparison used 13 minutes of audio on an i7-12700K with eight threads and beam size five. These timings cannot predict a short command on this laptop. The Windows recognizer routed only five of 24 synthetic Indian English samples correctly. That result fails the reliability requirement for routine voice use.

Prioritize a local faster-whisper small int8 trial with four CPU threads, one utterance at a time and no batching. This fits the observed memory budget on paper and covers both requested languages. Compare correct intent, incorrect dispatch, clarification frequency, short-command latency, CPU, peak RSS and telemetry gaps on matched local inputs. Keep the existing Windows synthesis path. No model downloads or external audio transmission occurred during deployment.

## Day 28 · Recognition trial gate

The Windows speech adapter accepts a local recognizer through a bounded asynchronous interface. The default remains System.Speech. The optional recognizer must release capture on cancellation and return one utterance or no result. Windows synthesis stays independent. No new engine runs during standby.

The laptop reported 12 logical processors, 4.71 GiB available RAM and 85.88 GiB free on the project drive. The MIT-licensed multilingual small model at revision `536b0662742c02347bc0e980a01041f333bce120` needs 486,212,372 bytes for the four runtime files. These include the weights, configuration, tokenizer and vocabulary. The smaller multilingual base model has roughly 145 MB of weights. [Small files](https://huggingface.co/Systran/faster-whisper-small/tree/main) · [Base files](https://huggingface.co/Systran/faster-whisper-base/tree/main)

The isolated trial would use faster-whisper 1.2.1 with CTranslate2, Hugging Face Hub, tokenizers, ONNX Runtime, PyAV and tqdm. Use a verified local model directory, offline loading, CPU int8, four threads, one worker and no batching. The published small-model benchmark used 1,477 MB on an eight-thread i7-12700K run. Reserve separate space for dependencies and temporary files. [Dependencies](https://github.com/SYSTRAN/faster-whisper/blob/master/requirements.txt) · [Benchmark](https://github.com/SYSTRAN/faster-whisper#small-model-on-cpu)

Require at least 90% correct intent on a held-out Indian English command set, no unauthorized dispatch from silence or unrelated speech, clean cancellation, peak RSS below 2 GiB and a short-command p95 below three seconds. Track CPU, startup and collector gaps separately. Test Malayalam and mixed speech independently. Synthetic voices alone cannot qualify physical recognition. The previous Windows results of 5/24 Indian English and 27/36 US English remain below the proposed target. Installation and downloads await approval.

## Day 29 · Application boundaries

Use the existing Windows registry of supported executables. Calculator supports two operands of up to two digits and addition, subtraction or multiplication. Verify the display against independently computed arithmetic. Restrict browser navigation to three approved HTTPS home pages and a bounded Google query. Use separate temporary browser contexts and voluntary page inspection. Keep physical pointer and keyboard automation confined to Workbench. The owner can review, pause, cancel or stop application tasks without giving a model control.

The laptop reported 12 logical processors, 4.97 GiB available RAM and 85.84 GiB free storage. The pinned faster-whisper small model still requires 486,212,372 bytes plus dependencies. The MIT license and dependency list were reviewed again. The trial awaits approval. [Model revision](https://huggingface.co/Systran/faster-whisper-small/tree/536b0662742c02347bc0e980a01041f333bce120) · [Requirements](https://github.com/SYSTRAN/faster-whisper/blob/master/requirements.txt)
