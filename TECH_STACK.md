# Technology stack

| Layer | Selected or proposed technology |
|---|---|
| Platform | Windows, terminal-based Codex workflow |
| Language | Python 3.12 preferred; inspect availability; TypeScript |
| Collector | psutil; optional Windows Event Log adapter later |
| Backend | FastAPI, Uvicorn, Pydantic |
| Database | PostgreSQL/Supabase originally planned; SQLite local-first proposal pending approval |
| ML | scikit-learn, Pandas, NumPy; Isolation Forest, simple regression |
| LLM | Local deterministic assistant by default. Optional Gemini via Google Gen AI SDK 3.9.0, with a configurable model and opt-in disclosure |
| Agent | Google ADK 2.16.0 optional provider adapter, Pydantic tool registry, bounded in-memory conversation state |
| Frontend | React, TypeScript, Tailwind CSS, Recharts |
| Transport | HTTP, WebSocket or polling fallback |
| Tests | pytest, frontend tests/build, mocked telemetry |
| Version control | Git/GitHub |

Inspect installed versions and official package compatibility at implementation time. Pin tested dependencies/lockfiles. Use only necessary packages per phase. Do not assume external API access, credentials, hosting accounts or paid services. Docker/cloud deployment optional; host telemetry must come from the actual Windows host, not a container's isolated metrics. Do not deploy local diagnostic API publicly.

The Day 10 optional pins resolved with the existing FastAPI, Pydantic, and ML dependencies on Windows Python 3.12.10. The HUD uses React, native SVG, and CSS motion with reduced-motion support. No browser-side provider SDK or audio dependency is required.

Day 11 uses standard-library SQLite and optional built-in FTS5. The bounded keyword fallback works without FTS5. No new project dependencies were required.

### Day 13 speech and desktop providers

Windows System.Speech uses the installed desktop English (US) recognizer and local Microsoft David Desktop and Zira Desktop voices found on this machine. No new package or model download was needed. Malayalam capture and synthesis remain unverified. The [openWakeWord catalog](https://github.com/dscripka/openWakeWord) did not provide a verified Hey Trion model. The official Faster-Whisper [English tiny](https://huggingface.co/Systran/faster-whisper-tiny.en/tree/main) and [multilingual tiny](https://huggingface.co/Systran/faster-whisper-tiny/tree/main) alternatives are MIT-licensed and require approximately 78 MB each. Neither was installed or benchmarked. The multilingual Whisper [tokenizer lists Malayalam](https://raw.githubusercontent.com/openai/whisper/main/whisper/tokenizer.py). Windows operations use a fixed installed path, registered app identity, or Windows API. The [Windows shutdown reference](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/shutdown/) documents the force behavior of nonzero timers.

### Day 14 compatibility and dependency audit

Verified Windows build 26300, Python 3.12.10, Node 24.14.0, npm 11.9.0 and existing Edge automation. Kept System.Speech for local English capture and synthesis. No speech packages or model assets were downloaded. The [System.Speech engine](https://learn.microsoft.com/en-us/dotnet/api/system.speech.recognition.speechrecognitionengine) supports an in-process grammar but the exact phrase experiment failed the local reliability gate. The [openWakeWord catalog](https://github.com/dscripka/openWakeWord) has no verified Hey Trion model for this build. Its code uses Apache 2.0 and included models have separate licensing. Custom model quality and acknowledgement of asset licenses are prerequisites. No Malayalam OS provider was found.

Only the project virtual environment's pip was updated, from 25.0.1 to the SHA-256-verified [pip 26.3.1 wheel](https://pypi.org/project/pip/26.3.1/). The OSV query initially reported 12 advisory identifiers for pip, including aliases. The repeated 65-package query and the npm dependency audit reported no known affected packages. Package compatibility passed pip check.

The openWakeWord Windows path uses ONNX Runtime. Its bundled pretrained models are CC BY-NC-SA 4.0. [Sherpa-ONNX open-vocabulary keyword spotting](https://k2-fsa.github.io/sherpa/onnx/kws/pretrained_models/index.html) is another candidate, with a documented 19 MiB unpacked English model bundle and a separate runtime. Its pronunciation, latency and false-trigger behaviour for Hey Trion were not evaluated here.

## MVP reproducibility

Use Python 3.12 and the Node engine range in the frontend package manifest. The release records frontend version 1.0.0 with the existing dependency versions. Setup installs locally from requirements and the npm lockfile. Provider-specific packages remain optional. See [installation](INSTALLATION.md) and [third-party notices](THIRD_PARTY_NOTICES.md).

Releases keep the verified transitive Python versions in [Windows constraints](constraints-windows.txt). Constraints bound resolution without requiring optional packages in the base environment.

## Windows desktop preview

.NET 10 WinForms and the pinned Microsoft WebView2 SDK 1.0.4370.26 reuse the installed Evergreen runtime. The desktop uses ASP.NET Core Kestrel for private production assets and a loopback API gateway. The Python and npm dependency sets remain unchanged. The existing browser launchers are still supported. [Desktop architecture](DESKTOP_ARCHITECTURE.md)

## Day 17 · Vault adapters

The vault adds no runtime packages. It uses Python ctypes with [Windows DPAPI](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata) and Python's standard TLS/HTTP stack. Catalog adapters target [NVIDIA NIM](https://docs.nvidia.com/nim-operator/latest/guardrail.html), [Gemini](https://ai.google.dev/api/models), [OpenAI](https://developers.openai.com/api/reference/resources/models/methods/list) and [Ollama](https://docs.ollama.com/api/tags). Anthropic, Groq, DeepSeek, OpenRouter and custom providers support inventory management. Their validation adapters are unavailable.

## Day 18 · Transport

The embedded listener reuses FastAPI and Uvicorn. Outbound HTTP/1.1 uses asynchronous standard-library sockets and TLS plus the existing pinned h11 0.16.0 dependency. Catalog and request contracts follow the providers' official API references. [NVIDIA NIM](https://docs.nvidia.com/nim/large-language-models/latest/api-reference.html) · [Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai) · [OpenAI Chat Completions](https://platform.openai.com/docs/api-reference/chat/create) · [Ollama OpenAI compatibility](https://docs.ollama.com/api/openai-compatibility) · [Ollama model inspection](https://docs.ollama.com/api/show)

## Day 19 · Integration formats

OpenCode uses its v2 OpenAI-compatible runtime and documented file substitution. TRION parses bounded JSON/JSONC and patches provider/default value spans with no added dependencies. Windows native ACLs and DPAPI protect the separate token and backups. [OpenCode provider setup](https://opencode.ai/docs/providers/) · [OpenCode config and precedence](https://opencode.ai/docs/config/)

## Day 21 · TRION Live

Live uses the existing en-US Windows System.Speech path, default Windows input and output, installed synthesis voices and volume configuration. Indian English, Malayalam and Manglish are unverified. Ollama streams text over loopback without receiving audio. No packages or model downloads are required.

Provider references include [Microsoft System.Speech](https://learn.microsoft.com/en-us/dotnet/api/system.speech.recognition.speechrecognitionengine), [Ollama OpenAI compatibility](https://docs.ollama.com/api/openai-compatibility), [Gemini Live](https://ai.google.dev/gemini-api/docs/live) and [OpenAI Realtime](https://platform.openai.com/docs/guides/realtime). Cloud transports and trusted realtime cost limits remain unavailable.

## Day 22 · TRION Vision

The Windows app reuses WebView2's capture hook and system picker. Edge uses the same standard video-only capture path. This avoids adding a capture framework or using a desktop screenshot fallback. Windows OCR runs locally through a fixed PowerShell bridge with in-memory input. English (US) was verified on this host. Microsoft's supported desktop deployment guidance requires package identity for `Windows.Media.Ocr`, so unpackaged availability is checked at runtime. This build makes no Malayalam or mathematical OCR claims. [WebView2 screen capture](https://learn.microsoft.com/en-us/dotnet/api/microsoft.web.webview2.core.corewebview2.screencapturestarting) · [Windows Graphics Capture](https://learn.microsoft.com/en-us/windows/apps/develop/media-authoring-processing/screen-capture) · [Windows OCR](https://learn.microsoft.com/en-us/uwp/api/windows.media.ocr) · [UI Automation properties](https://learn.microsoft.com/en-us/windows/win32/winauto/uiauto-automation-element-propids)

## Day 23 · Computer Use

The Workbench is a supervised WPF child using Windows PowerShell with fixed scripts. UI Automation invokes, selects, focuses, scrolls and updates the dedicated Notes field through known patterns. Win32 sends bounded left, right, double-click and Enter messages only to the workbench HWND. The app acknowledges these messages locally. Independent system-wide pointer movement and generic shortcut injection are outside the adapter. No new packages were installed. [Windows UI Automation patterns](https://learn.microsoft.com/en-us/dotnet/framework/ui-automation/ui-automation-control-patterns-overview)

## Day 24 · Companion and workflows

The native orb uses a topmost WinForms tool window with no activation on show. GDI+ paints the status rings. Animation runs at four ticks per second during active states and respects reduced-motion settings. The orb listens only to real Live microphone levels. The app saves a bounded position and size file. [WinForms window activation](https://learn.microsoft.com/dotnet/api/system.windows.forms.form.showwithoutactivation) · [WinForms DPI events](https://learn.microsoft.com/dotnet/api/system.windows.forms.form.dpichanged)
