# Requirements and acceptance criteria

| ID | Requirement | Acceptance criterion |
|---|---|---|
| R1 | Collect CPU, RAM, disk, network and selected process metrics | Real device snapshot with UTC time, units, missing fields marked; no privileged access required |
| R2 | Record historical data | Persist samples, restart without loss, query bounded windows, enforce retention |
| R3 | Display dashboard | Live values, historical plots, last sample timestamp, loading/error/stale states |
| R4 | Personalized anomaly detection | Train on device history, save model metadata, score new observations; insufficient history state; compare against threshold baseline |
| R5 | Resource forecast | Estimate disk trend/time to configured capacity threshold only with adequate history and positive supported trend; show assumptions and error |
| R6 | Evidence-grounded diagnostics | Retrieve metrics and process evidence through allowlisted read-only tools; distinguish facts, hypotheses and missing data |
| R7 | Incident and solution memory | Create/deduplicate incidents, record evidence, recommendations, user feedback and before/after measures |
| R8 | Application impact analysis | Compare matched windows around a user-marked installation/update or observed change; explicitly avoid causal claims |
| R9 | Privacy | No raw logs or identifiers sent externally without informed opt-in; local-only default; redaction and retention tests |
| R10 | Portfolio delivery | Reproducible run instructions, tests, architecture, demo and honest ML evaluation report |

## Non-functional
Use bounded sampling and queries; start with 5-second host sampling, slower process sampling as needed, and configurable retention (proposed 14 days). Measure collector overhead rather than claiming a target achieved. No admin requirement. Local server binds loopback only by default. UI must not pretend disconnected data is live. Graceful shutdown and restart. Provide clear errors and setup guidance. Accessibility: keyboard navigation, chart labels, non-color-only statuses.

## Out of scope
Automatic cleanup, process killing, service restart, arbitrary shell execution, registry changes, remote fleet controls, voice, predictive hardware failure claims and production-grade enterprise deployment. Optional event logs may be deferred if permissions or schedule block them.

## MVP release acceptance

The local source release requires reproducible setup, passing regression and live-read verification, preserved local data, public-safe documentation assets and accurate readiness labels. Physical voice, powered desktop operations and live Gemini are separate optional acceptance tracks. A local MVP tag is evidence of the verified software scope. Publication requires a separate owner decision. [Release readiness](RELEASE_READINESS.md)

## Native preview acceptance

A standalone window hosts every existing production UI route and offers truthful startup readiness, tray controls, an explicit sign-in preference and independently authorized voice/actions. Browser mode remains supported. Reuse requires verified backend identity and use of the same database. Actual login startup and physical voice checks remain owner acceptance boundaries. No operational ML gate changes during the desktop work.
