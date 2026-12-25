"""Read-only evidence composition shared by dashboard and future diagnostics."""
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field

from agent.models import HostSample
from backend.baseline_models import BaselineArtifact
from backend.baselines import ArtifactStore, ArtifactUnavailable
from backend.evaluation_models import AnomalyComparison, DriftAssessment, EvaluationReport, ForecastComparison
from backend.evaluation_profile import PerformanceRun, profile_path
from backend.evaluation_store import EvaluationStore
from backend.features import TICK
from backend.forecast_models import ForecastCandidate
from backend.forecast_store import ForecastStore
from backend.intelligence_models import DatasetSummary, QualityReport, ReadinessReport
from backend.intelligence_service import AnalysisBusy, IntelligenceService
from backend.ml_store import ModelStore
from backend.ml_models import ModelCandidate
from backend.performance import CollectorPerformanceReport
from backend.sessions import MonitoringRun, SessionRepository
from backend.storage import SQLiteRepository

ROOT = "/api/v1/intelligence"


class EvidenceReference(BaseModel):
    endpoint: str
    available: bool
    captured_utc: AwareDatetime | None = None
    version: UUID | None = None


class HorizonReadiness(BaseModel):
    horizon_seconds: int
    preliminary: bool
    formally_ready: bool
    test_forecasts: int


class ReadinessEntry(BaseModel):
    key: str
    pipeline_available: Literal[True] = True
    candidate_version: UUID | None
    preliminary_evaluation: bool
    formally_ready: bool
    operational_active: Literal[False] = False
    blockers: list[str]
    horizons: list[HorizonReadiness] = Field(default_factory=list)


class ModelReadiness(BaseModel):
    quality: ReadinessReport | None
    models: list[ReadinessEntry]


class MonitoringEvidence(BaseModel):
    period_start_utc: AwareDatetime
    active: MonitoringRun | None
    recorded_runs: int
    unclosed_runs: int
    owner_sessions_returned: int
    active_owner_category: str | None
    truncated: bool


class UnifiedIntelligence(BaseModel):
    as_of_utc: AwareDatetime
    latest: HostSample | None
    telemetry_state: Literal["current", "stale", "unavailable"]
    dataset: DatasetSummary | None
    quality: QualityReport | None
    monitoring: MonitoringEvidence
    readiness: ModelReadiness
    sources: dict[str, EvidenceReference]
    limitations: list[str]


class ComparisonEvidence(BaseModel):
    evaluation: EvidenceReference
    start_utc: AwareDatetime | None
    end_utc: AwareDatetime | None
    fresh_rows: int
    baseline_version: UUID | None
    isolation_version: UUID | None
    statistical_threshold: float | None
    forest_threshold: float | None
    cohorts: list[AnomalyComparison]
    limitations: list[str]


class ForecastEvidence(BaseModel):
    evaluation: EvidenceReference
    start_utc: AwareDatetime | None
    calibration_end_utc: AwareDatetime | None
    end_utc: AwareDatetime | None
    candidate_version: UUID | None
    comparisons: list[ForecastComparison]
    limitations: list[str]


class PerformanceEvidence(BaseModel):
    rolling: CollectorPerformanceReport
    run: PerformanceRun | None
    anomaly_inference: list[AnomalyComparison]


def reference(endpoint: str, artifact: EvaluationReport | None, available: bool) -> EvidenceReference:
    return EvidenceReference(endpoint=ROOT + endpoint, available=available,
                             captured_utc=artifact.created_utc if artifact else None, version=artifact.version if artifact else None)


class IntegrationService:
    def __init__(
        self, repository: SQLiteRepository, quality: IntelligenceService, clock: Callable[[], datetime], interval: float,
    ) -> None:
        self.repository = repository
        self.quality = quality
        self.clock = clock
        self.interval = interval
        self.sessions = SessionRepository(repository)
        self.evaluations = EvaluationStore(repository.path)
        self.baselines = ArtifactStore(repository.path.parent / (repository.path.stem + "-baselines"))
        self.isolation = ModelStore(repository.path)
        self.forecasts = ForecastStore(repository.path)

    def unified(self, run_id: int) -> UnifiedIntelligence:
        now = self.clock()
        latest = self.repository.latest()
        age = (now - latest.timestamp_utc).total_seconds() if latest else None
        state = "unavailable" if age is None else "current" if 0 <= age <= 3 * self.interval else "stale"
        limitations = []
        try:
            report = self.quality.report(14)
        except AnalysisBusy:
            report = None
            limitations.append("The data quality report is temporarily busy.")
        evaluation = self._optional(self.evaluations.latest, limitations, "Offline evaluation")
        baseline = self._optional(self.baselines.latest, limitations, "Statistical candidate")
        model = self._optional(self.isolation.latest, limitations, "Isolation Forest candidate")
        forecast = self._optional(self.forecasts.latest, limitations, "Forecast candidate")
        current_readiness = report.readiness if report else None
        readiness = self._readiness(current_readiness, evaluation, baseline, model, forecast)
        start = now - timedelta(hours=24)
        workloads, runs, capped = self.sessions.context_windows(start, now + TICK)
        active = next((item for item in runs if item.id == run_id), None)
        owner = next((item for item in reversed(workloads) if item.end_utc is None), None)
        sources = {
            "telemetry": EvidenceReference(endpoint="/api/v1/metrics/latest", available=latest is not None,
                                           captured_utc=latest.timestamp_utc if latest else None),
            "data_quality": EvidenceReference(endpoint=ROOT + "/report?days=14", available=report is not None,
                                              captured_utc=report.dataset.window_end_utc if report else None),
            "statistical": EvidenceReference(endpoint=ROOT + "/baselines", available=baseline is not None,
                                              version=baseline.version if baseline else None,
                                              captured_utc=baseline.created_at_utc if baseline else None),
            "isolation": EvidenceReference(endpoint=ROOT + "/models", available=model is not None,
                                            version=model.version if model else None,
                                            captured_utc=model.created_at_utc if model else None),
            "forecasts": EvidenceReference(endpoint="/api/v1/forecasts", available=forecast is not None,
                                            version=forecast.version if forecast else None,
                                            captured_utc=forecast.created_at_utc if forecast else None),
            "drift": reference("/drift", evaluation, bool(evaluation and evaluation.drift.columns)),
            "comparison": reference("/comparison", evaluation, bool(evaluation and any(
                item.results.forest_scores is not None for item in evaluation.anomaly
            ))),
            "forecast_evaluation": reference("/forecast-evaluation", evaluation, bool(evaluation and any(
                item.test_count for item in evaluation.forecasts
            ))),
        }
        return UnifiedIntelligence(
            as_of_utc=now, latest=latest, telemetry_state=state, dataset=report.dataset if report else None,
            quality=report.quality if report else None, readiness=readiness, sources=sources, limitations=limitations,
            monitoring=MonitoringEvidence(period_start_utc=start, active=active, recorded_runs=len(runs),
                                           unclosed_runs=sum(item.stop_utc is None and item.id != run_id for item in runs),
                                           owner_sessions_returned=len(workloads),
                                           active_owner_category=owner.category if owner else None, truncated=capped),
        )

    @staticmethod
    def _optional[T](reader: Callable[[], T | None], limitations: list[str], label: str) -> T | None:
        try:
            return reader()
        except ArtifactUnavailable:
            limitations.append(label + " could not be verified.")
            return None

    @staticmethod
    def _readiness(
        quality: ReadinessReport | None, evaluation: EvaluationReport | None, baseline: BaselineArtifact | None,
        model: ModelCandidate | None, forecast: ForecastCandidate | None,
    ) -> ModelReadiness:
        gate = quality is not None and quality.state == "ready_for_baseline"
        quality_blockers = [f"{item.label} · {item.detail}" for item in quality.checks if not item.met] if quality else [
            "Current data quality evidence is unavailable."
        ]
        paired = bool(evaluation and any(item.results.forest_scores is not None for item in evaluation.anomaly))
        entries = []
        for key, candidate, linked in (
            ("statistical", baseline, bool(evaluation and baseline and evaluation.baseline_version == baseline.version)),
            ("isolation", model, bool(evaluation and model and evaluation.isolation_version == model.version)),
        ):
            preliminary = paired and linked
            if candidate is not None:
                if key == "statistical":
                    preliminary |= any(item.test.row_max_abs_score or item.validation.row_max_abs_score for item in candidate.evaluations)
                else:
                    preliminary |= any(item.test.forest_scores or item.validation.forest_scores for item in candidate.comparisons)
            blockers = list(quality_blockers)
            if candidate is None:
                blockers.append("A candidate artifact is unavailable.")
            elif key == "statistical" and not candidate.profiles:
                blockers.append("The statistical candidate has no usable profile.")
            elif key == "statistical" and candidate.profiles:
                blockers.extend(candidate.blockers)
            elif key == "isolation":
                blockers.extend(candidate.blockers)
            if not (paired and linked):
                blockers.append("A scoreable fresh paired cohort for this version is unavailable.")
            entries.append(ReadinessEntry(
                key=key, candidate_version=candidate.version if candidate else None,
                preliminary_evaluation=bool(preliminary),
                formally_ready=bool(gate and candidate and candidate.evaluation_ready and paired and linked),
                blockers=list(dict.fromkeys(blockers)),
            ))
        for resource in ("cpu", "ram", "storage"):
            current = [item for item in forecast.forecasts if item.resource == resource] if forecast else []
            fresh = {item.horizon_seconds: item for item in evaluation.forecasts if item.resource == resource} if (
                forecast and evaluation and evaluation.forecast_version == forecast.version
            ) else {}
            horizons = []
            for item in current:
                newer = fresh.get(item.horizon_seconds)
                historical_count = next((part.forecasts for part in item.evaluation if part.stage == "test"), 0)
                count = newer.test_count if newer else historical_count
                horizons.append(HorizonReadiness(
                    horizon_seconds=item.horizon_seconds, test_forecasts=count,
                    preliminary=bool(count or any(part.forecasts for part in item.evaluation)),
                    formally_ready=bool(gate and item.evaluation_ready and newer and newer.formal_ready),
                ))
            blockers = list(quality_blockers)
            if not current:
                blockers.append("A forecast candidate for this resource is unavailable.")
            elif not all(item.formally_ready for item in horizons):
                blockers.append("Fresh per-horizon evaluation and uncertainty calibration are incomplete.")
            entries.append(ReadinessEntry(
                key=resource, candidate_version=forecast.version if current and forecast else None,
                preliminary_evaluation=any(item.preliminary for item in horizons),
                formally_ready=bool(horizons) and all(item.formally_ready for item in horizons),
                horizons=horizons, blockers=blockers,
            ))
        return ModelReadiness(quality=quality, models=entries)

    def drift(self) -> DriftAssessment | None:
        report = self.evaluations.latest()
        return report.drift if report else None

    def comparison(self) -> ComparisonEvidence:
        report = self.evaluations.latest()
        scored = bool(report and any(item.results.forest_scores is not None for item in report.anomaly))
        return ComparisonEvidence(
            evaluation=reference("/comparison", report, scored),
            start_utc=report.fresh_start_utc if report else None, end_utc=report.examined_through_utc if report else None,
            fresh_rows=report.raw_fresh_rows if report else 0, baseline_version=report.baseline_version if report else None,
            isolation_version=report.isolation_version if report else None,
            statistical_threshold=report.statistical_threshold if report else None,
            forest_threshold=report.forest_threshold if report else None,
            cohorts=report.anomaly if report else [],
            limitations=report.limitations if report else ["No offline evaluation has been recorded."],
        )

    def forecast_evaluation(self) -> ForecastEvidence:
        report = self.evaluations.latest()
        return ForecastEvidence(
            evaluation=reference("/forecast-evaluation", report, bool(report and any(item.test_count for item in report.forecasts))),
            start_utc=report.fresh_start_utc if report else None,
            calibration_end_utc=report.forecast_calibration_end_utc if report else None,
            end_utc=report.examined_through_utc if report else None,
            candidate_version=report.forecast_version if report else None,
            comparisons=report.forecasts if report else [],
            limitations=report.limitations if report else ["No offline evaluation has been recorded."],
        )

    def performance(self, rolling: CollectorPerformanceReport) -> PerformanceEvidence:
        try:
            with profile_path(self.repository.path).open("rb") as stream:
                run = PerformanceRun.model_validate_json(stream.read(100_001))
        except FileNotFoundError:
            run = None
        except (ValueError, OSError) as error:
            raise ArtifactUnavailable from error
        report = self.evaluations.latest()
        return PerformanceEvidence(rolling=rolling, run=run, anomaly_inference=report.anomaly if report else [])
