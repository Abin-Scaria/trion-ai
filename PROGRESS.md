# Development progress

## 2026-12-07 · Phase 1 verified

- Implemented real Windows CPU, memory, system-volume, aggregate network and selected process sampling. The collector marks warmup and unavailable readings explicitly. Network rates use monotonic elapsed time, and process CPU deltas match PID and creation time.
- Implemented SQLite persistence under approved decision D07. Sampling defaults to five seconds and retention to 14 days. Retention runs at startup and after each successful sample. Only the latest process list is kept. A per-database Windows lock prevents two collectors from sampling into the same database.
- Added loopback-only FastAPI endpoints for health, latest metrics, bounded history and top processes. [README.md](README.md) documents launch, configuration, queries and manual purge.

## Verification

- Confirmed normal unelevated shell execution and workspace read, write and delete. Reused Python 3.12.10 and the six installed dependencies. `python -m pip check` and `python -m compileall -q agent backend tests` passed.
- `python -m pytest -q -p no:cacheprovider` passed all six tests. Coverage includes unavailable sensors, access-denied process data, rate resets, PID reuse, retention across restart, worker recovery, the single-collector lock, stale samples and API limits. Starlette emitted one deprecation warning for using the approved HTTPX package with its test client.
- A real Windows run verified all four endpoints over loopback HTTP. Three samples arrived at intervals of 5.009 and 5.008 seconds. Collector wall time across those samples had a 464.2 ms median and 467.0 ms maximum. Restart recovered all three and recorded a fourth. Both runs shut down cleanly, and the temporary database was removed. These measurements cover a brief run on this host.
- The owner manually verified the running Windows backend. `GET /health` reported valid service and sampling state, and `GET /api/v1/metrics/latest`, `GET /api/v1/metrics/history` and `GET /api/v1/processes/top` returned valid real device telemetry.
- The checkpoint checks reran all six tests successfully with the same Starlette deprecation warning. Git exclusions were verified for the live SQLite database and lock, SQLite sidecar paths, the virtual environment, caches, local environment files, logs and model artifacts.
- An initial smoke command and pytest's optional cache created private temporary directories that were inaccessible inside the unelevated sandbox. Verification passed with inherited workspace ACLs and the optional pytest cache disabled. The two initial directories were removed through the escalation tool.

## Git and phase boundary

The working tree is owned by the current Windows account, and `.git` is owned by the previous sandbox account. Git 2.53.0 rejects the repository by default. This command clears inherited trust entries for the invocation and trusts only this workspace:

```powershell
git -c safe.directory= -c ("safe.directory=" + (Get-Location).Path) status --short
```

It verified the existing `main` branch. Global Git settings and ownership were left untouched.

## Remaining limitations

Representative history and sustained collector overhead are still unverified. Disk sampling covers the Windows system volume, and SQLite retains only the latest process list. Keep custom database paths under the ignored `data/` directory to protect the database and its sidecars. Dashboard, ML and AI diagnostics remain gated by later phase approval.

## 2026-12-08 · Day 2 dashboard

- Implemented Overview, Performance and Processes with the approved Obsidian Orange design system, locally bundled fonts, responsive navigation and text status indicators. Intelligence, Predictions, AI Assistant, System Memory and Settings show upcoming-feature notices.
- The React frontend uses a shared five-second polling loop, bounded Fetch calls through a loopback Vite proxy, and modular API types, hooks, route layout and components. The charts order samples by UTC time and show null gaps and truncation. Current cards and process rows distinguish warm-up, stale, unavailable and cached data.
- Inspected the generated FastAPI OpenAPI schema and verified all four endpoints over HTTP with the real Windows collector and existing SQLite database. Reused the backend and persisted data from Phase 1. The Day 1 checkpoint is `156a408`.

### Day 2 verification

- TypeScript checks and the production Vite build passed on Node 24.14.0 and npm 11.9.0.
- All seven Playwright tests passed in Microsoft Edge, including a live test through Vite’s same-origin proxy. Controlled tests covered loading, empty, unavailable and recovered connections, cached and stale data, warm-up and partial process data, bounded UTC history, chart keyboard operation and units, poll cancellation and desktop/mobile keyboard navigation.
- All six backend tests passed. Starlette emitted the existing HTTPX test-client deprecation warning.
- Git exclusions covered local SQLite files and sidecars, environment files, sample credential paths, dependencies, builds and test artifacts.
- Launch and test commands are in [README.md](README.md).

### Day 2 limitations

The dashboard queries recent 15-, 30- and 60-minute windows with a 1,000-row cap. Network readings are aggregate, storage covers the Windows system volume, and historical process rows are unavailable. Sustained collector overhead and representative telemetry coverage remain unverified. Day 3 work requires owner approval.

## 2026-12-09 · Day 3 data intelligence

- Added a bounded SQLite analysis engine, two loopback endpoints and the functional Intelligence page. The report covers dataset size and duration, coverage, gaps, acquisition order, feature quality and descriptive statistics. Readiness criteria are configurable. The separate collector endpoint exposes rolling measurements since startup. [README.md](README.md)
- Reused Python 3.12.10, psutil 7.2.2, FastAPI 0.165.2 and the existing frontend dependencies. The analysis uses the standard library. Pandas and NumPy were unnecessary for this scope.

### Verified findings

- At 12:57 UTC, the 14-day report included **2,085 recorded samples**, **2,071 complete host samples (99.33%)**, 14 incomplete samples, zero invalid samples and zero duplicate or invalid timestamps. The observation spanned **43.84 h**, with **2.90 h estimated monitored time** and **6.60% coverage** versus 31,567 expected samples.
- There were **52 sampling gaps** above 7.5 seconds. The longest was **17.50 h**. The historical interval median was 5.013 s and P95 was 5.033 s. Three CPU measurements and 14 per network direction were missing. RAM and storage measurements were complete. There were 813 samples with partial process flags.
- Readiness was **Preliminary analysis available**. Complete sample count, estimated monitored duration and coverage were below the baseline defaults. CPU thresholds inferred 165 low-CPU and 704 higher-CPU observations. Workloads were unlabeled.
- In a **175.7 s / 36-sample** Windows run during dashboard verification, collector wall time was **1,828.0 ms median**, **2,445.7 ms P95** and **3,469.0 ms max**. Backend CPU averaged **37.6% of one logical core** and the latest resident memory snapshot was **56.9 MiB**. Runtime interval median was 5.000 s and P95 was 5.706 s. This was a short verification run that included API requests and browser tests. Longer-run performance and the sources of backend CPU use remain unmeasured.

### Verification

- All **13 backend tests** passed, including the six existing tests. Starlette emitted its existing HTTPX test-client deprecation warning. `pip check` passed.
- All **10 Microsoft Edge tests** passed with the live tests enabled, with zero skips. TypeScript checking and the production build passed.
- Verified all six API endpoints directly and through the loopback Vite proxy. The collector resumed against the existing database, and all 1,964 rows captured before the restart matched their original checksum.
- The database schema carries forward. Historical process rows and the causes of collection gaps remain unavailable. Maximum-size report latency and long-run memory and CPU behavior remain unverified. Day 4 remains subject to approval.

## 2026-12-09 · Day 4 feature engineering and collector optimization

Added optional owner workload sessions, an additive SQLite collector-run ledger, separate session coverage, causal feature generation, chronological splits, and an explicit local JSONL export. Intelligence now displays that preparation report, workload actions and collector stage timings. The existing 80% overall coverage rule and the model-training boundary carry forward.

### Windows profiling

The paired captures lasted **95.36 s before** and **95.20 s after** on the same 12-logical-CPU Windows host. Each used 19 rounds of the four dashboard GETs at five-second spacing and four Data Intelligence report requests. The desktop workload outside these requests was uncontrolled. The process CPU counters include the profiling request driver and API handling. The dataset and cache timing differed slightly across runs.

| Measurement | Before | After |
|---|---:|---:|
| Host CPU stage median | 0.45 ms | 0.93 ms |
| Memory stage median | 0.17 ms | 0.28 ms |
| Disk stage median | 0.13 ms | 0.31 ms |
| Network stage median | 7.88 ms | 10.83 ms |
| Process enumeration median per scan | 1,041 ms | 1,945 ms |
| Process scans / cumulative wall time | 20 / 22.62 s | 7 / 13.41 s |
| SQLite write median | 7.84 ms | 11.73 ms |
| Intelligence HTTP median (four requests) | 20.80 ms | 106.05 ms |
| Backend CPU, one logical core / entire host | 23.10% / 1.93% | 16.95% / 1.41% |
| Resident memory snapshot | 60.7 MiB | 61.8 MiB |

Process scans now run about every 15 seconds and host samples remain on a five-second target. A short follow-up with the final high-resolution timing code measured an 11-sample host-start interval median of 5.009 s and collector execution median of 14.57 ms across mixed host-only and full-scan ticks. Long-run behavior, foreground load sensitivity and performance at maximum report size remain unverified. Individual process scans and the intelligence requests took longer in the second paired capture.

### Readiness and verification

- The verification snapshot contained **2,298 samples**, **2,280 complete** (99.22%), **44.16 h** elapsed, **3.19 h** estimated monitored and **7.23%** overall coverage. Recorded runs covered **31/31** expected samples during the brief ledger window, with 2,267 observations outside documented runs. The snapshot had 55 gaps with unknown boundaries. Overall readiness remained **Preliminary analysis available**.
- The report computed **105** available feature columns. The 14-day time split had **1,934 train**, **0 validation** and **364 test** rows, so dataset preparation remained preliminary. The local one-day export contained 444 rows with schema and split metadata. There were no owner labels in the live database. Workload writes were exercised in isolated API and browser fixtures.
- All **20 backend tests** and **12 Edge browser tests** passed with no skips. The existing Starlette HTTPX deprecation warning remained. TypeScript and the production build passed. All eight read endpoints were verified directly and through Vite.
- SQLite upgraded to schema version 1. All **2,188** pre-Day 4 sample rows matched their original checksum. The backend and Vite remained running on loopback. Day 5 requires owner approval.

## 2026-12-09 · Day 5 personalized statistical intelligence

- Added explicit candidate creation, versioned local JSON storage, train-only screening of the 105 feature columns, robust profiles, separate offline evaluation and latest-reading comparisons. The Intelligence page shows selection decisions, profile statistics, evidence and evaluation blockers. Live scoring and alerts remain disabled. Reused existing dependencies.
- The old validation cut fell entirely between the last observation on December 8 at 19:15 UTC and the next observation on December 9 at 12:45 UTC. Chronological observation-count cuts restored validation without shuffling. Owner-labelled sessions are held together and rolling features reset at split boundaries.

### Actual candidate results

- The local two-day build used **2,649** recorded samples, **2,629** complete, over **44.65 h** elapsed and **3.68 h** estimated monitored. Overall coverage was **8.24%**. The documented-run cohort had **382/382** observations and **2,267** samples were outside those recorded runs. Overall readiness remained **Preliminary analysis available**.
- One general candidate used **1,844 training rows** and **nine selected features**. The selected columns were CPU, RAM and disk utilization, raw RX and TX rates, CPU rolling median and MAD, and RX/TX rolling medians. Training-only correlation excluded the RAM rolling median. There were no owner-labelled workload sessions, so no workload-specific profiles were built.
- Validation had **423 rows** and test **382**, of which **402** and **370**, respectively, had all selected scores. At the fixed 3.5 threshold the general candidate crossed on **336/402 validation rows (83.6%)** and **370/370 test rows (100%)**. The per-row maximum absolute score had validation median/P95 **14.97/1,591.48** and test **349.01/1,969.64**. Raw download throughput produced both partitions' strongest examples. The data has no ground-truth anomaly labels. These descriptive results and the coverage shortfall leave formal evaluation readiness pending and operational scoring disabled.

### Verification

- All **25 backend tests** and **14 Microsoft Edge tests** passed with zero skips. The backend emitted the existing Starlette deprecation warning. `pip check`, TypeScript and the production build passed.
- Created one candidate explicitly through the loopback proxy and verified all **11 read endpoints** directly and through Vite. The latest readings returned empty live score fields. All **2,536** pre-Day 5 historical rows matched their checksum. The database schema and collector cadence carry forward.
- Sustained collector overhead and long-run baseline quality remain unverified. Day 6 requires owner approval.

## 2026-12-09 · Day 6 Isolation Forest

Implemented explicit local candidate training, authenticated versioned Joblib storage, chronological evaluation and the Isolation Forest dashboard section. The subprocess uses the existing virtual environment with scikit-learn 1.9.1, Joblib 1.6.0 and NumPy 2.5.5. Collector cadence and existing endpoints carry forward.

### Statistical baseline investigation

The original Day 5 candidate replay reproduced 402 scoreable validation rows with 336 crossings and 370 scoreable test rows with 370 crossings. Median download rates moved from **1.05 kB/s** in train to **9.42 kB/s** in validation and **395.92 kB/s** in test. The training download MAD was **0.98 kB/s**, while P95 was **221.57 kB/s**, showing a long upper tail around a much lower centre. No selected training feature met the near-zero MAD rule.

Raw download crossed on **246/402** validation and **368/370** test rows. Its 60-second median crossed on **287/402** and **370/370**, respectively. **282** validation rows and **370** test rows crossed on several features. The training-only RAM median/level correlation was **0.9963**, so the rolling RAM copy was excluded. The raw download feature was unavailable on **10 train**, **6 validation** and **4 test** rows. All selected measurements were present on **1,774/1,844**, **402/423** and **370/382** rows, respectively. Owner-labelled workloads were unavailable. These findings describe distribution shift, skew and repeated crossings across related features. Ground-truth anomaly labels were unavailable.

### Experimental candidate results

- The run used **3,508 recorded samples**, **3,487 complete**, **4.87 h** estimated monitored and **10.61%** overall coverage. The fresh documented-run cohort had **859/923** observations (93.07%). Overall readiness remains preliminary.
- Fit one general candidate on **1,774** complete training rows, selecting **nine** features. Defaults were seed **42**, **100** estimators, **256** maximum samples per tree and automatic contamination. The recorded Isolation Forest threshold was **0.5** in the higher-is-more-unusual convention. No owner-labelled workload profiles were trained.
- Fresh partitions started after Day 5's recorded **13:46:24 UTC** cutoff. Validation compared both preprocessing arms on the same **427** observations. Identity crossed **195** times and the fixed primary log1p arm crossed **336** times, with Spearman score rank correlation **0.901**. The test partition used the fixed primary model. The saved cutoff accounts for the observations examined by this run.

| Fresh paired results | Validation | Test |
|---|---:|---:|
| Jointly scoreable / partition rows | 427 / 429 | 421 / 430 |
| Isolation Forest crossings | 336 / 427 (78.7%) | 360 / 421 (85.5%) |
| Median/MAD crossings | 215 / 427 (50.4%) | 60 / 421 (14.3%) |
| Both / neither crossed | 205 / 81 | 57 / 58 |
| Forest only / statistical only | 131 / 10 | 303 / 3 |
| Forest score median / P95 | 0.539 / 0.642 | 0.525 / 0.582 |
| Statistical max absolute score median / P95 | 3.71 / 5,905.00 | 2.15 / 12.28 |
| Forest score batch time / average per row | 15.26 ms / 35.74 µs | 13.35 ms / 31.71 µs |

Fresh download median/P95 were **3.52/6,860.79 kB/s** in validation and **1.28/15.86 kB/s** in test. These cohorts show substantial distribution differences. The scores do not establish anomaly accuracy or favour a model for deployment. Training took **3.95 s** over the loopback API. Formal readiness and operational activation remain pending because overall coverage, complete sample count and monitored duration are below the existing requirements. Long-run collector overhead and production detection accuracy remain unverified.

### Verification

- All **30 backend tests** and **16 Edge tests** passed with zero skips. Coverage includes reproducibility, schema validation, fresh partitioning, trusted loading, version preservation and readiness enforcement. The existing Starlette deprecation warning remained. `pip check`, TypeScript and the production build passed.
- Verified **15 read endpoints** directly and through Vite, trained once through the explicit loopback action, and verified the authenticated local Joblib round-trip. All **3,369** pre-Day 6 SQLite rows and the original Day 5 JSON artifact matched their original checksums. Live operational score fields remained null. Day 7 requires owner approval.

## 2026-12-09 · Day 7 predictive intelligence

Added observed UTC resource series and explicit forecast builds in a separate local worker. The Predictions page shows candidate horizons, persistence comparisons, available evidence and per-horizon readiness. The JSON artifact preserves its configuration, training and evaluation windows, counts, error metrics, checksum and limitations. Existing dependencies were sufficient.

### Live candidate and evaluation

- The build used **3,771 recorded samples**, **3,749 complete**, over **46.32 h** elapsed and **5.24 h** estimated monitored. Overall coverage was **11.31%**. The new validation, calibration and test periods start after the Day 6 recorded evaluation cutoff at **15:03:26 UTC**.
- At one minute, validation had **13** paired forecasts per resource. The validation preference was lagged linear for CPU and exponential smoothing for RAM. The current segment lacked enough buckets for those methods at the snapshot origin, so the preliminary point forecasts used persistence.

| Fresh one-minute test | Pairs | Persistence MAE / RMSE / median absolute error | Validation-preferred method MAE / RMSE / median absolute error |
|---|---:|---:|---:|
| CPU | 10 | 4.138 / 6.064 / 2.000 pp | 4.738 / 5.480 / 3.601 pp |
| RAM | 10 | 0.532 / 0.672 / 0.358 pp | 0.729 / 0.764 / 0.674 pp |

- The five-minute comparison had **5 validation** and **2 test** pairs for each resource, with persistence retained. The 15-minute and 6-/24-hour storage horizons had **zero** fresh evaluation pairs. One-minute calibration had only **8 residuals** per resource, so empirical prediction intervals and their coverage were unavailable. No resource/horizon reached formal review readiness.
- The system volume measured **252.98 GiB used**, **72.97 GiB available** and **325.95 GiB capacity**. Three comparable hourly observations over two hours indicated an increase. Long-window trend support and 24-hour test evidence were insufficient, so neither the 90% threshold date nor an exhaustion date was issued. Long-run storage rates and sustained collector overhead remain unverified.

### Verification

- Built one local candidate through Vite in **2.31 s** and verified the checksummed JSON round-trip. All **20 read endpoints** responded directly and through Vite. Both services stayed on loopback. Operational anomaly scoring and predictive alerts remain disabled.
- All **37 backend tests** and **18 Microsoft Edge tests** passed with zero skips. TypeScript checking, the production build and `pip check` passed. The existing Starlette deprecation warning remained.
- All **3,621** pre-Day 7 SQLite rows matched their original checksum. The existing Median/MAD and Isolation Forest artifacts and their indexes matched their original hashes. Day 8 requires owner approval.

## 2026-12-10 · Day 8 ML evaluation and intelligence integration

Added a local, checksummed evaluation ledger and an explicit offline replay command. Six read-only endpoints expose unified evidence, drift, paired model results, forecast evaluation, readiness, and profiling. Intelligence and Predictions display these results with source identifiers, observation counts, and readiness blockers. Existing dependencies were sufficient.

- Live verification found **4,246 samples**, **4,220 complete**, **9.22% overall coverage**, and **zero owner-labelled sessions**. The historical prefix of **4,011 rows** and all **seven** previous model files and indexes matched their original SHA-256 checksums. SQLite passed its integrity check.
- Compared **1,774 training rows** (156 time blocks) with **141 recent rows** (12 blocks). The descriptive review bands were exceeded for storage utilization (median **74.81% → 77.12%**), receive rate (**814 → 3,244 B/s**), and its 60-second rolling median (**959 → 2,838 B/s**). CPU, RAM, and upload medians moved from **19.83% → 21.28%**, **69.70% → 75.93%**, and **977 → 1,845 B/s** respectively and stayed below the bands. Temporal dependence and absent owner labels limit interpretation.
- On **295 jointly scoreable fresh rows** out of **310**, Isolation Forest crossed its frozen threshold on **280 (94.9%)** and Median/MAD on **116 (39.3%)**. They agreed on **117 (39.7%)** and disagreed on **178**. The median/P95 scores were **0.530/0.620** and **2.55/125.96** respectively on their own score scales. Batch inference took **8.36 ms** and **0.29 ms** respectively. Neither anomaly accuracy nor a preferred operational model can be established from this unlabelled comparison.
- One-minute forecasts had **13 calibration** and **23 test** pairs per resource. Five-minute forecasts had **4 calibration** and **11 test** pairs. The 15-minute and 6-/24-hour storage horizons had zero fresh pairs. No horizon had enough residuals for an empirical interval and its coverage check. CPU lagged regression reduced 5-minute MAE from **17.62** to **15.21 pp**, while RAM exponential smoothing reduced it from **6.63** to **5.21 pp** on this small cohort. The saved candidates and readiness thresholds remain unchanged.

| Frozen persistence walk-forward test | Pairs | MAE / RMSE / median absolute error (pp) |
|---|---:|---:|
| CPU · 1 minute | 23 | 8.71 / 11.92 / 6.35 |
| RAM · 1 minute | 23 | 1.49 / 2.16 / 1.03 |
| CPU · 5 minutes | 11 | 17.62 / 22.15 / 14.50 |
| RAM · 5 minutes | 11 | 6.63 / 7.20 / 7.23 |

A **300-second** Windows profile completed **60 dashboard polling rounds** with zero request failures. The backend averaged **7.27% of one logical core** or **0.61% of 12-core logical capacity**, with **58.63 MiB** median and **60.11 MiB** peak resident memory. Median/P95 latency was **28/545 ms** for latest metrics, **36/847 ms** for history, and **44/143 ms** for data quality. Rolling collector medians were **12.52 ms** for collection, **1.22 s** for process scans, and **5.014 s** between host samples. The 60-entry process scan window includes scans from before the five-minute profile. Ambient workload was uncontrolled and longer-run efficiency remains unverified.

All **42 backend tests** and **20 Edge tests** passed with zero skips. TypeScript, the production build, and dependency validation passed. All **26 read endpoints** responded directly on loopback and through Vite. Starlette emitted its existing TestClient deprecation warning and the sandbox denied pytest cache writes during one run. Formal readiness remains pending and operational anomaly scoring, predictions, and alerts remain disabled. Day 9 requires owner approval.

## 2026-12-10 · Day 9 evidence-driven diagnostics

Added an eight-scope Diagnostics section to Intelligence, five bounded read-only routes, and typed Python tools for status, resource history, process snapshots, reports, recommendations, and model readiness. Threshold rules separate spot readings from sustained pressure and growth. Contributors carry evidence strength, competing explanations, and limitations. Recommendations require manual action. Experimental model references are present only as research context.

- At **09:22:20 UTC** the report showed **21.9% CPU**, **71.0% RAM**, and **74.3 GiB free** on the system volume. No current resource-pressure threshold was crossed and the sustained CPU rule did not trigger. Memory and storage trends and the network comparison remained unassessed because the required continuous windows did not fit within the active collector run after restart. The rolling collector P95 was **958 ms** against the **5,000 ms** interval. No long-run performance conclusion is drawn.
- That snapshot showed **4,467 recorded samples**, **4,440 complete**, **9.66% overall coverage**, about **6.20 monitored hours**, and no owner-labelled sessions. Reported host observations matched the timestamped SQLite values in the live check. SQLite passed its integrity check and SHA-256 matched **4,327 pre-Day 9 rows** and **ten existing model, evaluation, and performance artifacts**.
- Verified all **31 read routes** directly and through Vite, including every diagnostic resource scope and the structured rejection of unsupported scopes. Operational anomaly scoring, predictions and alerts remained disabled. Historical process and per-process network evidence are unavailable, so process attribution is limited to the latest aligned snapshot.
- All **50 backend tests** and **22 Microsoft Edge tests** passed with zero skips on the final runs. TypeScript checking, dependency validation, and the production build passed. Starlette emitted its existing TestClient deprecation warning. Both services remained available on loopback.

Day 10 remains scheduled for the accessible Obsidian HUD and text-based tool integration. Provider use requires separate authorization and privacy review. Voice, wake-word detection, and authorized actions stay scheduled for Day 13.

## 2026-12-10 · Day 10 agentic AI and Obsidian HUD

The AI Assistant now uses the Day 9 tools through a bounded, read-only registry. The default deterministic assistant provides local evidence-linked replies. The optional ADK 2.16.0 and Gemini SDK 3.9.0 adapter resolved on Python 3.12.10. A mocked Gemini call exercised the installed ADK runner and a real local tool. The reply used local measurements and discarded invented provider prose. No credentials or enable flag were configured, so no live Gemini request was made. Web research remains disabled.

- All six tools completed against actual Windows data directly and through Vite. The storage response reported **74.3 GiB available** and supplied its evidence reference. Across the six proxy requests, local tool durations ranged from **1.3 to 16.6 ms** and submit-to-observed-completion ranged from **35 to 65 ms**. These are individual loopback smoke timings.
- SQLite integrity passed. SHA-256 matched **4,576 pre-Day 10 samples** and **ten existing artifacts**. At verification the dataset contained **4,817 samples**, **4,789 complete**, **10.33% overall coverage**, and zero owner-labelled sessions. Operational anomaly scoring, predictions, and alerts remained disabled.
- Inspected the HUD in desktop Edge at 1440 pixels and at a 390-pixel viewport. Verified reduced motion, active route, conversation, real activity, and honest voice and provider states. The desktop screenshot is saved locally at `data/day10-ai-core.png` and the mobile screenshot at `data/day10-ai-core-mobile.png`. Opened the Assistant in the owner's default browser.

| Short Windows idle profile | Overview | Final HUD |
|---|---:|---:|
| Duration | 20.10 s | 20.12 s |
| Edge CPU, one logical core equivalent | 5.0% | 11.0% |
| Backend CPU, one logical core equivalent | 5.9% | 11.5% |
| Backend CPU, total host normalized | 0.49% | 0.96% |
| Backend resident memory, final snapshot | 70.5 MiB | 68.8 MiB |
| Renderer JS heap, final snapshot | 19.9 MiB | 11.1 MiB |
| Renderer task time | 418 ms | 85 ms |

The initial HUD profile measured **49.0%** Edge CPU for about 20 seconds. Independent composited SVG layers and a slower stepped idle rotation reduced the result in the repeat run. Each final window used a fresh idle headless Edge page with four normal telemetry polls. Ambient Windows task load was uncontrolled. The samples do not establish steady-state usage, GPU cost, or the causal contribution of the HUD to backend CPU. The saved local results are in `data/day10-hud-profile.json`.

All **57 backend tests** and **25 Edge tests** passed with zero skips. TypeScript, the production build, and dependency validation passed. All **35 read routes** responded directly and through Vite. The assistant message, clear, and cancellation routes were also exercised. Live Gemini is the unavailable integration check.

Day 11 is reserved for owner-controlled local diagnostic memory. No conversation content was added to persistent storage during Day 10.

## 2026-12-10 · Day 11 owner-controlled System Memory

Applied additive SQLite schema version 2. System Memory supports explicit diagnostic and incident saves, immutable historical snapshots, owner notes and status, recommendation attempts and outcomes, selected local export, and owner-selected response detail. It uses built-in FTS5 on the live installation and a parameterized keyword fallback. The default retention is 90 days from creation. Owner-key authorization gates reads and writes, and memory retrieval remains local even when Gemini is requested.

- Live SQLite passed its integrity check. Checksums matched **4,953 pre-Day 11 telemetry rows** and **ten existing model, evaluation, and performance artifacts**. The live dataset snapshot had **5,198 samples**, **5,169 complete**, and **11.06% coverage**.
- The owner archive held **zero saved records, zero incidents, and zero payload bytes**. Live retrieval returned no historical matches. No fixture incidents were inserted in the live database. Persistence across an application restart, outcome edits, ranking, deletion, and retention were exercised against disposable SQLite databases. Both services remained on loopback.
- Verified **39 read routes** directly and through Vite, including the expected missing-record response. Unauthorized and cross-origin reads were rejected, as were nonexistent source report IDs and incorrect clear confirmations. The verification also exercised historical assistant retrieval without granting provider access.
- Opened System Memory in the default browser and captured the owner-unlocked empty archive in Edge at `data/day11-system-memory.png`. Checked the 390-pixel responsive layout. The runtime database, key, and screenshot remain outside Git.
- **63 backend tests** and **28 Edge tests** passed with zero skips. TypeScript and the production build passed. Live verification left the archive untouched. Confirmed state changes were exercised by the disposable database tests and routed browser fixtures.

Deletion affects active archive records, associated outcomes, and search entries. Local database pages, WAL files, backups, and exports can retain earlier copies. Hardware conclusions and outcome causality remain outside the evidence model. Day 12 is reserved for owner feedback and evidence-backed outcome comparison.

## 2026-12-10 · Day 12 owner feedback and adaptive recommendations

Added SQLite schema v3, owner-authorized feedback history and export, optional before-and-after assessment, and local assistant feedback retrieval. Response quality, attempts, owner-reported outcomes, and measured changes are shown separately. Current advice can be reordered only when enough distinct comparable-in-scope attempted feedback exists. No existing labels were backfilled, and model readiness gates remain unchanged.

- Live verification found **0 feedback records** with **insufficient feedback** readiness, so the original recommendation order is in use. The owner's memory archive also remained empty. No fixture data was inserted in the live archive. The Windows snapshot held **8,347 telemetry rows**, **8,310 complete**, and **15.96% coverage**.
- Verified **44 read routes** directly and through Vite, including expected missing-resource responses. The live backend rejected missing owner authorization and non-loopback origins. The assistant returned an empty local history even when Gemini was requested. Live export was empty. Save, correction, deletion, and nonempty comparison tests ran against disposable databases and browser fixtures.
- SQLite integrity passed, and checksums matched **7,176 pre-Day 12 telemetry rows**, the existing memory tables and preferences, and **ten model, evaluation, and performance artifacts**.
- The disposable comparison fixture measured CPU median dropping from **94% to 40%** across matched windows, while retaining a contradictory owner report of a persistent problem. Additional fixture checks rejected stale, missing, unlabelled, gapped, and changed-workload comparisons. A change after an attempt does not establish causation.
- All **73 backend tests** passed. The complete **31-test Edge suite** finished with 29 first-pass successes and two tests passing on retry after Edge closed their browser contexts. No tests were skipped and no failures remained. TypeScript, the production build, and dependency validation passed.

Day 13 voice and action interfaces are documented for future approval. Comprehensive manual acceptance remains scheduled for Day 14.

## Day 13 · Local voice and authorized Windows actions

- Added an owner-consented Windows System.Speech worker, transcript review, live microphone levels, voice selection and local diagnostic synthesis. The installed English (US) recognizer returned “Check CPU utilization” from a synthetic in-memory clip at 211 ms and 0.705 recognizer confidence. Windows synthesized that clip in 105 ms. Separate device-free synthesis checks completed for David and Zira in 679 ms and 624 ms including provider startup. Physical microphone capture, audible playback and Malayalam remain unverified. The Hey Trion provider contract is covered by tests. No verified detector is installed, so hands-free mode is unavailable.
- Added separate owner authorization, exact target registration, short one-time confirmations, cancellation and a bounded local journal. The live service rejected missing keys, disallowed origins, disarmed actions and arbitrary targets. Calculator was submitted to Windows and a CalculatorApp process was observed. Window readiness was unverified. Lock, shutdown and restart used mocks only.
- Verified 46 read routes directly and through Vite. The verification snapshot contained 8,905 telemetry rows, 8,862 complete and 13.76% overall coverage. SQLite integrity and checksums passed for 8,724 pre-change rows, memory and feedback tables, and ten existing artifacts. The microphone remained disabled on the live service.
- All 79 backend tests and 33 Edge tests passed. The Edge run needed no retries and included live loopback cases. The TypeScript check and Vite production build passed. No new dependencies or SQLite migrations were needed.

- Short headless Edge idle profiles ran for about 20 seconds per page with the microphone disabled. The HUD used 11.4% of one logical core versus 5.6% for Overview. During the HUD run, backend CPU was 10.2% of one core (0.85% of host capacity) and resident memory was 76.9 MiB at the end. Four latest-metrics requests took 30.6 to 35.7 ms. These snapshots do not characterize sustained use, an active microphone, or wake-detector load.

## Day 14 · Final engineering and acceptance

- Hardened the local service with a pre-JSON 16 KiB mutation limit and five-second body deadline, no-store assistant responses, and default suppression of backend request-line logs. Desktop capture reserves its single start before awaiting cleanup. Sensitive confirmation checks wall and monotonic expiry. Mocked tests exercise sleep-time discontinuity and verify a stopped/restarted engine never resumes pending power requests.
- Retained local English push-to-talk. The exact-phrase System.Speech grammar accepted 2 of 6 exact attempts and incorrectly matched 10 of 168 alternatives at the strictest tested confidence floor. A more permissive floor captured 5 of 6 exact clips and accepted 25 distractors. All audio was synthetic and in memory. No alternate wake phrase is installed. Physical capture, playback and Malayalam remain unverified. Calculator submission was verified on live Windows. Chrome, Edge, VS Code, Calculator, Notepad and WhatsApp resolved. Spotify was unavailable. No live lock or power action ran.
- Refined the HUD with a smaller heading, larger core, keyboard focus on confirmations, clearer unavailable voice state, one connection indicator and a compact conversation layout. Settings exposes links to actual voice, provider and privacy controls. Only pages that display history and process feeds request those feeds. Desktop and mobile screenshots and three representative pages are local ignored files under data.
- The initial Day 14 backend regression passed 81 tests. The final suite passed 83 after adding fixed-argument executor and simultaneous capture coverage. The first focused Edge run passed three tests and exposed an incorrect double-applied zoom assertion. After correction, the first full Edge run passed 33 tests and had one Edge context close before the live feedback test. Its isolated rerun and a subsequent full rerun passed all 34 without an in-run retry. TypeScript passed. A sandboxed production build initially blocked the esbuild subprocess. The scoped build succeeded without code changes for that error.
- Verified 46 read routes directly and through Vite plus rejected cross-origin, missing-key, disarmed, invalid-target and oversized requests. Live Gemini stayed disabled. The local assistant returned storage evidence when the provider was requested, and mocked ADK regression passed. SQLite integrity, 9,152 pre-Day 14 samples, ten existing artifacts and the empty owner archives passed preservation checks. A pattern scan found no credential matches. The npm audit had zero findings. OSV initially found 12 advisory identifiers for pip 25.0.1. After only the virtual environment installer was updated to 26.3.1, the repeated Python audit and pip check passed.
- The live snapshot contained 9,283 observations and 9,239 complete with 14.26% overall coverage, 132 gaps and zero workload labels. Fresh 5,211-row replay reported network drift and held model candidates, active evaluation pointers and readiness unchanged. See [ML_STRATEGY.md](ML_STRATEGY.md), [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md), [ACCEPTANCE_TESTS.md](ACCEPTANCE_TESTS.md) and [RELEASE_READINESS.md](RELEASE_READINESS.md).
- Sustained HUD and baseline profiles each ran about ten minutes. Headless Edge averaged 7.86% of one core on the HUD. Backend averaged 0.52% of host capacity with 51.3 MiB median and 81.9 MiB peak RSS during that run. Reduced motion and Overview comparisons each ran about a minute. No interval over 7.5 seconds was seen in the audited profile windows.

## Day 15 · Windows MVP release

- Prepared the 1.0.0 source package, a Windows setup and supervised launch path, five architecture diagrams, installation and ML reports, portfolio material, release notes and nine inspected fixture screenshots.
- The live verification snapshot held **12,205 observations**, **12,157 complete**, and **11.99% overall coverage** over **141.37 hours**, with **156 gaps**. All five operational model readiness flags remained false. The live owner archive and feedback were empty. SQLite schema v3 and integrity checks passed. Checksums matched the **10,441 original rows** and **ten frozen artifacts** captured before release work.
- Verified all **46 read routes** directly and through Vite. Live local fallback returned evidence with Gemini disabled. The microphone remained inactive. npm and the 65-package OSV query reported no known advisories. The first isolated launcher attempt timed out on cold startup. The increased readiness window passed isolated startup, reuse and graceful shutdown from a different working directory. The owner's services continued running.
- Day 15 made no changes to ML thresholds or candidates. Physical voice, audible playback, live Gemini and disruptive Windows operations remain outside verified release scope. Full-history publication needs owner review. See [release notes](RELEASE_NOTES.md), [source manifest](RELEASE_MANIFEST.md) and [acceptance checklist](ACCEPTANCE_TESTS.md).
- Final verification passed **83 backend tests**, **34 Edge tests without retries**, TypeScript checking and the Vite production build. The fresh setup installed the backend and npm lockfile in a disposable directory with spaces. The release adds Windows constraints for the audited Python transitive versions. Local documentation link checks and source privacy checks passed. Common credential signatures were absent. Historical checkout-path and author metadata remain a separate full-history publication review.

## Day 16 · Native Windows release candidate

- Implemented a real WinForms/WebView2 host for the production React build, native tray and shortcut, actual startup status checks, diagnostic assessment, local preference persistence and an optional greeting. Login startup is disabled by default and requires native confirmation. No real Startup folder registration, microphone activation, speaker acceptance, sign-out, lock or reboot was performed.
- Verified managed lifecycle, shutdown and restart with a disposable database and confirmed native exit left a separately managed verified backend healthy. A native smoke run exercised locked archive access, unrecognized IPC rejection, a real local tool request, settings persistence, idempotent test-folder shortcut registration, tray suspension, second-instance activation and reduced motion. Verified package shortcut installation and removal in a disposable path with spaces.
- The first native run encountered missing CPU while the collector warmed up. The next exposed a WebView visibility prerequisite for suspension. Both were corrected and retested. The initial browser import error in Node and pytest's blocked system temporary directory were also corrected. Final suites passed 85 backend and 34 Edge checks without retries, and production React and WinForms builds passed with zero native build warnings. NuGet reported no known WebView2 package advisories.
- Mirrored 46 live API read routes through both existing entry points. The owner snapshot held 15,979 samples, 15,921 complete and 13.36% coverage. Checksums matched 14,285 original observations, the owner archives and ten frozen artifacts. Operational ML, Gemini, web research and Hey Trion stayed gated. The v1.0.0 tag still points to its original release commit.
- The 1.1.0-rc.1 package is unsigned and framework-dependent. Tests verify controlled shortcut installation, cleanup and local execution. Real sign-in operation, audible greeting, physical voice and a second Windows machine still need acceptance. See [desktop architecture](DESKTOP_ARCHITECTURE.md), [acceptance](ACCEPTANCE_TESTS.md) and [performance](PERFORMANCE_REPORT.md).
- The exact final portable build passed all 20 native integration checks. The local installer and uninstaller scripts also passed controlled shortcut creation and removal, preserving the installed Python environment. Source privacy and the 101-file archive were audited. No private database, audio, owner keys, model files or measured screenshots are in the archive.

## Day 17 · API Vault

- Added current-user Windows DPAPI storage, credential controls and sanitized activity. SQLite v4 is additive. Explicit catalog probes support NVIDIA, Gemini, OpenAI and loopback Ollama. Five other providers are inventory-only. Durable provider and shared-group quota holds survive key replacement and deletion. No request gateway was introduced.
- Verified 109 backend tests, TypeScript and the Vite and WinForms Release builds. All 35 Edge tests passed on the final run with live read checks enabled. An initial backend fixture used an unsupported test hostname and was corrected. Earlier Edge runs exposed a stale navigation count assertion and a context closure before the feedback test started. The updated assertion, isolated feedback check and full rerun passed.
- All 21 isolated WebView2 smoke checks passed, including the new Vault route and owner gate. The first smoke run reached the Vault but collided with the existing global shortcut. The rerun used an alternate shortcut in the disposable profile. A real same-user DPAPI round trip, slot binding and deletion used a fake value. Provider traffic was mocked, and cross-user verification remains pending.
- The 20,270 original telemetry rows, owner archive tables and ten frozen artifacts matched their captured checksums. The existing backend and frontend remained running. The owner database will migrate when the updated backend starts. See [Vault security](SECURITY.md#day-17--vault-boundary) and [acceptance](ACCEPTANCE_TESTS.md#day-17--vault).

## Day 18 · Intelligent API Gateway

- Added the owner-controlled listener at http://127.0.0.1:8765/v1 and the virtual model `trion-auto`. Added revocable client tokens, text and function-call completions, SSE, cancellation, policy-controlled failover and metadata-only activity. SQLite v5 preserves history and owner archives.
- All 127 backend and 36 Edge tests passed. TypeScript, Vite and WinForms Release builds passed. Backend tests used mocked NVIDIA, Gemini, OpenAI and Ollama providers, and exercised a real loopback client and mock HTTP server. No live or paid dispatch was performed. Cloud dispatch remains blocked because the build lacks a trusted billing-bound source. Live Ollama inference and vision were unavailable for acceptance.
- Both existing services returned HTTP 200 and remained running. The owner gateway needs the updated backend and an explicit Start action. Checksums matched 20,464 original telemetry rows, owner archive tables and all ten frozen model artifacts. See the [gateway contract](ACCEPTANCE_TESTS.md#day-18--gateway-and-day-19-contract), [security policy](SECURITY.md#day-18--client-listener-and-budget-boundary) and [loopback timing](PERFORMANCE_REPORT.md#day-18--gateway-loopback-measurement).
- All 25 isolated native checks passed on rerun. The listener served a disposable client while WebView was suspended in the tray and closed with the managed backend. The first run reached both milestones, then asserted recovery while the existing watchdog was still reconnecting. The harness now waits for the in-flight recovery.

## Day 19 · Universal integrations

- Added Windows detection, owner-reviewed OpenCode 2.2.1 configuration, optional global default, DPAPI backup, atomic JSONC patches, safe restore/disconnect and independently revocable clients. Manual guides and one-time tokens support Cline, Continue, Aider, Roo Code, Kilo Code and custom Chat Completions clients.
- Read-only detection found OpenCode 2.2.1, Cline 4.1.26, Continue 2.1.0, Roo Code 3.54.0, Kilo Code 7.8.27, Claude Code and Codex CLI. The last two have no integration adapter. Live provider inference and the manual apps' full editor workflows remain unverified.
- Real Windows independent ACL verification confirmed a protected owner-only token file. The sandbox did not persist ACL changes during an initial probe. The connector now verifies the applied owner-only DACL before writing protected contents. Tests cover DPAPI backups, auth, secret redaction, rollback, hashes and external edit refusal.
- All 37 Edge and 26 isolated native checks passed. TypeScript, Vite and WinForms Release builds passed. The native check exercised an integration token from the tray. Both existing services returned HTTP 200. Checksums matched 20,973 original telemetry rows, all ten frozen artifacts, the owner archive and the owner's OpenCode configuration.
- All 138 backend tests passed with Windows ACL enforcement. An isolated run of the installed OpenCode 2.2.1 executable discovered the generated config, used the configured default and completed two gateway requests through a mocked high-context streaming provider. The CLI returned the fixture response and exited successfully. Initial CLI runs exposed its default output cap and a harness timeout. The generated model now sets the gateway's 512-token default, and the final isolated run succeeded with the real Windows ACL check active.

## Day 20 · Activity Center

- Consolidated Vault, Gateway and integration records into the schema v7 activity ledger. Added owner-only feeds, cursor paging, switching and security views, usage and budget summaries, filtered JSON/CSV exports and history controls. Retention and deletion leave enforcement state in place. Reserved future event types remain inactive.
- Passed 142 backend regressions and a final targeted Activity suite. The installed OpenCode CLI completed two streaming requests through a mocked provider. Its separate configuration-debug invocation returned an error during the regression run. No live provider request was sent.
- Passed 27 isolated native checks. The locked native Activity endpoint rejected unauthenticated access. The collector published six distinct sample timestamps during the tray check. Existing services returned HTTP 200 and stayed running.
- All 38 Edge tests passed on the final run. Updated the obsolete Gateway assertion after consolidating Activity. Earlier runs saw an Edge context closure and an intermittent Memory save test. The Memory test now opens the control with the keyboard and passed three isolated repetitions. TypeScript, Vite and WinForms Release builds passed.
- A 50,000-event synthetic fixture measured 6.63 ms median newest-page latency, 18.23 ms deep-cursor, 8.52 ms empty delta and 430.71 ms analytics. See [performance](PERFORMANCE_REPORT.md#day-20--activity-center) for p95, CPU and memory results.
- Checksums matched 22,001 original telemetry rows, the owner archive, the owner's OpenCode configuration and all ten frozen artifacts. The owner instance needs the updated backend before the Activity Center is available.

## Day 21 · TRION Live

- Added one owner-authorized session for local automatic voice turns, optional Ollama text streaming, bounded context, muted and spoken response modes, Action Engine confirmation, cancellation and emergency stop. The microphone starts off.
- Verified silent Calculator routing, mixed requests, one-time confirmation, countdown cancellation, privacy timeout, provider retries and interruption with fixtures. Windows recognized an English in-memory clip and synthesized a response to null output. No physical microphone, speaker or live cloud provider was used. No local Ollama server was reachable. Hey Trion, Malayalam and the floating orb remain unavailable.
- Full backend suite passed 150 tests and Edge passed 39. Three initial Edge browser-context failures cleared in the full rerun without per-test retries. TypeScript, Vite, WinForms and 28 isolated WebView2 checks passed, with five distinct telemetry timestamps in tray mode.
- Verified checksums for 22,498 original telemetry rows, owner archives, ten frozen artifacts and the OpenCode configuration. The owner backend remained healthy on port 8000 and still needs the updated process to expose Live. The isolated native build served the new route.

## Day 22 · TRION Vision

- Added owner-approved window or monitor capture in Live, independent of microphone access. Local OCR provides timestamped evidence, pixel bounds, duplicate suppression, stale-frame handling and newly recognized-line comparisons. Read-only UI Automation requires a separately selected, revalidated visible window. Vision activity omits private text, titles and images.
- Verified actual Windows capture and English OCR on a disposable WPF window using Edge. UI Automation found the Settings button and withheld all elements from a password fixture. Provider tests and browser state tests used fixtures. Cloud and local multimodal inference remain unavailable. No owner screen, physical microphone, system lock, sleep or multi-monitor fixture was used.
- Passed 154 backend tests, 40 Edge tests, TypeScript, Vite and WinForms. A first native smoke run reached the Vision gate, then the assistant navigation wait matched text from the prior page. The rerun waited for the actual route and heading. All 29 isolated native checks passed and telemetry advanced across five distinct timestamps in tray mode.
- Checksums matched 22,941 original telemetry rows, owner archives, ten frozen ML artifacts and existing OpenCode configuration. The v1.0.0 tag remains on `b886ad5`. The owner backend and dev frontend stayed running. The owner backend still lacks the Vision endpoint and needs a separately authorized update. [Performance](PERFORMANCE_REPORT.md#day-22--trion-vision) and [acceptance](ACCEPTANCE_TESTS.md#day-22--trion-vision).

## Day 23 · Computer Use

- Added a local Computer Use adapter for the TRION-owned temporary Workbench, with independent owner consent, lease expiry, action allowlists, replay rejection, one in-flight action and local emergency stop. The route reuses Live and requires an active window-sharing grant. Arbitrary desktop apps, generic coordinates, global pointer movement and sensitive operations remain unavailable.
- Actual Windows tests verified UI Automation Settings invocation, tab selection, focus, Notes value changes and scrolling. Workbench-targeted mouse messages and Enter produced observable results. The first pointer run failed its strict hit check on a nested text element. The bounded parent check resolved it. The optional global emergency shortcut registered, and a targeted stop message closed the fixture in 490 ms.
- Full local verification passed 158 backend tests with the opt-in Workbench test skipped in that run. The separate five-test Workbench run passed with native input enabled. All 41 Edge and 30 isolated WebView2 checks passed. TypeScript, Vite and WinForms Release builds passed. The collector advanced across five distinct tray timestamps. No owner application was used as an execution target.
- Checksums matched 23,300 original telemetry rows, the owner archive, the OpenCode configuration and all ten frozen ML artifacts. The owner backend and Vite were healthy and retained their running versions. The owner backend returned 404 for the new route and needs a separately approved restart.

## Day 24 · Companion and workflows

- Added a native topmost, draggable WinForms companion and a loopback heartbeat handoff. The confirmed native session can keep running with WebView2 suspended. The companion can send text, mute or interrupt Live, restore the dashboard and end the session. Capture stops on handoff and Workbench permission is revoked. Visual overlays and additional app adapters remain pending.
- Added deterministic Workbench workflows with explicit plan review and owner approval. Tests cover per-step verification, replay rejection, pause, resume, cancellation and stopping on an unverified step. Actual Windows executed and verified the three-step Settings and Details workflow. The two other workflow categories are available through the same restricted executor and still need owner acceptance.
- Full backend regression passed 161 tests with two native opt-ins run separately. All nine Workbench and workflow tests passed in the opt-in run. Edge passed 42 tests. TypeScript, Vite and WinForms builds passed. All 35 isolated native checks passed. They verified the orb, Live heartbeat during browser suspension, dashboard restore, duplicate rejection, emergency closure, and collector continuity through five tray timestamps.
- Verified 23,646 original telemetry rows, the owner archive, ten frozen artifacts and unchanged OpenCode configuration. The existing backend and Vite stayed running. Owner activation needs an approved backend restart and the updated desktop build. See [acceptance](ACCEPTANCE_TESTS.md#day-24--companion-and-workflows).


## Day 25 · Hardening and release validation

- Identified the owner process, verified healthy loopback services and left them running on their prior build. No active owner gateway clients were observed. Captured an owner-only SQLite online backup of 23,850 rows. Integrity passed on the source, snapshot and isolated schema 3 to 7 migration. The audited owner archive counts, ten frozen artifact checksums and OpenCode configuration hash matched. The checked owner preferences file and Vault schema were absent, so the snapshot contains no preference file or encrypted credentials to migrate.
- Hardened Live emergency teardown and native companion handoff. The orb answered a local CPU question with the dashboard hidden. The supported screen/Workbench permission remains dashboard-bound. No extra Windows application adapter or untrusted model execution path was enabled.
- An initial sandboxed run failed three Windows ACL-dependent tests and two device-free speech tests. The scoped Windows rerun passed 162 backend tests with two opt-in native Workbench cases skipped. The separate Workbench run passed all nine cases including those two. The updated quota regression passed in the 55-test Vault, gateway, activity and Live run. The first Edge run could not reuse the occupied dev port under the sandbox. The authorized rerun passed all 42 Edge tests with real Windows read-only cases. TypeScript/Vite and WinForms Release builds passed.
- OpenCode completed against a mock gateway after an initial CLI timeout. Its config debug command returned nonzero. The disposable completion and config rollback passed. Live provider inference was not requested.
- One microphone and en-US recognition and voice cultures were enumerated. No physical audio device was activated. In five supplied Malayalam/Manglish text samples, the Latin CPU and slow-laptop keywords reached diagnostics with an English response. The other three received the supported-topic message. The mixed Chrome message generated no action. Speech recognition, synthesis and mixed-language recognition in Malayalam/Manglish remain unverified and unavailable in the current provider. The prior grammar result of 2/6 exact matches and 10/168 false activations remains the wake-word evidence. No detector was enabled or measured against owner speech.
- Replayed frozen anomalous-score and forecast candidates with no new artefacts or training. [ML results](ML_MODEL_REPORT.md#day-25-frozen-candidate-replay) and the [release matrix](RELEASE_READINESS.md#day-25--v20-internal-preview-only) record the evidence and acceptance gates.
- Native WebView2 passed 37 checks. The first run sent the orb prompt during initialization and the first rerun encountered a shortcut conflict in the restricted environment. Waiting for readiness and using a separate isolated shortcut plus the authorized desktop environment verified hidden text, the 607-second orb soak, restore, emergency stop, tray and backend recovery. Direct and Vite loopback owner checks confirmed advancing telemetry and the absence of the new Live route on that older instance. An exact prior backend build for rollback remains unidentified. See the [upgrade procedure](INSTALLATION.md#day-25-controlled-owner-upgrade).


## Day 26 · Internal preview

- Verified the owner-native executable and DLL against the prior portable install. Its Python candidate started and shut down on a schema 3 isolated clone with advancing metrics and owner authentication. Exact running Python source identity remains unavailable. No restart, owner migration, physical audio or startup registration was attempted.
- Protected 24,303 telemetry rows through SQLite online backup and schema 3 to 7 rehearsal. The database and preserved owner tables matched by checksum. Ten frozen model files and the owner's OpenCode config matched their prior checksums.
- The full Windows backend suite passed 164 tests, including device-free speech and both native Workbench opt-ins. OpenCode completed with a disposable mock provider. Its optional config debug command returned nonzero. The Python OSV scan covered 65 installed versions. npm and NuGet also reported no known advisories.
- The initial default WinForms build found the app host executable in use. Version-specific native output fixed the build path without stopping the owner process. The UI screenshot exposed an incorrect Live breadcrumb and browser title. A focused route-title fix and Edge assertions cover both.
- All 42 Edge checks passed again after the title fix. TypeScript, Vite and locked WinForms Release builds passed. The first isolated portable install with Python dependency setup passed all 37 native checks. The final package hashes and exact-archive results are recorded in the generated local release manifest.
- Refreshed frozen candidate evidence in [ML Model Report](ML_MODEL_REPORT.md). Added nine [architecture diagrams](PREVIEW_ARCHITECTURE.md), portfolio and resume variants, and 60-second, three-minute and five-minute [demo scripts](DEMO_SCRIPT.md).


## Day 27 · Runtime recovery and acceptance preparation

- Verified the owner process lineage, loopback listeners, Python 3.12.10, schema 3 and native binary hashes. The API version is generic. No recorded loaded Python build fingerprint exists.
- Verified 89 archived recovery files, including all 64 Python files against Git commit `d2af30a`. The recovery build matched the owner's 73-path OpenAPI document, 96 historical API rows and the status and shape of selected telemetry and workload routes. It passed schema 3 authentication, archive, singleton, graceful shutdown and restart checks. The old desktop passed 19 native checks against a protected owner clone, using an independent fixture owner key.
- Preserved 24,903 telemetry rows, owner archive and feedback state, OpenCode configuration and ten frozen artifacts in an access-restricted online backup. The schema 7 rehearsal preserved checksums and both tagged preview archives still matched their manifest.
- The 14-day readiness window contained 24,902 rows, 24,814 complete, 496 gaps, 34.58 estimated monitored hours and 10.51% temporal coverage against the unchanged 80% gate. Operational ML remains disabled.
- Full regression passed 164 backend and 42 Edge tests. The backend run included native Workbench opt-ins and device-free speech. TypeScript, Vite and WinForms Release builds passed.
- Requested compatible recovery acceptance and restart authorization separately. The owner backend remains on schema 3. Physical voice, Vision, Workbench and physical hotkey checks await owner activation, consent and participation.
- Ran the tagged preview on a separate schema 3 copy, verified migration and new samples, then archived those post-migration samples and started the legacy collector on a fresh schema 3 restore. The isolated preview passed 37 managed native and 25 backend-reuse checks, including text while floating, tray, and backend recovery.


## Day 27 · Owner activation

- The owner separately accepted the compatible `d2af30a` recovery build and authorized the TRION restart. The owner-only online backup passed integrity and live history comparisons before shutdown at 25,096 telemetry rows. A second verified backup after graceful exit captured 25,139 pre-migration rows, archived owner state, and matching configuration and frozen artifacts. OpenCode and unrelated processes stayed in place.
- The old desktop used the tray by default. For graceful exit, temporarily disabled hide-on-close, then archived only the temporary file before launch. The owner originally had no saved desktop preference file. The preview therefore uses the original defaults. Vite stayed running and passed proxy health checks.
- Launched the exact tagged native binaries against the verified production frontend and existing owner archive. Verified SQLite schema 7, all 25,139 historical telemetry rows and owner tables, progressing fresh telemetry and one verified backend listener. Verified owner-key admission and unauthenticated refusal for System Memory, Vault, Activity, Gateway and Live. Gateway remained off and cloud assistant access stayed disabled.
- The native startup assessment and dashboard opened successfully. System Memory, API Manager and the Activity entry rendered behind the owner unlock boundary. Owner floating and physical acceptance are recorded separately. Recovery was available and did not run.

### Final acceptance preflight

- Rechecked the healthy owner collector and Vite proxy without a restart. Headless Edge rendered all ten primary routes against the activated backend. System Memory, API Manager, Activity and Live APIs rejected unauthenticated requests and accepted the owner key. Vision, Workbench and orb physical behavior remain pending.
- Verified the protected 25,139-row archive and live schema 7 database. A strict historical row-count check detected a difference. Date-aware comparison identified 1,748 rows past the 14-day retention window. All 23,391 remaining pre-cutover rows matched, as did the owner archive tables, OpenCode configuration, owner key and frozen artifacts.
- Edge passed 41 tests on the first attempt. The live feedback test hit a browser context closure and passed on retry, then passed in isolation with retries disabled. No application source changed.

### Owner-reported orb feedback

- The owner confirmed automatic dashboard hiding, orb appearance, drag, text input and a current CPU answer of 11%. The report did not cover topmost behavior during application switching or dashboard restoration.
- The owner found a legacy text-entry dialog, a Windows response message box, a manual **Read latest response** step, overly technical wording and a mismatch with the Obsidian HUD. These findings are mandatory [Day 28 requirements](ROADMAP.md#day-28-mandatory-companion-requirements).
- Continue Day 27 with physical microphone acceptance. The owner services stayed running. Day 28 implementation has not started.

### Day 27 · Physical voice findings

- The owner heard TRION through the laptop speakers. Speech recognition failed the CPU question with `Heard: When`, and TRION spoke the generic fallback. The earlier attempt contains no recorded confidence, endpoint timing or audio to diagnose the cause. Windows enumerated one microphone array and an `en-US` desktop recognizer. No `en-IN` desktop recognizer was installed.
- The Windows speech worker now waits for recognition completion, allows longer end-silence windows and rejects results below 0.55 confidence or with fewer than two words. Live displays a clarification prompt instead of routing a rejected transcript. Capture waits at least 350 ms after playback ends before reopening the microphone. This limits possible echo pickup but does not establish whether echo occurred. Synthesis is unchanged.
- The patch is in the checkout. The healthy owner backend has not restarted. A local CPU-only int8 Faster Whisper pilot is a feasible option to investigate on the 12-logical-core host with 15.6 GiB RAM. Accuracy, real-time latency and actual memory use here remain unmeasured. Model installation and download require separate approval. [Faster Whisper CPU benchmark](https://github.com/SYSTRAN/faster-whisper#small-model-on-cpu)
- Eighteen targeted tests passed, including Windows in-memory CPU, RAM and storage recognition, device-free synthesis and mocked mute and capture release. The owner’s physical retest remains pending consent.

### Day 27 · Automated acceptance and speech follow-up

- The active desktop and backend passed live identity, authorization and telemetry checks. At inspection, the schema 7 database held 24,572 samples and passed SQLite integrity checks. The five owner archive tables and all 15 compared sidecar checks matched the activation reference. The checks exercised read-only owner data paths and used disposable profiles for changes.
- The speech worker now supplements dictation with a small CPU and RAM grammar. Live rejects out-of-scope local dictation such as “Check my CBO” and shows a clarification instead of speaking generic help. The worker normalizes spelled-out CPU and RAM and preserves the high-confidence Workbench “Stop” command. The original physical failure has no saved input or confidence measurement.
- Windows OneCore lists an `en-IN` grammar recognizer and the Heera and Ravi synthesis voices. The separate System.Speech API used by TRION exposes only the `en-US` recognizer. Synthetic Indian English CPU/RAM questions reached the correct scope in 0/24 runs with dictation and 5/24 with the added grammar. US English synthetic questions reached 12/36 and 27/36. None of 60 unrelated synthetic clips routed to diagnostics with either configuration. Scope counts are fixture results, with no human speaker or microphone involved. [Windows grammar language API](https://learn.microsoft.com/en-us/uwp/api/windows.media.speechrecognition.speechrecognizer.supportedgrammarlanguages)
- The 12-logical-core host has 15.6 GiB RAM, with 3.7 GiB free in this check. A compact CPU int8 Faster Whisper pilot and the 36 MB Apache-licensed Vosk Indian English model are both candidates. The published Faster Whisper small-model int8 benchmark used about 1.5 GB RAM on a different CPU. Vosk's published Indian English benchmark uses a different speech task. Neither model was installed, downloaded or benchmarked here. [Faster Whisper CPU measurements](https://github.com/SYSTRAN/faster-whisper#small-model-on-cpu) · [Vosk models](https://alphacephei.com/vosk/models)
- Final regression passed 173 backend tests, 43 Edge tests without retries and 43 native checks. TypeScript, the Vite production build and the native Release build passed. Local screenshots and the single owner acceptance session are recorded in [ACCEPTANCE_TESTS.md](ACCEPTANCE_TESTS.md#automated-day-27-acceptance).
- The exposed owner key still authorizes the running backend. Offline replacement under the collector lock passed against a disposable database. The new key authorized a restarted instance and the old key was rejected. Production rotation and deployment of the speech fix require approval for a controlled TRION restart. Day 28 remains pending consolidated physical voice acceptance or explicit owner review of the open items.

### Day 27 · Final deployment

The owner authorized rotation and activation of the speech changes from `b9753c1`. The desktop, collector and Vite were already stopped. The verified preview desktop launched the updated checkout with one loopback collector. Vite failed its initial readiness check and started on the launcher retry. A second check verified distinct telemetry timestamps, fresh readings and a single desktop and collector.

An owner-only SQLite backup passed `integrity_check` with 23,414 samples and schema 7. The full snapshot remains in the ignored local backup directory. Twelve protected tables and 15 sidecars matched, including all ten frozen artifacts. The normal 14-day retention window aged out 4,278 samples by the follow-up check. The backup retains them. The 19,136 surviving historical rows matched the snapshot. The live database had 23 new samples at that check.

The initial key permission check failed before replacement. PowerShell 7 applied and verified the owner-only ACL. The replacement then succeeded under the collector lock. Five protected routes returned 403 for the old credential and 200 for the new one. The owner unlock procedure is in [SECURITY.md](SECURITY.md#day-27--owner-credential-rotation). The affected backend suite passed 77 tests and Edge passed 43 without retries.

The owner stopped the physical voice check before the CPU and RAM questions completed. Live ended and the speech worker exited. The microphone stays off at the owner's request. Recognition, echo, mute and release after active capture remain open. The [engine comparison](DECISIONS.md#day-27--local-recognition-engine-selection) recommends a separately authorized faster-whisper trial. Day 28 awaits owner review of the open acceptance items.

## Day 28 · Native companion

The owner accepted Day 27 deployment and carried forward physical voice limitations. The new native panel supports conversation history, automatic answers, text entry, mute, interruption, Live controls and emergency stop. Vision and Workbench restore the dashboard for explicit permissions. The panel uses current diagnostic measurements for concise answers. The local speech adapter supports injection while retaining Windows recognition and synthesis.

The native Release build, TypeScript and Vite production build passed. The isolated native run passed 48 checks and Edge passed 43. The combined Vision and Workbench test passed with a disposable capture. The owner desktop and Vite remained running. The collector stayed fresh with zero speech workers. The schema 7 integrity check, owner archive comparisons and frozen artifact checks passed. The 14-day retention policy had aged out 4,471 rows from the Day 27 snapshot by the check. The protected backup retains them.

The model trial awaits approval. There was no download, new dependency installation, external audio or physical microphone use. See [acceptance](ACCEPTANCE_TESTS.md#day-28--automated-acceptance), [performance](PERFORMANCE_REPORT.md#day-28--isolated-native-companion) and [recognition criteria](DECISIONS.md#day-28--recognition-trial-gate).

The final backend suite passed 176 tests with native Workbench and in-memory Windows recognition enabled. The earlier failures and retests are recorded in the acceptance report. The companion remains a development build pending owner deployment approval.

## Day 29 · Application tasks

Verified the owner runtime and protected snapshot. The owner desktop remains on Day 27, with the Day 28 native build staged under `data/day28-isolated-451e3c`. The current backend supports the required Live endpoints. Full history requires restarting the managed collector with matching Day 28 source. The owner restart decision is pending. No service restart occurred.

Added scoped application tasks to Live and the companion. The isolated profile verified task review, rejection of hidden approval and cancellation. Native Calculator verified a real result. Edge and Chrome passed disposable fixture tests. Notepad reuse was blocked and VS Code lacked the required editor pattern. Vision and Workbench retain dashboard authorization. The full regression passed 188 backend tests, 44 Edge tests and 52 native checks.

The owner database passed integrity checks. Historical rows still within retention matched the protected snapshot, along with twelve protected tables and fifteen sidecars, including ten frozen ML artifacts. The backup retains 4,655 older rows that aged out of the live database by the final check. The speech trial awaits approval and the microphone remains off. See [acceptance](ACCEPTANCE_TESTS.md#day-29--application-acceptance) and [measurements](PERFORMANCE_REPORT.md#day-29--application-measurements).
