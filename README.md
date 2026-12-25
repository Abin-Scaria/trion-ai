# TRION AI

**Local-first Windows diagnostics and an evidence-grounded AI assistant**

Built by **Abin Scaria** · [Engineering case study](CASE_STUDY.md) · [FDE portfolio](FDE_PORTFOLIO.md)

When a laptop slows down, a CPU snapshot tells you little about what happened before it. TRION connects live measurements to recent history, explains which conditions the evidence supports, and lets the owner record what helped.

![Obsidian AI Core showing a storage question, diagnostic evidence and resource readings](docs/assets/assistant-demo.png)

*The screenshots show the actual interface with isolated demo data. [Overview](docs/assets/overview-demo.png) · [Processes](docs/assets/processes-demo.png) · [Intelligence](docs/assets/intelligence-demo.png) · [System Memory](docs/assets/system-memory-demo.png)*

## What it does

- **Monitor Windows.** Capture CPU, RAM, storage and network readings every five seconds, with process snapshots every 15 seconds. Charts flag stale or missing evidence.
- **Investigate a slowdown.** Ask “Why is my laptop slow?” The local assistant calls bounded, read-only tools. Diagnostic rules distinguish a spike from sustained pressure and explain when history is insufficient.
- **Remember outcomes.** Save reports and notes in an owner-controlled SQLite archive. Comparable feedback can reorder relevant recommendations. Sparse feedback preserves the original order.
- **Review desktop tasks.** The native companion supports text conversations, local screen analysis with consent and narrowly scoped actions. Calculator was verified on Windows. Browser tasks used isolated fixtures. Editor automation remains experimental.

## Architecture

| Layer | Technology and responsibility |
| --- | --- |
| Collection and API | Python 3.12, psutil, SQLite and FastAPI on loopback |
| Interface | React, TypeScript, Vite, Tailwind CSS and Recharts |
| Windows desktop | .NET 10, WinForms, WebView2 and Windows UI Automation |
| Model evaluation | NumPy and scikit-learn with chronological holdouts |
| Agent orchestration | Deterministic local routing and optional Google ADK with Gemini |

[System diagrams](PREVIEW_ARCHITECTURE.md) · [Agent workflow](AI_AGENT.md) · [Security boundaries](SECURITY.md)

The assistant validates tool arguments and grounds responses in diagnostic evidence. The Windows Action Engine handles execution separately, with fresh owner confirmation for sensitive operations. Gemini tool calls were **mock-tested**. Live Gemini and web research are disabled.

## Experimental ML

TRION computes 105 time-aware features, resets rolling windows across gaps and fits feature selection on training data. Median/MAD measures robust deviations. Isolation Forest isolates unusual observations. Walk-forward evaluation compares CPU, RAM and storage forecasts against persistence.

A frozen evaluation had **10.76% temporal coverage** and no ground-truth anomaly labels. Threshold crossings describe model behavior. Detection accuracy remains unknown. Operational scoring, forecasts and alerts stay disabled. [Methods and results](ML_MODEL_REPORT.md)

## Run locally

Use Windows, Python 3.12 and Node.js 20.19+ on the 20.x line or 22.12+. From the repository root in PowerShell, run

```powershell
.\setup.ps1 -Development
.\start-trion.ps1
```

Open [the local dashboard](http://127.0.0.1:5173). First startup initializes the local database and owner key. Use `.\stop-trion.ps1` to stop launcher-managed services. See the [installation guide](INSTALLATION.md) for native desktop prerequisites, owner access and tests.

## Verification and limits

The Day 29 development checkpoint passed **188 backend tests, 44 Edge tests and 52 isolated native checks**, plus TypeScript and production builds. [Acceptance evidence](ACCEPTANCE_TESTS.md)

A 10-minute voice-disabled HUD run measured backend CPU at **0.52% of host capacity** and median resident memory at **51.3 MiB**. A separate 33-second collector run measured **0.98%** and **88.5 MiB**. [Conditions and measurements](PERFORMANCE_REPORT.md)

The desktop preview remains under development. Audible playback was owner-confirmed. English push-to-talk recognition remains unreliable, the microphone defaults to off and Hey Trion activation is unavailable. Power actions were tested with mocks. [Development status](PROGRESS.md) · [Roadmap](ROADMAP.md)
