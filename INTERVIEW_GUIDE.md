# TRION technical interview guide

| Question | Answer |
| --- | --- |
| What problem does TRION solve? | It helps a Windows owner investigate a recurring slowdown with evidence, plausible alternatives and remembered outcomes. An isolated utilization reading cannot explain the problem. |
| Why FastAPI? | Typed request validation, OpenAPI and scoped endpoints make data quality and authorization explicit. Long collector and training work stay off the request loop. |
| Why SQLite? | One on-device database provides transactions, retention, indexed evidence queries and full-text search where available. No large embedding service is required. |
| Why React and TypeScript? | Shared rendering, API types and accessible loading/error states keep the telemetry, archive and HUD consistent. |
| How does psutil sample Windows? | Platform counters feed host utilization and process snapshots. Counter deltas over monotonic time yield network rates. Access denied, PID reuse and warm-up are explicit. |
| What is MAD? | The median absolute deviation measures median distance from the median. TRION scales MAD and uses IQR only when it has usable spread. |
| How does Isolation Forest work? | Random partitions isolate some examples with shorter paths. TRION uses the negated sample score and a saved threshold for offline evidence. |
| Why chronological splits? | Retrospective data better resembles future operation when test observations always follow fitting and selection. Gaps and split boundaries reset trailing features. |
| What is leakage? | Evaluation information entering training, feature design, or horizon inputs. TRION fits preprocessing on training and keeps the latest test split independent. |
| How are features selected? | A predeclared shortlist is filtered by training availability, spread and clipped pairwise correlation. No forward observations or target leakage enter a feature. |
| How are forecasts evaluated? | Walk-forward MAE, RMSE and median absolute error compare candidates with persistence. Separate calibration residuals can produce a preliminary interval. |
| Why is operational ML disabled? | Coverage and representative labels remain weak. Candidate fitting and unlabelled threshold crossings cannot establish operational reliability. |
| What is distribution drift? | A change between saved training data and recent input. TRION reports robust shifts and distribution distances. Network drift alone is no evidence of a fault. |
| How does diagnostic provenance work? | A finding names its observation and UTC range, flags and limitations. Saved reports preserve historical snapshots and label them separately from live readings. |
| How does Google ADK tool calling work? | Bounded structured intent can guide mock-verified ADK calls. The local registry checks schemas, matching intent and budgets. Its results stay on-device. |
| Why is Gemini optional? | The local path can render evidence without network access. A separately enabled external provider may receive limited intent and receipts. |
| How does memory work? | Owner authorization gates report saves, retrieval, retention and deletion. It preserves selected evidence with provenance and no persistent raw chat by default. |
| How does adaptive ranking work? | It conservatively adjusts the order of recommendations that already fit the current diagnosis. It needs comparable attempted feedback and does not retrain a model. |
| How are Windows actions authorized? | A separate armed session, fixed registry and unlocked desktop are required. Sensitive actions use a short, single-use action-bound confirmation and power countdown. |
| What about prompt injection? | Raw prompts, private telemetry and notes stay out of external tool payloads. Tools are read-only and independently validated. The executor is outside the model's registry. |
| Why did wake activation fail? | The constrained grammar missed exact synthetic clips and matched similar phrases. There was no basis to enable hands-free capture. |
| How did you optimize the HUD? | Restrained SVG/CSS animation with reduced motion and route-scoped polling keeps unused history and process feeds off the HUD. |
| How could this scale to enterprise? | First define tenant and authorization boundaries, lifecycle management and consistent fleet metrics. Evaluate consent, policy and central aggregation with a pilot before changing the single-device design. |
| What would you improve next? | Complete owner voice tests, evaluate a dedicated keyword detector and collect higher-coverage labelled workload data before revisiting model activation. |

For supporting evidence and numbers, see the [case study](CASE_STUDY.md), [model report](ML_MODEL_REPORT.md) and [performance report](PERFORMANCE_REPORT.md).


## Internal preview engineering questions

**Why a Windows host if React already worked?** WinForms supplies the tray, global shortcut, isolated WebView2 origin and a separate foreground companion. The dashboard remains browser-compatible, with native privilege confined to explicit bridge messages.

**What could a slow-machine question use?** The diagnostic service checks freshness and a bounded history, then attaches observed resource values and process evidence. Local tool routing works offline. Optional ADK tool calling has mocked tests and no assumed live Gemini authorization.

**How did you separate model quality and coverage?** Rolling features use trailing timestamps. Time partitions and gap boundaries limit leakage. Median/MAD provides robust deviations and Isolation Forest ranks samples by isolation. Forecasts compare persistence, rolling mean, smoothing and lagged or storage trends against actual future values. Drift, sparse coverage and unavailable ground truth prevent operational promotion.

**How do gateway failover and quota protection interact?** Candidate routes require scoped client authorization and consent. Limits, persisted holds and billing policy gate dispatch. A quota hold can block another credential sharing the quota scope. Redacted activity is separate from accounting state.

**What is the UI Automation boundary?** Read-only inspection and local OCR produce observations. Input is confined to a dedicated Workbench. The deterministic engine checks session, exact target, command allowlist and result. Model text, OCR and stored notes cannot authorize actions.

**How does emergency stop work?** It invalidates Live eligibility and disarms the Action Engine before waiting for concurrent cleanup. The orb can issue stop on loopback. Physical shortcut acceptance remains a separate Windows test.

**How did you approach rollback and performance?** Protect a consistent SQLite backup and prove migration in isolation. Verify the actual previous runtime before an owner restart. Compare per-process CPU, RSS and telemetry intervals over declared windows, while keeping sustained and short fixture observations distinct.


## Internal preview questions

**Why a Windows host?** WinForms supplies the tray, global shortcut and floating companion. WebView2 hosts React. The bridge has a narrowly defined message surface.

**How does the assistant ground a slow-machine diagnosis?** Fresh telemetry, bounded history and process snapshots feed deterministic tools. The optional ADK integration uses the same read-only tool boundary. Live hosted inference is unverified.

**How do you evaluate models and drift?** Trailing timestamp windows and chronological splits limit future leakage. Median/MAD measures robust deviations and Isolation Forest ranks isolation scores. Walk-forward CPU/RAM/storage comparisons use persistence and candidate methods against actual held-out values. Drift and threshold crossings describe unlabelled distributions. Coverage and calibration gates keep operations disabled.

**How do DPAPI and failover interact?** Current-user DPAPI protects ciphertext. Revocable clients must satisfy consent, quota and billing policy before dispatch. Changing credentials or deleting activity cannot clear a persistent quota hold.

**How do OCR and UI Automation become actions?** OCR and read-only UI Automation supply untrusted observations. The owner grants a fixed Workbench scope and approves reviewable steps. Target identity and observed outcomes gate later execution. Emergency stop revokes Live before awaiting cleanup.

**Why hold owner activation?** An online backup and migration clone prove schema compatibility for the new build. A verified previous runtime must also start on compatible data before restart is safe. Measure startup, CPU, RSS and sampling gaps separately for each test condition.
