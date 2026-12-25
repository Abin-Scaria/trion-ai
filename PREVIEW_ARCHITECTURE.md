# TRION AI internal preview architecture

The diagrams describe the Windows desktop and its local services. See [security policy](SECURITY.md) and [release readiness](RELEASE_READINESS.md) for consent and verification boundaries.

## System overview

```mermaid
flowchart LR
  Host[Windows host] --> Collector[psutil collector] --> DB[(SQLite)]
  DB --> API[FastAPI on loopback]
  API --> Desk[WinForms and WebView2]
  API --> Browser[React browser dashboard]
  API --- Diagnostics[Diagnostic tools and assistant]
  API --- Memory[Owner memory and feedback]
  API --- ML[Experimental ML evidence]
  API --- Live[Live text, Vision and Workbench]
  API --- Gateway[Owner Vault and scoped gateway]
```

## Telemetry and diagnostics

```mermaid
flowchart LR
  Read[Host metrics and process snapshots] --> Quality[Timestamp, freshness and quality checks]
  Quality --> Evidence[Bounded current and historical evidence]
  Evidence --> Rules[Deterministic diagnostic rules]
  Rules --> Report[Findings, limitations and recommendations]
  Report --> Owner[Owner review or explicit archive save]
```

## Experimental ML

```mermaid
flowchart LR
  History[Read-only chronological samples] --> Prep[Validation and causal rolling windows]
  Prep --> Split[Gap-aware train, validation and test]
  Split --> Fit[Train-only Median/MAD and Isolation Forest]
  Split --> Forecast[Walk-forward forecasting]
  Fit --> Replay[Frozen holdout replay and drift]
  Forecast --> Replay
  Replay --> Gate[Coverage, representation and calibration gates]
  Gate --> Disabled[Operational scoring, predictions and alerts disabled]
```

## Vault and gateway

```mermaid
flowchart LR
  Owner[Owner authentication] --> Vault[Vault controls]
  Vault --> DPAPI[(Current-user DPAPI ciphertext)]
  Client[Local client token] --> Gateway[OpenAI-compatible loopback gateway]
  Gateway --> Policy[Route, quota, context and cost policy]
  Policy --> Sink[Authorized upstream adapter]
  Policy --> Holds[(Persisted holds and budgets)]
  Sink --> Events[Sanitized Activity Center]
```

Hosted inference remains unverified. Acceptance uses a mock upstream.

## Coding-tool integration

```mermaid
flowchart LR
  Detect[Discover supported OpenCode config] --> Review[Owner reviews bounded patch]
  Review --> Apply[Protect backup and create scoped token]
  Apply --> Client[OpenCode loopback client]
  Client --> Gateway[Gateway model list and completions]
  Apply --> Restore[Hash-checked restore and token revocation]
```

## Live and the floating orb

```mermaid
flowchart LR
  Authorize[Owner starts bounded Live lease] --> Dashboard[WebView2 Live dashboard]
  Dashboard --> Release[Release capture and Workbench authority]
  Release --> Orb[Native orb maintains heartbeat and text]
  Orb --> Restore[Restore dashboard for fresh consent]
  Orb --> End[Emergency stop revokes lease]
  Dashboard --> End
```

## Vision and Computer Use

```mermaid
flowchart LR
  Owner[Explicit screen consent] --> Picker[Dashboard capture picker]
  Picker --> OCR[Local OCR and read-only UI Automation]
  Picker --> Workbench[Separate Workbench-only control grant]
  Workbench --> Commands[Allowlisted semantic actions]
  Commands --> Verify[Check target identity and result]
  Picker --> Revoke[Scope change or stop revokes permission]
```

## Observe, act and verify

```mermaid
flowchart LR
  Observe[Inspect approved Workbench state] --> Preview[Preview bounded steps]
  Preview --> Approve[Owner approves task]
  Approve --> Dispatch[Validate scope and execute one step]
  Dispatch --> Check[Verify observed result]
  Check --> Dispatch
  Check --> End[Complete or stop on failure]
  Approve --> Stop[Pause, cancel or emergency stop]
  Dispatch --> Stop
```

## Authorization boundaries

```mermaid
flowchart LR
  UI[Loopback web UI and restricted native bridge] --> Auth[Origin and owner authorization]
  Auth --> Consents[Separate Live, capture and Workbench grants]
  Consents --> Allowlist[Deterministic target and action checks]
  Model[Model output, OCR and stored notes] --> Evidence[Untrusted input to policy]
  Evidence --> Allowlist
  Allowlist --> Windows[Scoped Windows executor]
  Expiry[Expiry, cancellation and emergency stop] --> Consents
```
