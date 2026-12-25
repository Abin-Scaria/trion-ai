# Project context and conversation decisions

## Identity
TRION AI — Personalized System Intelligence and Predictive Diagnostics. Tagline: Monitor. Learn. Predict. Resolve. Optional expansion: Technical Resilience and Intelligent Operations Network. Name selected over Alpha and Sentinel AI; trademark/domain availability not verified.

## Why this project
The owner wants a distinctive solo portfolio project targeting Forward Deployed Engineer, AI Engineer and ML Engineer roles, with a 15-day MVP target. Earlier ideas included enterprise incident management and AIOps; the chosen direction is a personal Windows IT assistant with future small-business applicability. Existing Windows tools (Task Manager, Event Viewer, Reliability Monitor, Storage Sense) and commercial AIOps already cover many functions. Do not claim market-first innovation. The differentiation is combining personal baselines, historical evidence, application impact analysis and outcome-aware troubleshooting in a coherent local-first experience.

## User journey
A user asks why their computer has become slow. TRION retrieves actual recent metrics, compares comparable historical windows, examines top resource-consuming processes and optional sanitized events, identifies plausible contributors, shows evidence and uncertainty, and recommends safe user-performed actions. After the user tries a solution, TRION records feedback and compares before/after metrics. On recurrence it retrieves relevant past outcomes. Correlation is not proof of causation.

## Scope
MVP: single Windows device, monitoring, historical metrics, baseline/anomaly detection, simple storage forecast when data supports it, evidence-grounded chat, incident history, feedback and dashboard. Read-only diagnostics. Later: voice, multi-device fleet, offline LLM, approved remediation, richer integrations and hardware health modeling. No promise of physical hardware failure prediction.

## Development workflow
Owner uses Codex CLI in Windows terminal. ChatGPT provides planning; Codex implements in local repository; owner approves, tests and learns. Context is transferred through these Markdown files, not automatic chat sync. Update documents as decisions evolve. No application implementation has been verified yet.

## v1.0.0 MVP positioning

TRION AI is a local-first Windows desktop intelligence platform for evidence-backed diagnostics and owner-controlled follow-up. The initial roadmap delivered a single-workstation MVP suitable for a technical portfolio. Operational ML, hands-free voice and external AI remain behind their own evidence or consent boundaries. [Release notes](RELEASE_NOTES.md)

## Day 17 · API Vault

The API Manager adds owner-controlled local credential inventory and explicit catalog validation. Routing, coding-tool integrations and TRION Live remain future work. The Vault and assistant provider configuration are independent. See [architecture](ARCHITECTURE.md#day-17--api-vault) and [security](SECURITY.md#day-17--vault-boundary).

## Day 18 · Local API gateway

API Manager now controls a separate client listener at `http://127.0.0.1:8765/v1`. This interface serves external OpenAI-compatible clients using revocable bearer tokens. It remains independent of the diagnostic assistant and its Gemini setting. Day 19 can build per-client configuration on top of this contract.

## Day 19 · Coding tool integrations

API Manager now guides external coding clients through the local Gateway. OpenCode 2.2.1 supports owner-approved global configuration. Cline, Continue, Aider, Roo Code, Kilo Code and compatible custom clients have manual instructions and independently revocable tokens. [Installation](INSTALLATION.md#coding-tool-integrations)

## Day 20 · Activity Center

API Manager now includes one owner-only Activity Center for gateway traffic, credential activity, integration changes, security, and local module events. It shows observed usage and current provider health separately. Development fixtures do not populate owner history.

## Day 21 · TRION Live

Live adds an owner-authorized conversation alongside the assistant. Windows speech provides alternating capture and playback with automatic turns. Diagnostics work offline. A configured Ollama route can stream text over loopback. Cloud audio, wake-word activation and the floating orb remain unavailable.

## Day 22 · TRION Vision

TRION Vision adds separate, owner-approved screen sharing to Live. The system picker scopes capture to the chosen window or monitor. Local English OCR and a separately selected read-only accessibility inspection surface provide visible evidence. Visual questions can use the existing text and voice-turn paths.

## Day 23 · Computer Use

The first Computer Use adapter controls a dedicated, temporary Windows Workbench from TRION Live. The workbench provides navigation tabs, scrolling and an in-memory notes field. An owner grants individual action types. Native results appear only after verification.

## Day 24 · Companion and workflows

Day 24 adds a native floating companion for an authorized Live session and a reviewable sequence runner for the TRION Workbench. The desktop host keeps Live active while WebView2 is suspended.


## Day 25 checkpoint

The current source adds Live teardown and floating handoff hardening. The owner's healthy backend remains on schema 3. Schema 7 was rehearsed on an isolated copy. Day 26 packaging is gated on controlled activation and the acceptance criteria in [release readiness](RELEASE_READINESS.md).


## Day 27 · Owner runtime boundary

The owner runs the native `v2.0.0-preview.1` desktop with one loopback collector and a schema 7 archive. The compatible 1.1.0-rc.1 recovery build and protected schema 3 backup remain available. Exact source provenance for the legacy live process remains unknown. Final physical acceptance is pending.

## Day 28 · Floating companion

Day 27 deployment is accepted. The owner desktop remains on the preview release. Day 28 development uses isolated desktop builds and temporary profiles. The owner stopped the physical recognition test and requested that the microphone stay off. The audible playback pass and unresolved physical voice checks carry forward.

## Day 29 · Application scope

The verified owner runtime still uses the Day 27 desktop. Day 28 has an isolated native build and a compatible route set. Its full conversation history requires the corresponding backend. Day 29 adds separate, reviewed application tasks in development. The owner microphone remains off.
