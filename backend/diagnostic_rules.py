"""Pure threshold rules. Results depend only on the captured evidence and settings."""
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median
from typing import Literal

from backend.diagnostic_evidence import METRICS, DiagnosticEvidence, capacity, freshness, history_reference, observation
from backend.diagnostic_models import (
    Category, Contributor, DiagnosticSettings, Evidence, Finding, HistoryContext, Metric, Observation,
    ProcessReading, Recommendation, Threshold,
)
from backend.intelligence import distribution, valid_measurement


@dataclass(frozen=True)
class Window:
    source: Evidence
    context: HistoryContext
    values: list[float]
    usable: bool


class DiagnosticRules:
    def __init__(self, evidence: DiagnosticEvidence, settings: DiagnosticSettings) -> None:
        self.data = evidence
        self.settings = settings
        self.observations = {
            metric: observation(metric, evidence.latest, evidence.now, evidence.interval)
            for metric in METRICS
        }
        self.collector_observations: list[Observation] = []
        self.sources: dict[str, Evidence] = {}
        self.findings: list[Finding] = []
        self.contributors: list[Contributor] = []
        self._sources()

    def _sources(self) -> None:
        sample, processes, collector = self.data.latest, self.data.processes, self.data.collector
        self.sources.update({
            "latest": Evidence(id="latest", label="Latest host sample", endpoint="/api/v1/metrics/latest",
                               end_utc=sample.timestamp_utc if sample else None, available=sample is not None),
            "processes": Evidence(id="processes", label="CPU-ranked process snapshot", endpoint="/api/v1/processes/top",
                                  end_utc=processes.observation_utc, available=processes.quality != "unavailable"),
            "collector": Evidence(id="collector", label="Rolling collector measurements",
                                  endpoint="/api/v1/intelligence/collector", start_utc=collector.start_utc,
                                  end_utc=collector.end_utc, available=collector.successful_samples > 0),
            "health": Evidence(id="health", label="Collector health and last persisted sample", endpoint="/health",
                               end_utc=self.data.now),
        })

    def add(
        self, key: str, category: Category, title: str, observed: Observation, source_ids: list[str],
        threshold: Threshold | None = None, *, window: Window | None = None,
        insufficient: bool = False, limitation: str,
    ) -> None:
        if window is not None:
            self.sources[window.source.id] = window.source
            source_ids = [*source_ids, window.source.id]
        self.findings.append(Finding(
            id=key, category=category, title=title, observation=observed, threshold=threshold,
            history=window.context if window else None, evidence_ids=source_ids,
            status="insufficient_evidence" if insufficient else "observed", limitations=[limitation],
        ))

    def window(
        self, key: str, metric: Metric, start: datetime, end: datetime, *, capacity_group: Literal["ram", "disk"] | None = None,
    ) -> Window:
        rows = [sample for sample in self.data.history if start <= sample.timestamp_utc <= end]
        points = [(row.timestamp_utc, reading.value) for row in rows
                  if (reading := observation(metric, row, self.data.now, self.data.interval)).value is not None]
        times = [timestamp for timestamp, _ in points]
        values = [value for _, value in points]
        interval = self.data.interval
        duration = (end - start).total_seconds()
        expected = int(duration / interval) + 1
        max_gap = timedelta(seconds=1.5 * interval)
        run = self.data.unified.monitoring.active
        failures = []
        if self.data.history_capped or not run or start < run.start_utc:
            failures.append("The full window is outside the active collector run or was truncated.")
        if len({row.timestamp_utc for row in rows}) != len(rows):
            failures.append("The window contains duplicate timestamps.")
        if (len(points) < max(3, self.settings.minimum_coverage * expected)
                or times[0] - start > max_gap or end - times[-1] > max_gap
                or any(b - a > max_gap for a, b in zip(times, times[1:]))):
            failures.append("The window lacks continuous valid coverage.")
        if capacity_group is not None and rows:
            capacities = {capacity(row, capacity_group) for row in rows}
            volumes = {row.disk_volume for row in rows} if capacity_group == "disk" else set()
            if None in capacities or len(capacities) != 1 or len(volumes) > 1:
                failures.append("The measured capacity or volume changed or was unavailable.")
        return Window(
            history_reference(key, "Bounded host history", start, end, bool(rows)),
            HistoryContext(start_utc=start, end_utc=end, valid_samples=len(values), expected_samples=expected,
                           median=median(values) if values else None, maximum=max(values, default=None),
                           detail=" ".join(failures) if failures else "Continuous valid samples in the active collector run."),
            values, usable=not failures,
        )

    def _trend(self, metric: Metric, category: Category, seconds: int, threshold_bytes: int) -> bool:
        current = self.observations[metric]
        if current.value is None or current.freshness != "current" or current.observed_utc is None:
            return False
        end = current.observed_utc
        title = "Memory" if category == "memory" else "Storage"
        key = category + "-growth"
        window = self.window(key + "-history", metric, end - timedelta(seconds=seconds), end,
                             capacity_group="ram" if category == "memory" else "disk")
        self.sources[window.source.id] = window.source
        threshold = Threshold(operator="at_least", value=threshold_bytes, unit="bytes",
                              description="Increase between the medians of the first and last thirds.")
        if not window.usable:
            self.add(key + "-unassessed", category, f"{title} growth is unassessed", current, ["latest"], threshold,
                     window=window, insufficient=True, limitation="A growth finding requires a comparable continuous window.")
            return False
        third = len(window.values) // 3
        first, middle, last = median(window.values[:third]), median(window.values[third:-third]), median(window.values[-third:])
        delta = last - first
        if first < middle < last and delta >= threshold_bytes:
            growth = current.model_copy(update={"metric": metric + "_increase", "value": delta})
            self.add(key, category, f"{title} use increased across the window", growth, ["latest"], threshold, window=window,
                     limitation=f"Early, middle, and late medians were {first:,.0f}, {middle:,.0f}, and {last:,.0f} bytes. "
                     "Workload changes can produce the same pattern.")
            return True
        return False

    def cpu(self) -> None:
        current = self.observations["cpu"]
        end = current.observed_utc
        cutoff = self.settings.cpu_high_pct
        if end is None or current.value is None or current.freshness != "current":
            return
        threshold = Threshold(operator="at_least", value=cutoff, unit="percent", description="Host-wide CPU utilization.")
        start = end - timedelta(seconds=self.settings.cpu_sustained_seconds)
        sustained = self.window("cpu-pressure-history", "cpu", start, end)
        hits = sum(value >= cutoff for value in sustained.values)
        pressure = sustained.usable and hits >= len(sustained.values) * self.settings.cpu_pressure_fraction
        fraction_text = f"{hits}/{len(sustained.values)} valid samples met the threshold."
        if pressure:
            bound = threshold.model_copy(update={
                "description": f"Host CPU threshold in at least {self.settings.cpu_pressure_fraction:.0%} of valid samples."
            })
            self.add("cpu-sustained", "cpu", "Sustained host CPU pressure", current, ["latest"], bound, window=sustained,
                     limitation=f"{fraction_text} The latest reading may differ from the window pattern.")
            self.process_contributor("cpu-sustained", "cpu", start=start)
        elif current.value >= cutoff:
            self.add("cpu-high", "cpu", "High CPU utilization at the latest sample", current, ["latest"], threshold,
                     window=sustained, limitation="A single high reading does not establish sustained pressure.")
            self.process_contributor("cpu-high", "cpu")
        if not sustained.usable:
            self.add("cpu-pressure-unassessed", "cpu", "Sustained CPU pressure is unassessed", current, ["latest"], threshold,
                     window=sustained, insufficient=True, limitation="Continuous coverage is required to assess sustained CPU pressure.")
        if pressure:
            return
        # A peak needs a valid lower sample on each side within the same contiguous collector run.
        span = end - timedelta(seconds=300)
        run = self.data.unified.monitoring.active
        if not run or self.data.history_capped:
            return
        rows = [row for row in self.data.history if max(span, run.start_utc) <= row.timestamp_utc <= end]
        if len({row.timestamp_utc for row in rows}) != len(rows):
            return
        for a, b, c in reversed(list(zip(rows, rows[1:], rows[2:]))):
            if max((b.timestamp_utc - a.timestamp_utc).total_seconds(),
                   (c.timestamp_utc - b.timestamp_utc).total_seconds()) > 1.5 * self.data.interval:
                continue
            first, peak, last = (observation("cpu", row, self.data.now, self.data.interval) for row in (a, b, c))
            if (first.value is not None and peak.value is not None and last.value is not None
                    and first.value < cutoff <= peak.value and last.value < cutoff):
                context = self.window("cpu-spike-history", "cpu", a.timestamp_utc, c.timestamp_utc)
                self.add("cpu-spike", "cpu", "Recent isolated CPU spike", peak, [], threshold, window=context,
                         limitation="The adjacent readings were below the threshold. Activity between samples is unknown.")
                break

    def memory(self) -> None:
        current = self.observations["memory"]
        if (current.freshness == "current" and current.value is not None
                and current.value >= self.settings.memory_high_pct and current.observed_utc is not None):
            end = current.observed_utc
            context = self.window("memory-pressure-history", "memory", end - timedelta(minutes=2), end)
            self.add("memory-high", "memory", "High memory utilization", current, ["latest"],
                     Threshold(operator="at_least", value=self.settings.memory_high_pct, unit="percent",
                               description="Host RAM utilization."),
                     window=context,
                     limitation="Host usage includes memory outside the visible processes. A high value does not establish a leak.")
            self.process_contributor("memory-high", "memory")
        self._trend("memory_used", "memory", self.settings.memory_trend_seconds, self.settings.memory_growth_bytes)

    def storage(self) -> None:
        current = self.observations["storage_free"]
        growth = self._trend("storage_used", "storage", self.settings.storage_trend_seconds, self.settings.storage_growth_bytes)
        total = capacity(self.data.latest, "disk") if self.data.latest else None
        if current.freshness != "current" or current.value is None or total is None:
            return
        cutoff = total * self.settings.storage_free_pct / 100
        if current.value <= cutoff:
            self.add("storage-low", "storage", "Low available storage", current, ["latest", "storage-growth-history"],
                     Threshold(operator="at_most", value=cutoff, unit="bytes",
                               description=f"{self.settings.storage_free_pct:g}% of the measured system volume capacity."),
                     limitation="Only the system volume was measured. File-level attribution and exhaustion timing are unavailable.")
            trend = next((item for item in self.findings if item.id == "storage-growth-unassessed"), None)
            self.contributors.append(Contributor(
                finding_id="storage-low", strength="supported" if growth else "insufficient_evidence",
                explanation="Increasing used space accompanies low available capacity." if growth
                else "Available evidence does not establish what consumed the space.",
                evidence_ids=["latest", "storage-growth-history"],
                contradictions=[] if growth or trend else ["The assessed recent window did not meet the growth rule."],
                alternatives=["Existing files, update caches, or temporary data may account for used capacity."],
                missing_information=["File-level activity and storage history outside the assessed window."],
            ))

    def network(self) -> None:
        for metric, label in (("network_rx", "Download"), ("network_tx", "Upload")):
            current = self.observations[metric]
            end = current.observed_utc
            if end is None or current.value is None or current.freshness != "current":
                continue
            middle = end - timedelta(seconds=self.settings.network_recent_seconds)
            start = middle - timedelta(seconds=self.settings.network_baseline_seconds)
            baseline = self.window(metric + "-baseline", metric, start, middle - timedelta(microseconds=1))
            recent = self.window(metric + "-recent", metric, middle, end)
            stats = distribution(baseline.values) if baseline.usable else None
            self.sources[recent.source.id] = recent.source
            relative = stats.p95 * self.settings.network_p95_factor if stats else None
            if relative is None or not math.isfinite(relative) or not recent.usable or recent.context.median is None:
                self.add(metric + "-unassessed", "network", f"{label} comparison is unassessed", current,
                         ["latest", recent.source.id], window=baseline, insufficient=True,
                         limitation="A valid earlier reference and a separate recent window are required. " + recent.context.detail)
                continue
            threshold = Threshold(
                operator="at_least", value=max(self.settings.network_min_bytes_per_second, relative),
                unit="bytes_per_second", description="Greater of the configured floor or the multiplier times the preceding P95.",
            )
            if current.value >= threshold.value and recent.context.median >= threshold.value:
                self.add(metric + "-high", "network", f"Elevated host {label.lower()} activity", current,
                         ["latest", recent.source.id], threshold, window=baseline,
                         limitation=f"The recent median was {recent.context.median:,.0f} B/s across "
                         f"{recent.context.valid_samples} valid samples. Earlier P95 was {stats.p95:,.0f} B/s. "
                         "Interface link capacity and traffic ownership are unknown.")
                self.contributors.append(Contributor(
                    finding_id=metric + "-high", explanation="Host traffic increased relative to the earlier local window.",
                    strength="limited", evidence_ids=["latest", recent.source.id, baseline.source.id],
                    alternatives=["Downloads, backups, updates, or other active transfers could explain the change."],
                    missing_information=["Per-process traffic, destinations, and usable interface capacity."],
                ))

    def process_candidates(self, resource: str) -> list[ProcessReading]:
        processes = self.data.processes.processes
        if resource == "cpu":
            return [row for row in processes if row.cpu_pct_one_core is not None
                    and row.cpu_pct_one_core >= self.settings.process_cpu_pct_one_core][:3]
        total = capacity(self.data.latest, "ram") if self.data.latest else None
        if total is None:
            return []
        return sorted((row for row in processes if row.rss_bytes is not None
                       and row.rss_bytes >= total * self.settings.process_memory_fraction),
                      key=lambda row: (-(row.rss_bytes or 0), row.pid))[:3]

    def process_aligned(self, start: datetime | None = None) -> bool:
        snapshot, latest = self.data.processes, self.data.latest
        return (snapshot.freshness == "current" and snapshot.observation_utc is not None and latest is not None
                and 0 <= (latest.timestamp_utc - snapshot.observation_utc).total_seconds() <= self.data.process_interval
                and (start is None or snapshot.observation_utc >= start))

    def process_contributor(self, finding_id: str, resource: str, *, start: datetime | None = None) -> None:
        snapshot = self.data.processes
        aligned = self.process_aligned(start)
        candidates = self.process_candidates(resource) if aligned else []
        self.contributors.append(Contributor(
            finding_id=finding_id, strength="limited" if candidates else "insufficient_evidence",
            explanation="Resource-intensive processes were present in the nearby snapshot." if candidates
            else "The available process snapshot provides insufficient attribution evidence.",
            evidence_ids=["latest", "processes"],
            contradictions=["No visible process met the resource threshold in the aligned snapshot."]
            if aligned and snapshot.quality == "valid" and not candidates else [],
            alternatives=["Activity outside the captured process rows or time window may contribute."],
            missing_information=["Historical process samples and measurements establishing cause.",
                                 *([] if aligned else ["A current process snapshot aligned with the host observation."])],
            processes=candidates,
        ))

    def processes(self) -> None:
        snap, latest = self.data.processes, self.data.latest
        if (not self.process_aligned() or snap.quality == "unavailable" or not latest or snap.observation_utc is None
                or self.data.unified.telemetry_state != "current"):
            return
        for resource in ("cpu", "memory"):
            candidates = self.process_candidates(resource)
            if not candidates:
                continue
            first = candidates[0]
            total = capacity(latest, "ram")
            is_cpu = resource == "cpu"
            if not is_cpu and total is None:
                continue
            unit = "percent_one_core" if is_cpu else "bytes"
            limit = self.settings.process_cpu_pct_one_core if is_cpu else (total or 0) * self.settings.process_memory_fraction
            key = f"process-{resource}"
            observed = Observation(
                metric="process_cpu" if is_cpu else "process_rss", value=first.cpu_pct_one_core if is_cpu else first.rss_bytes,
                unit=unit, observed_utc=snap.observation_utc, freshness=snap.freshness, quality=snap.quality, flags=snap.flags,
            )
            self.add(key, "processes", f"Resource-intensive process snapshot ({resource})", observed, ["processes", "latest"],
                     Threshold(operator="at_least", value=limit, unit=unit,
                               description="Share of one logical CPU." if is_cpu else "Configured fraction of host RAM."),
                     limitation=snap.limitation)
            self.contributors.append(Contributor(
                finding_id=key, explanation="These rows met the resource threshold within the visible snapshot.",
                strength="limited", evidence_ids=["processes", "latest"], processes=candidates,
                missing_information=["Samples showing process activity before and after a reported problem."],
            ))

    def telemetry(self) -> None:
        latest = self.data.latest
        age = (self.data.now - latest.timestamp_utc).total_seconds() if latest else None
        state = freshness(latest.timestamp_utc if latest else None, self.data.now, self.data.interval)
        if state != "current":
            self.add("telemetry-stale" if latest else "telemetry-missing", "telemetry",
                     "Last host sample is stale" if latest else "Host telemetry is unavailable",
                     Observation(metric="sample_age", value=age, unit="seconds",
                                 observed_utc=latest.timestamp_utc if latest else None, freshness=state,
                                 quality="valid" if latest else "unavailable"), ["health", "latest"],
                     Threshold(operator="greater_than", value=3 * self.data.interval, unit="seconds",
                               description="Maximum sample age; timestamps ahead of the report clock are stale as well."),
                     insufficient=latest is None, limitation="Live resource pressure cannot be evaluated from missing or stale data.")
            return
        unavailable = [item.metric for item in self.observations.values() if item.value is None]
        if unavailable:
            self.add("telemetry-partial", "telemetry", "Some current measurements are unavailable",
                     self.observations[unavailable[0]], ["latest"], insufficient=True,
                     limitation="Unavailable or invalid fields: " + ", ".join(unavailable) + ".")
        if not self.process_aligned() or self.data.processes.quality == "unavailable":
            snap = self.data.processes
            self.add("process-unassessed", "processes", "Process activity is unassessed",
                     Observation(metric="process_cpu", value=None, unit="percent_one_core", observed_utc=snap.observation_utc,
                                 freshness=snap.freshness, quality=snap.quality, flags=snap.flags),
                     ["processes", "latest"], insufficient=True,
                     limitation="A current process snapshot must align with the host sample. " + snap.limitation)

    def collector(self) -> None:
        report = self.data.collector
        if not self.data.worker_running:
            self.add("collector-stopped", "collector", "Collector worker is stopped",
                     Observation(metric="collector_duration_p95", value=None, unit="milliseconds",
                                 observed_utc=self.data.now, freshness="current", quality="unavailable"),
                     ["health"], limitation="Worker state does not establish why sampling stopped.")
            return
        state = freshness(report.end_utc, self.data.now, self.data.interval)
        limit = self.data.interval * 1000
        timing = report.collector_wall_ms
        p95 = timing.p95 if timing and valid_measurement("wall_ms", timing.p95) else None
        for metric, value, unit in (
            ("collector_duration_p95", p95, "milliseconds"),
            ("collector_duration_median", timing.median if timing else None, "milliseconds"),
            ("collector_scan_median", report.stage_wall_ms["process_enumeration"].median
             if "process_enumeration" in report.stage_wall_ms else None, "milliseconds"),
            ("collector_interval_median", report.intervals_seconds.median if report.intervals_seconds else None, "seconds"),
        ):
            value = value if valid_measurement("collector_reading", value) else None
            quality = "unavailable" if value is None else "insufficient" if report.successful_samples < 10 else "valid"
            self.collector_observations.append(Observation(metric=metric, value=value, unit=unit,
                                                          observed_utc=report.end_utc, freshness=state, quality=quality))
        if report.successful_samples < 10 or state != "current" or p95 is None:
            self.add("collector-unassessed", "collector", "Collector timing is unassessed",
                     Observation(metric="collector_duration_p95", value=p95, unit="milliseconds", observed_utc=report.end_utc,
                                 freshness=state, quality="insufficient" if p95 is not None else "unavailable"),
                     ["collector", "health"], insufficient=True,
                     limitation="A current rolling window with at least ten successful collections is required.")
        elif p95 >= limit:
            self.add("collector-budget", "collector", "Collector timing reaches the sample interval",
                     Observation(metric="collector_duration_p95", value=p95, unit="milliseconds", observed_utc=report.end_utc,
                                 freshness=state, quality="valid"), ["collector"],
                     Threshold(operator="at_least", value=limit, unit="milliseconds", description="Configured host sample interval."),
                     limitation="This comparison uses rolling collector duration. It cannot establish sustained overhead or the cause of a gap.")


def recommend(findings: list[Finding]) -> list[Recommendation]:
    actions = {
        "cpu-high": ("Review CPU use in Windows Task Manager.", "Check whether current work accounts for CPU pressure.",
                     "The snapshot is brief. Save work before closing applications you recognize."),
        "cpu-sustained": ("Review sustained CPU use in Windows Task Manager.", "Identify applications using CPU during the workload.",
                          "Processes can change between samples. Save work before closing applications you recognize."),
        "cpu-spike": ("Observe whether CPU spikes recur during the same workload.", "Distinguish recurring pressure from brief activity.",
                      "Sub-sample spikes and historical process activity are unavailable."),
        "memory-high": ("Review application memory use in Windows Task Manager.", "Find workloads to review before changing them.",
                        "Shared memory can appear in multiple rows. Save work before closing applications you recognize."),
        "memory-growth": ("Observe memory during a repeat of the same workload.", "Check whether the growth pattern repeats.",
                          "Workload changes and caching can also increase memory use."),
        "storage-low": ("Review storage categories in Windows Settings.", "Identify which categories are using the system volume.",
                        "Review ownership and backups before taking any cleanup action."),
        "storage-growth": ("Review Windows Storage settings and downloads you recognize.", "Check what coincides with the recent growth.",
                           "Aggregate volume readings cannot identify individual files."),
        "network_rx-high": ("Review active downloads and Windows network usage manually.", "Check whether expected transfers explain the host activity.",
                            "Host telemetry cannot identify an application or destination."),
        "network_tx-high": ("Review active uploads and Windows network usage manually.", "Check whether expected transfers explain the host activity.",
                            "Host telemetry cannot identify an application or destination."),
        "process-cpu": ("Review the listed processes in Windows Task Manager.", "Confirm CPU use before changing the workload.",
                        "A snapshot is transient. Save work before closing applications you recognize."),
        "process-memory": ("Review application memory use in Windows Task Manager.", "Compare the visible processes with the full memory list.",
                           "The telemetry snapshot is CPU-ranked and shared memory can appear in multiple rows."),
        "telemetry-stale": ("Check the local collector status and refresh after new samples arrive.", "Restore current evidence for resource assessment.",
                            "The last recorded sample cannot explain current resource use."),
        "collector-stopped": ("Review the local backend status and logs manually.", "Identify where collection stopped.",
                              "The diagnostic does not establish the underlying reason."),
        "collector-budget": ("Review collector timing during a longer representative workload.", "Check whether slow collection consistently uses the sample budget.",
                             "The current timing window can be affected by a short workload."),
    }
    results = []
    collected_more = False
    for finding in findings:
        action = actions.get(finding.id)
        if action is None and finding.status == "insufficient_evidence" and not collected_more:
            action = ("Collect additional telemetry with TRION running.",
                      "Provide enough current, continuous readings for the unassessed condition.",
                      "Some measurements depend on workload and Windows sensor availability.")
            collected_more = True
        if action is not None:
            results.append(Recommendation(finding_id=finding.id, action=action[0], reason=finding.title + ".",
                                          expected_benefit=action[1], limitation=action[2]))
    return results
