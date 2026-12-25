# TRION AI engineering case study

### 1. Executive summary
A self-directed Windows MVP integrates real workstation measurements, explainable diagnostics, local assistance and owner-authorized follow-up workflows.

### 2. Problem statement
Task Manager reports current utilization. An owner investigating a recurring slowdown also needs time context, evidence quality and a record of previous actions.

### 3. Product requirements
Collect on a regular cadence, survive gaps, explain findings, keep evidence on-device and make sensitive actions explicitly reversible before dispatch.

### 4. System architecture
The collector, SQLite, FastAPI, React and owner-facing controls have independently testable boundaries. [Architecture diagrams](ARCHITECTURE.md)

### 5. Technology selection
psutil exposes Windows device measurements in Python. FastAPI and TypeScript make the data contract explicit. SQLite transactions and FTS5 or keyword search served local history and notes without another datastore.

### 6. Real-world Windows integration
Aggregate network deltas use monotonic elapsed time. Process measurements account for access denied, process churn and one-core CPU normalization. The collector uses a Windows byte-range lock.

### 7. Telemetry collection challenges
A short polling loop and slower process scans have different cost profiles. Separating the cadences reduced redundant enumeration. Freshness indicators expose delayed inputs.

### 8. Dataset quality and feature engineering
UTC timestamps, null preservation, gap resets and chronological splits prevent misleading continuity and rolling-feature leakage. The report separates completeness from time coverage.

### 9. Statistical and ML experimentation
Median/MAD supplied transparent baselines. Isolation Forest tested nonlinear isolation. Forecast candidates competed against persistence on chronological holdouts. Sparse, drifting, unlabelled telemetry kept operational activation disabled. [ML model report](ML_MODEL_REPORT.md)

### 10. Diagnostic intelligence
Rules use observed conditions and bounded historical context. Each report describes supporting evidence, plausible alternatives and evidence gaps before suggesting manual actions.

### 11. Agentic AI architecture
Six typed, read-only tools form the local assistant surface. ADK/Gemini orchestration is optional and mock-verified. Deterministic evidence compilation works offline and owns the rendered conclusions.

### 12. Digital memory
Owner-approved reports capture historical evidence and provenance at save time. Retrieval labels historical facts and owner-reported notes separately from current measurements.

### 13. Feedback adaptation
Comparable outcomes can reorder relevant recommendations after a minimum evidence requirement. Human usefulness labels stay separate from confirmed anomalies and automated retraining.

### 14. Voice subsystem
Windows System.Speech provided a local English push-to-talk path. Transcript review is necessary. Physical capture and audible playback are still owner acceptance items.

### 15. Authorized Windows actions
Fixed targets, desktop-session checks, expiring owner leases and one-time confirmation protect actions. Power operations use a cancellable TRION timer and a non-forced Windows request. Calculator was live-verified.

### 16. Security and privacy
Loopback, origin checks, owner keys, request limits and a read-only model registry constrain untrusted inputs. Private history and generated candidates stay excluded from Git.

### 17. Performance optimization
SVG/CSS supplied the visual core, with reduced-motion support and route-specific polling. The ten-minute idle HUD used 7.86% of one Edge logical core and 0.52% of host CPU for the backend.

### 18. Testing strategy
Backend tests use disposable databases and mocked executors. Edge tests combine deterministic fixtures with direct Windows integration. Release checks verify file and data preservation independently.

### 19. Failed experiments and engineering decisions
The exact Hey Trion grammar accepted 2 of 6 exact synthetic clips and falsely matched 10 of 168 alternatives at the strictest evaluated setting. The release keeps an explicit push-to-talk fallback and withheld hands-free claims.

### 20. Final outcomes
The MVP integrates a verified local workflow from capture, through evidence-backed diagnosis, to optional owner-authorized follow-up. [Release notes](RELEASE_NOTES.md)

### 21. Known limitations
No anomaly ground truth, sparse temporal coverage, limited forecast calibration, unverified physical voice, and live Gemini disabled.

### 22. Future development
Prioritize physical acceptance, a dedicated wake detector, representative labelled telemetry and prospective model evaluation. Career Intelligence and Android TRION Shield are distinct later phases.


## 23. From MVP to internal preview

The next user problem was keeping diagnostics available while working in other applications. WinForms hosts the existing React dashboard in WebView2 and a separate native orb maintains an authorized Live lease. Hiding the dashboard releases its screen and Workbench grants. This preserves useful text interaction while respecting the picker and input scope tied to the dashboard.

A local compatibility gateway provides coding tools with a bounded API without handing them provider keys. Windows DPAPI protects credential ciphertext. TRION issues revocable client tokens, persists quota holds across activity cleanup and credential changes, and surfaces sanitized request accounting. Installed OpenCode exercises the integration against a disposable mock route.

The release process separates a fresh portable install from owner activation. SQLite online backup and a disposable schema migration answered the data question, while exact prior backend provenance remained unavailable. Keeping the owner instance active avoids a migration without a verified rollback runtime. The next field work is physical listening/playback, stop shortcut and lifecycle acceptance with the owner. [Architecture](PREVIEW_ARCHITECTURE.md) Â· [Release readiness](RELEASE_READINESS.md)


## 23. From MVP to internal preview

The owner wanted diagnostics available while working outside the browser. WinForms hosts the React dashboard in WebView2. A native orb maintains the authorized Live text lease when the dashboard and its capture track are suspended. The handoff revokes screen and Workbench permissions and returns the owner to the dashboard for fresh consent.

A local gateway supports coding tools while keeping provider keys in a current-user DPAPI Vault. Revocable tokens, bounded route policy and persisted quota holds constrain dispatch. A mock-backed OpenCode demo allows repeatable testing without exposing owner credentials or private context.

SQLite online backup and a schema 3 to 7 rehearsal proved the migration on isolated data. Exact prior backend provenance remained unavailable, so the owner stayed on the running build. This separates a working fresh preview package from the risk of upgrading an existing deployment without verified rollback. The next field work is physical audio, emergency stop and lifecycle acceptance. [Architecture](PREVIEW_ARCHITECTURE.md) · [Release readiness](RELEASE_READINESS.md)
