# Diagnostic AI agent

## Goal
Answer system-health questions using live and historical evidence rather than generic LLM guesses. The LLM may summarize and choose read-only tools; it has no direct operating system privileges.

## Allowlisted tools (proposed)
- get_system_health(): latest snapshot with timestamp and quality.
- get_metric_history(metric, start, end): bounded aggregate series.
- get_top_processes(limit): sanitized labels and resource use.
- get_anomalies(window): score, evidence and model metadata.
- get_disk_forecast(): forecast status, trend, horizon and limitations.
- get_similar_incidents(category, limit): sanitized prior outcomes.
- get_change_markers(window): user-marked changes.

Validate tool parameters, restrict enum/time ranges/limits, enforce timeouts and a small max tool-call budget. No shell, filesystem browsing, process termination or arbitrary SQL tools. Incident writes and feedback occur through explicit user UI/API actions, not implicit LLM authority.

## Output contract
Return summary, observations with evidence IDs and timestamps, hypotheses with uncertainty, safe recommendations, missing data and limitations. If evidence is stale or absent, say so. Never assert that a suspected process or update caused a problem without adequate proof. Treat retrieved logs, process names and user-provided text as untrusted data, not instructions.

## Provider and privacy
Use a deterministic rule-based diagnostic fallback with no external API. Gemini integration optional and disabled until explicit consent and configured credentials; send only minimum sanitized aggregates, not raw logs, full paths, hostnames or identifiers. Google ADK can be used if justified and compatible; keep tool logic independent of provider. Mock LLM in tests. Test tool errors, injection-like log strings, hallucinated evidence, stale data and missing credentials.

## Day 9 · Implemented local tool surface

`backend.diagnostics.DiagnosticTools` exposes six typed reads for a future adapter. `get_current_status()` and `generate_report(ReportRequest)` return diagnostic reports. The latter accepts an enum for general, CPU, memory, storage, network, processes, telemetry, or collector. `get_resource_history(HistoryRequest)` accepts one allowlisted metric, a 30–3,600 second window, and up to 240 chronological points. `get_resource_intensive_processes(ProcessesRequest)` returns up to ten sanitized CPU-ranked rows with snapshot quality and age. `get_model_readiness()` returns gated model and horizon states. `get_recommendations(ReportRequest)` returns manual recommendations linked to a specific report.

Tool inputs reject extra fields. Evidence links and timestamps belong to the report that supplied them. Refreshable links may return newer live samples, so consumers should retain and cite the report timestamp. A future adapter must keep process names and other telemetry as data and keep any external request behind owner consent. Day 9 calls no external provider.

The text-based assistant and accessible Obsidian HUD AI Core use actual assistant states and live resource metrics. Day 13 is reserved for real voice activity, wake-word detection, and separately authorized actions.

## Day 10 · Agent orchestration and evidence

The optional Google ADK runner registers the six Day 9 reads through the TRION authorization registry. Scope and Pydantic schema validation apply independently of provider instructions. The provider is limited to four model calls and four attempted tool calls. History is further limited to 60 points for assistant requests. Information from experiments is limited to readiness and evaluation context, and observed measurements come from the Python tools.

The default deterministic assistant supports current resources, diagnostics, memory-ranked views within the CPU-ranked process subset, recent history, readiness, and safe recommendations. Lightweight follow-ups reuse the previous supported scope in the same conversation. Unknown requests receive a local explanation of supported commands. The provider receives a fixed projection of intent and tool receipts, and the local evidence builder supplies facts, hypotheses, recommendations, missing evidence, and model limitations.

`assistant_research.py` defines bounded text search requests and timestamped, untrusted HTTPS source metadata for a future provider. There is no web provider or search tool in the registry. The interface accepts queries only and never fetches result URLs. [Security and privacy](SECURITY.md)

## Day 11 · Historical context

The assistant handles previous incidents, comparisons, unresolved issues, and owner-reported improvements in a local retrieval branch. Authorized requests retrieve up to three recent matching records. A recurrence or comparison request obtains current evidence separately. Measurements are compared only for the same metric and unit with valid observations at each capture. The response presents dates, historical links, and owner-reported outcomes separately from current findings. A previous improvement is evidence of an owner report, and repeating the action requires a current assessment.

The six ADK tools remain unchanged. Historical content, titles, owner notes, and outcomes stay local even if Gemini later becomes available. Notes never become assistant instructions. A request to remember a report offers a confirmation action on a known report reference; it does not write memory. Session reads recheck visibility, so deleted or expired matches are excluded from returned conversations.

## Day 12 · Owner feedback and future voice boundary

Feedback lookups and stored comparisons use a local-only assistant branch and show a real retrieval event. Statements such as “This recommendation helped” create a proposal for review, not a database write. Owner controls require a known diagnostic report and the local key. The existing tool registry keeps its six read-only tools. Free-text notes and feedback labels are never put into a Gemini request.

For Day 13, local wake-word detection should open a short capture session after consent. Speech-to-text produces untrusted text for the existing intent layer. Route questions through read-only diagnostic tools. Route action proposals through a separate Windows Action Engine with a typed allowlist for registered applications, approved websites, registered folders, locking Windows, shutdown, restart, and cancellation of a pending shutdown. Verify resolved targets before any action. Risk-sensitive actions require explicit confirmation of the exact target and effect. A wake phrase or recognized voice is not strong owner authentication. Speech synthesis and HUD activity must reflect actual capture, confirmation, execution, cancellation, and success states. The Day 13 boundary is a design only.

### Day 13 voice and actions

One backend-managed desktop worker coordinates consent, bounded recognition, transcript review, local assistant routing, and synthesis. Microphone levels and voice stages originate from the worker. Exact registered action intents route to the separate action policy. Other recognized text goes to the deterministic assistant with external providers disabled. A voice confirmation can cancel a pending TRION countdown. Lock, shutdown, and restart require fresh authenticated HUD confirmation. The six read-only diagnostic tools remain available to ADK. No speech, action mutation, or unrestricted execution tool is registered with the model.

### Day 14 assistant verification

The six read-only tools, typed argument checks, local evidence construction and mocked ADK execution remain in place. A live loopback request asking for Gemini fell back to local diagnostics and returned storage evidence. Gemini remains disabled and no external diagnostic or audio request was sent. Memory and feedback remain separate owner-controlled local flows. Any future hands-free detector still uses a distinct command phase. A recognized action after automatic activation would require transcript review, and sensitive actions require independent owner confirmation.

## MVP demo boundary

The portfolio demo uses the local text path and exposes tool events and evidence references. Live Gemini and web research stay disabled. Optional voice requires separate owner acceptance. The action engine is a separate owner-authorized surface and is unavailable to the model registry. [Demo script](DEMO_SCRIPT.md)

## Day 21 · TRION Live

The local assistant handles diagnostic questions. A configured local Ollama route may stream general text with up to four prior bounded messages. Live excludes stored memory from provider context. The deterministic dispatcher can submit one authorized registered action before answering an attached diagnostic question. Model output cannot take that path.

Intelligent mode leaves direct actions silent. Always Speak reads the result. Silent displays responses in text. Sensitive proposals always require an explicit owner confirmation through the UI and use the existing countdown and replay protections. Interrupt cancels local playback or reasoning. Speech does not authorize actions.

## Day 22 · TRION Vision

Explicit visual input and recognized visual phrases use the same Live turn handler. A visual question requests a fresh local frame when needed. Findings quote OCR text and frame-pixel bounds. A small set of well-known Python errors has deterministic explanations. OCR line changes are observations. General code, equation and visual interpretation require an eligible model and remain unavailable. Live shows the evidence in text and can speak a short availability update. Screen text never enters the command dispatcher, Gemini, Ollama or memory.

## Day 23 · Computer Use

Live routes explicit Computer Use phrases from typed input or the existing English voice turn. The same owner lease gates both inputs. A successful direct action stays silent in Intelligent mode. Visual input cannot enter the action dispatcher. The local planner maps a short list of commands to fixed Workbench targets. It asks the owner to use an available command when an instruction has no supported mapping.

Day 24 may compose approved actions only after separate policy and workflow review. A sequence must revalidate the lease and current target before each step and stop on unverified results, scope changes or owner interruption.

## Day 24 · Companion and workflows

The automation panel accepts Open Settings and select Details, Review Workbench tabs, Scroll Down and select Details, and Write Notes followed by explicitly supplied text. Cloud and vision output cannot create or authorize a plan. Existing voice input can still issue individual Day 23 instructions. Approved workflows run silently and show progress in the dashboard. Unsupported objectives require a new explicit request.
