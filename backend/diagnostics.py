"""Read-only diagnostic tools shared by FastAPI and future agent adapters."""
import time
from collections import OrderedDict
from collections.abc import Callable
from datetime import datetime, timedelta
from threading import Lock
from uuid import NAMESPACE_URL, UUID, uuid5

from backend.diagnostic_evidence import (
    MAX_ROWS, METRICS, TICK, DiagnosticEvidence, capacity, freshness, history_reference, observation, process_snapshot,
)
from backend.diagnostic_models import (
    CATEGORIES, DiagnosticReport, DiagnosticSettings, HistoryEvidence, HistoryRequest, Metric, Point,
    ProcessEvidence, ProcessesRequest, RecommendationReport, ReportRequest,
)
from backend.diagnostic_rules import DiagnosticRules, recommend
from backend.intelligence_integration import IntegrationService, ModelReadiness
from backend.performance import CollectorPerformanceReport

OBSERVATIONS_BY_SCOPE: dict[str, tuple[Metric, ...]] = {
    "cpu": ("cpu",),
    "memory": ("memory", "memory_used"),
    "storage": ("storage_free", "storage_used"),
    "network": ("network_rx", "network_tx"),
    "processes": ("cpu", "memory"),
    "collector": (),
}


class DiagnosticTools:
    def __init__(
        self, integration: IntegrationService, run_id: int, collector: Callable[[], CollectorPerformanceReport],
        worker_running: Callable[[], bool], process_interval: float, settings: DiagnosticSettings,
        *, monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._integration = integration
        self._run_id = run_id
        self._collector = collector
        self._worker_running = worker_running
        self._process_interval = process_interval
        self._settings = settings
        self._monotonic = monotonic
        self._lock = Lock()
        self._cache: tuple[float, DiagnosticEvidence] | None = None
        self._reports: OrderedDict[UUID, DiagnosticReport] = OrderedDict()

    def captured_report(self, identifier: UUID, now: datetime) -> DiagnosticReport | None:
        with self._lock:
            report = self._reports.get(identifier)
            if report and timedelta(0) <= now - report.created_utc <= timedelta(minutes=30):
                return report.model_copy(deep=True)
        return None

    def _capture(self) -> DiagnosticEvidence:
        with self._lock:
            now = self._monotonic()
            running = self._worker_running()
            if self._cache:
                expires, previous = self._cache
                if now < expires and previous.worker_running == running:
                    return previous
            integration = self._integration
            summary = integration.unified(self._run_id)
            repository = integration.repository
            latest = summary.latest
            samples = repository.history(latest.timestamp_utc - timedelta(hours=1), latest.timestamp_utc + TICK,
                                         MAX_ROWS + 1) if latest and latest.timestamp_utc <= summary.as_of_utc else []
            result = DiagnosticEvidence(
                unified=summary, history=tuple(samples[:MAX_ROWS]), history_capped=len(samples) > MAX_ROWS,
                processes=process_snapshot(repository.latest_processes(), summary.as_of_utc, self._process_interval),
                collector=self._collector(), worker_running=running,
                interval=integration.interval, process_interval=self._process_interval,
            )
            self._cache = (now + min(5, integration.interval), result)
            return result

    def get_current_status(self) -> DiagnosticReport:
        return self.generate_report(ReportRequest())

    def get_resource_history(self, request: HistoryRequest) -> HistoryEvidence:
        evidence = self._capture()
        latest = evidence.latest
        end = min(latest.timestamp_utc, evidence.now) if latest else evidence.now
        start = end - timedelta(seconds=request.seconds)
        readings = {
            sample.timestamp_utc: observation(request.metric, sample, evidence.now, evidence.interval)
            for sample in reversed(evidence.history) if start <= sample.timestamp_utc <= end
        }
        points = [Point(observed_utc=stamp, value=readings[stamp].value)
                  for stamp in sorted(readings)[-request.limit:]]
        return HistoryEvidence(
            metric=request.metric, unit=METRICS[request.metric][0], points=points,
            source=history_reference("history", "Bounded historical observations", start, end, bool(points)),
            freshness=freshness(latest.timestamp_utc if latest else None, evidence.now, evidence.interval),
            truncated=evidence.history_capped or len(readings) > request.limit,
        )

    def get_resource_intensive_processes(self, request: ProcessesRequest) -> ProcessEvidence:
        snapshot = self._capture().processes
        return snapshot.model_copy(update={"processes": snapshot.processes[:request.limit]}, deep=True)

    def get_model_readiness(self) -> ModelReadiness:
        return self._capture().unified.readiness.model_copy(deep=True)

    def get_recommendations(self, request: ReportRequest) -> RecommendationReport:
        report = self.generate_report(request)
        return RecommendationReport(report_id=report.id, created_utc=report.created_utc,
                                    assessment=report.assessment, recommendations=report.recommendations)

    def generate_report(self, request: ReportRequest) -> DiagnosticReport:
        evidence = self._capture()
        rules = DiagnosticRules(evidence, self._settings)
        scope = request.scope
        # Telemetry state is relevant to every assessment. A resource-specific report only runs its own resource rules.
        for category in CATEGORIES:
            if category != "general" and (scope in ("general", category) or category == "telemetry"):
                getattr(rules, category)()
        findings = [finding for finding in rules.findings if scope == "general" or finding.category in (scope, "telemetry")]
        ids = {finding.id for finding in findings}
        contributors = [item for item in rules.contributors if item.finding_id in ids]
        evidence_ids = {"latest", *(item for finding in findings for item in finding.evidence_ids),
                        *(item for factor in contributors for item in factor.evidence_ids)}
        if scope in ("general", "processes", "cpu", "memory"):
            evidence_ids.add("processes")
        if scope in ("general", "collector"):
            evidence_ids.update(("health", "collector"))
        observations = [item for metric, item in rules.observations.items()
                        if scope not in OBSERVATIONS_BY_SCOPE or metric in OBSERVATIONS_BY_SCOPE[scope]]
        observations.extend(rules.collector_observations)
        missing = [item.title for item in findings if item.status == "insufficient_evidence"]
        missing.extend(item.title for item in findings if item.id in ("telemetry-stale", "collector-stopped"))
        if evidence.processes.quality == "partial" and "processes" in evidence_ids:
            missing.append("The captured process snapshot is partial.")
        supported = any(item.status == "observed" and item.category not in ("telemetry",) for item in findings)
        available_ram = None
        if scope == "memory" and evidence.latest and rules.observations["memory_used"].freshness == "current":
            total = capacity(evidence.latest, "ram")
            used = evidence.latest.ram_used_bytes
            if total is not None and used is not None:
                available_ram = total - used
        report = DiagnosticReport(
            available_ram_bytes=available_ram,
            id=UUID(int=0), created_utc=evidence.now, scope=scope, observations=observations, findings=findings,
            evidence=[source for source in rules.sources.values() if source.id in evidence_ids], contributors=contributors,
            recommendations=recommend(findings),
            assessment="conditions_observed" if supported else "insufficient_evidence" if missing else "no_supported_pressure",
            processes=evidence.processes if "processes" in evidence_ids
            else ProcessEvidence(observation_utc=None, freshness="unavailable", quality="unavailable"),
            model_readiness=evidence.unified.readiness,
            research_sources={key: value for key, value in evidence.unified.sources.items()
                              if key in ("statistical", "isolation", "forecasts", "drift", "comparison", "forecast_evaluation")},
            missing_evidence=missing,
            limitations=[
                "Findings describe measured Windows resource conditions. Unobserved conditions may still be present.",
                "A resource or process correlation does not establish cause. Historical freezes need independent event evidence.",
                "Experimental model comparisons and preliminary forecasts are research context only. Rules do not use them.",
                *evidence.unified.limitations,
            ],
        )
        payload = report.model_dump_json() + self._settings.model_dump_json()
        report = report.model_copy(update={"id": uuid5(NAMESPACE_URL, "trion:diagnostics:v1:" + payload)})
        with self._lock:
            self._reports[report.id] = report.model_copy(deep=True)
            self._reports.move_to_end(report.id)
            while len(self._reports) > 32:
                self._reports.popitem(last=False)
        return report
