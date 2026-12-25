# TRION machine learning report

## Data and validation

The Windows collector samples host metrics every five seconds and process snapshots every 15 seconds. Missing and warm-up readings stay unavailable. Duplicate and invalid observations, gap counts, workload labels and known collector sessions are reported explicitly. Completeness counts observed rows with valid required metrics. Temporal coverage compares observations with expected ticks across the observation span. A high completeness ratio can coexist with substantial offline time.

`trion-host-v1` defines 105 causal features across raw metrics, changes, rates, and trailing 30-, 60- and 300-second statistics. Rolling state resets across gaps and split boundaries. Splits are chronological and protect owner-labelled sessions where practical. Imputation, shuffling and inspection of the final holdout are avoided.

## Median/MAD

The baseline shortlist uses raw levels, 60-second medians for CPU/RAM/network and 60-second CPU MAD. Training-only checks reject high missingness, insufficient counts, near-constant spread and redundancy. Absolute Pearson correlation at least 0.95 after clipping training tails marks duplicate information where there are at least 100 pairs. The fitted median is the center. Scale is MAD divided by 0.67448975, with IQR divided by 1.34897950 as a guarded fallback. A feature without usable spread receives no score. A row crosses the default offline threshold when a selected feature's absolute standardized distance reaches 3.5. Workload-specific profiles require sufficient explicit owner labels.

## Isolation Forest

Random trees isolate unfamiliar rows using relatively few splits. The saved general candidate used **42** for the seed, **100** estimators, up to **256** samples per tree, one job and automatic contamination. Feature selection and transformation use training only. Network rate levels and retained rolling network rates use log1p; original units remain for other inputs. No imputation is fitted. The ordered schema includes raw CPU, RAM, storage, network receive/transmit, CPU median and MAD, and both network rolling medians. The continuous evidence score negates scikit-learn's `score_samples`. A strict crossing above the saved threshold of 0.5 describes a model classification. It does not establish fault prevalence or probability. Artifacts are locally versioned and authenticated before loading.

## Forecasting

CPU and RAM at 1, 5 and 15 minutes compare persistence, rolling mean, exponential smoothing and lagged linear regression. Storage uses persistence, linear trend and robust trend with 6- and 24-hour evaluation horizons. Forecast preparation follows real timestamps and avoids unsupported gaps. Model selection compares validation MAE against persistence. Later holdouts report MAE, RMSE, median absolute error and eligible counts. When enough residuals exist, a separate calibration slice supplies an empirical error radius and a later test reports observed interval coverage. Storage threshold estimates require evidence of a positive, stable trend and adequate evaluation.

## Measured evidence and gates

In the Day 14 read-only chronological replay, 5,076 of 5,211 later observations were jointly scoreable. Isolation Forest crossed on **82.3%**, Median/MAD on **45.4%**, and agreement was **47.1%**. Network rates and rolling medians exceeded the configured descriptive drift review threshold. These were unlabelled observations. Accuracy, false-positive rates and fault recall remain unknown.

On that replay, one-minute persistence MAE was **5.01 percentage points for CPU** and **0.87 for RAM**, with **482 pairs** each. Five- and fifteen-minute evaluations had 416 and 283 pairs per resource. Storage had zero supported pairs. Interval evidence remained preliminary. Day 15 preserved frozen artifacts; it did not retrain models or promote the fresh replay.

The operational gates remain closed. Training on available data and running repeatable offline evaluation are distinct from having representative coverage, independent evaluation and sufficient calibrated evidence. See [ML strategy](ML_STRATEGY.md) and [release readiness](RELEASE_READINESS.md).


## Day 25 frozen candidate replay

The 14-day report used 23,849 observations, 23,762 complete, 87 incomplete and zero invalid samples. There were 491 gaps over 7.5 seconds, a 312.80-hour observation span and 33.12 estimated monitored hours. Coverage was 10.59% against the 80% gate. Complete count, span, estimated monitored duration, feature availability, per-feature unusable rate, timestamp integrity and inferred workload diversity passed their existing checks. Owner labels, recommendation feedback and confirmed fault labels were absent. No training or artifact writes were performed.

The fresh anomaly test had 1,448 rows, with 1,424 jointly scoreable and 24 incomplete for joint scoring. Isolation Forest crossed its frozen threshold on 929 rows (65.24%) and Median/MAD crossed on 1,141 (80.13%). Both crossed on 820, neither on 174, and 430 disagreed (69.80% agreement). Median scores were 0.512 and 12.918 respectively, on different scales. Isolation Forest batch inference took 20.08 ms and statistical scoring took 2.12 ms. These are descriptive, unlabelled results. No false-alert rate or accuracy is estimable. The 1,774-row training reference versus 385 recent rows signaled shifts in storage and both raw and rolling network directions. Missing recent values reduced some feature comparisons to 382 or 383 aligned observations.

The table reports descriptive walk-forward test results in percentage points. Each method cell is MAE / RMSE / median absolute error. Coverage is the frozen persistence residual interval's empirical test coverage, with 89, 79 and 59 calibration pairs at 1, 5 and 15 minutes respectively.

| Resource and horizon | Test pairs | Persistence | Rolling mean | Exponential smoothing | Lagged regression | Persistence interval coverage |
| --- | ---: | --- | --- | --- | --- | ---: |
| CPU 1m | 139 | 9.35 / 13.08 / 5.98 | 9.32 / 12.93 / 5.83 | 9.47 / 12.63 / 7.35 | 8.75 / 12.04 / 5.37 | 83.45% |
| CPU 5m | 123 | 13.67 / 17.97 / 10.28 | 12.06 / 15.57 / 10.18 | 11.43 / 15.13 / 8.41 | 10.90 / 13.98 / 9.01 | 81.30% |
| CPU 15m | 83 | 17.46 / 21.54 / 14.25 | 16.55 / 19.61 / 15.79 | 15.03 / 17.73 / 15.54 | 12.22 / 14.73 / 10.91 | 78.31% |
| RAM 1m | 139 | 1.85 / 2.52 / 1.40 | 2.14 / 2.86 / 1.74 | 2.28 / 2.90 / 1.93 | 1.85 / 2.51 / 1.36 | 92.09% |
| RAM 5m | 123 | 3.15 / 4.15 / 2.17 | 3.32 / 4.16 / 2.75 | 3.30 / 4.07 / 3.21 | 3.23 / 4.13 / 2.47 | 99.19% |
| RAM 15m | 83 | 4.65 / 5.69 / 4.42 | 4.33 / 5.31 / 4.29 | 4.23 / 5.08 / 3.95 | 4.40 / 5.64 / 3.06 | 73.49% |

Storage persistence, linear trend and robust trend had zero usable 6- and 24-hour pairs. Workload-specific results and forecast-error drift by workload are unavailable. No resource and horizon passed formal readiness. Operational alerts and forecasts remain disabled.


The bounded Day 4 preparation view exposes 105 feature columns. Its 12,000-row cap yields 8,400 / 1,767 / 1,833 chronological train, validation and test rows, with 8,184 / 1,710 / 1,799 complete feature vectors. These counts are preparation availability, separate from the frozen models' training and fresh replay sets. The monitored-run coverage view was 13.97% across 15 recorded starts, seven stops and eight unclosed runs. It counted 83 unexpected gaps in measured sessions. It does not resolve interruptions during unknown or unclosed periods.

Intelligence and Predictions passed the live Edge checks against the previously persisted candidates. This replay is recorded here and did not replace dashboard artifacts. The frozen thresholds were 0.5 for the forest score and 3.5 for the statistical deviation.


## Day 26 frozen candidate replay

The 14-day report contained 24,302 observations, 24,215 complete and 87 incomplete, with 493 gaps. Observation span was 313.56 hours and estimated monitored time 33.75 hours. Temporal coverage reached 10.76% against the unchanged 80% gate. The report excluded the final boundary row in the 24,303-row integrity snapshot. No owner workload labels, feedback or ground-truth anomaly labels were present.

On 1,853 jointly scoreable rows, the frozen Isolation Forest crossed on 1,294 (69.83%) and Median/MAD crossed on 1,434 (77.39%). Both agreed on 1,309 (70.64%). Storage and several network features shifted relative to training. Crossings and agreement are descriptive. From 173 one-minute test pairs per resource, persistence MAE was 9.44 percentage points for CPU and 1.81 for RAM. Storage again had no usable six- or 24-hour pairs. All forecast readiness gates remained closed. No candidate files were changed.
