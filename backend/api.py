import asyncio
import os
import logging
import sqlite3
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from typing import Annotated
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, Field
from starlette.requests import Request

from agent.collector import TOP_PROCESS_LIMIT, WindowsCollector, utc_now
from agent.models import HostSample, ProcessSample
from backend.assistant import Assistant, AssistantBusy
from backend.assistant_models import Activity, AssistantSettings, ControlRequest, Conversation, ProviderStatus, UserMessage
from backend.assistant_tools import TOOLS, ToolRegistry
from backend.baseline_models import BaselineArtifact, BaselineComparison, BaselineRequest, BaselineSummary
from backend.baselines import ArtifactUnavailable, BaselineService
from backend.diagnostic_models import CATEGORIES, Category, DiagnosticReport, DiagnosticSettings, RecommendationReport, ReportRequest, Scope
from backend.diagnostics import DiagnosticTools
from backend.evaluation_models import DriftAssessment
from backend.features import DEFAULT_WINDOWS, PreparationSummary, validate_windows
from backend.forecast_models import ForecastCandidate, ForecastHistory, ForecastInventory, ForecastRequest, HorizonForecast, StorageOutlook
from backend.forecast_service import ForecastService
from backend.intelligence_models import IntelligenceReport, ReadinessCriteria
from backend.intelligence_integration import (
    ComparisonEvidence, ForecastEvidence, IntegrationService, ModelReadiness, PerformanceEvidence, UnifiedIntelligence,
)
from backend.intelligence_service import MAX_REPORT_DAYS, AnalysisBusy, IntelligenceService
from backend.ml_models import ModelCandidate, ModelComparison, ModelEvidence, ModelInventory, TrainingRequest, TrainingUnavailable
from backend.ml_service import MLService
from backend.memory_access import issue_key
from backend.memory_api import authorize as authorize_memory, router as memory_router
from backend.memory_store import MemoryProblem, MemoryStore
from backend.system_memory import MemoryService
from backend.feedback import FeedbackService
from backend.feedback_api import router as feedback_router
from backend.desktop_actions import ActionEngine, ActionError, WindowsActions
from backend.desktop_api import router as desktop_router
from backend.desktop_voice import DesktopVoice
from backend.windows_speech import WindowsSpeech
from backend.request_limits import RequestBodyLimit
from backend.gateway_api import Runtime as GatewayRuntime, api_error as gateway_error, owner_routes as gateway_routes
from backend.gateway_models import GatewayError
from backend.gateway_service import Gateway
from backend.gateway_store import GatewayStore
from backend.activity_api import activity_routes
from backend.activity_events import publish
from backend.activity_store import ActivityStore
from backend.integration_api import integration_routes
from backend.integration_registry import Discovery
from backend.integration_service import Integrations
from backend.live_api import live_routes
from backend.computer_api import computer_routes
from backend.automation_api import automation_routes
from backend.live_service import Live
from backend.vision_api import vision_routes
from backend.vault import Vault, VaultError
from backend.vault_api import secure_storage_error, vault_error, vault_routes
from backend.vault_secure import DpapiStore, SecureStorageError
from backend.performance import CollectorPerformance, CollectorPerformanceReport
from backend.preparation import PreparationService
from backend.sampling import collector_lock, sample_until_stopped
from backend.sessions import (
    SessionRepository, WorkloadConflict, WorkloadEnd, WorkloadHistory, WorkloadSession, WorkloadStart,
)
from backend.storage import SQLiteRepository

DEFAULT_DATABASE = Path(__file__).resolve().parent.parent / "data" / "telemetry.sqlite3"
MAX_HISTORY_DAYS = 14
MAX_HISTORY_ROWS = 1_000


class Settings(BaseModel):
    database_path: Path = DEFAULT_DATABASE
    sample_interval_seconds: float = Field(default=5, ge=1, le=3_600)
    process_interval_seconds: float = Field(default=15, ge=1, le=3_600)
    retention_days: int = Field(default=14, ge=1, le=365)
    disk_volume: str = Field(pattern=r"^[A-Za-z]:\\$")
    readiness: ReadinessCriteria = Field(default_factory=ReadinessCriteria)
    diagnostics: DiagnosticSettings = Field(default_factory=DiagnosticSettings)
    assistant: AssistantSettings = Field(default_factory=AssistantSettings)


class HealthReading(BaseModel):
    status: str
    last_sample_at_utc: datetime | None
    sample_interval_seconds: float


class LatestReading(BaseModel):
    sample: HostSample
    stale: bool


class HistoryReading(BaseModel):
    samples: list[HostSample]
    truncated: bool


class TopProcessesReading(BaseModel):
    timestamp_utc: datetime
    stale: bool
    quality_flags: list[str]
    processes: list[ProcessSample]
    sample_interval_seconds: float


def create_app(
    settings: Settings | None = None,
    *,
    collect: Callable[[], tuple[HostSample, list[ProcessSample]]] | None = None,
    clock: Callable[[], datetime] = utc_now,
) -> FastAPI:
    if settings is None:
        settings = Settings(disk_volume=os.environ.get("SystemDrive", "") + "\\")
    config = settings
    repository = SQLiteRepository(config.database_path.resolve())
    sessions = SessionRepository(repository)
    intelligence = IntelligenceService(repository, clock, config.sample_interval_seconds, config.readiness)
    preparation = PreparationService(repository, clock, config.sample_interval_seconds)
    baselines = BaselineService(repository, clock, config.sample_interval_seconds, config.readiness)
    ml = MLService(repository, clock, config.sample_interval_seconds, config.readiness)
    forecasting = ForecastService(repository, clock, config.sample_interval_seconds, config.readiness)
    integration = IntegrationService(repository, intelligence, clock, config.sample_interval_seconds)
    process_interval = max(config.process_interval_seconds, config.sample_interval_seconds)
    retention = timedelta(days=config.retention_days)

    async def prune_memory(store: MemoryStore, activity: ActivityStore) -> None:
        while True:
            await asyncio.sleep(3600)
            try:
                await asyncio.to_thread(store.sweep, clock())
            except sqlite3.Error:
                logging.getLogger(__name__).warning("System Memory retention cleanup will retry.")
            try:
                await asyncio.to_thread(activity.sweep, clock())
            except sqlite3.Error:
                logging.getLogger(__name__).warning("Activity retention cleanup will retry.")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        stop = Event()
        performance = CollectorPerformance()
        with collector_lock(repository.path):
            now = clock()
            device_id = repository.initialize(now, now - retention)
            memory_store = MemoryStore(repository)
            memory_store.sweep(now)
            app.state.memory_key = issue_key(repository.path)
            app.state.activity = ActivityStore(repository)
            app.state.vault = Vault(repository, DpapiStore(repository.path.with_suffix(".vault")), clock)
            app.state.gateway = GatewayRuntime(Gateway(GatewayStore(repository), app.state.vault, clock))
            app.state.integrations = Integrations(app.state.gateway, Discovery.windows())
            try:
                await asyncio.to_thread(app.state.vault.cleanup)
            except (SecureStorageError, sqlite3.Error):
                logging.getLogger(__name__).warning("API Vault cleanup will retry.")
            run_id = sessions.start_monitoring(now, config.sample_interval_seconds)
            collect_sample = collect or WindowsCollector(
                config.disk_volume, clock=clock, process_interval_seconds=process_interval,
                profile=performance.record_stage,
            ).collect
            worker = asyncio.create_task(asyncio.to_thread(
                sample_until_stopped, stop, collect_sample, repository, device_id, clock,
                config.sample_interval_seconds, retention, performance, run_id,
            ))
            app.state.worker = worker
            publish(repository, clock(), "system", "collector_started")
            app.state.performance = performance
            app.state.run_id = run_id
            app.state.diagnostics = DiagnosticTools(
                integration, run_id, performance.report, lambda: not worker.done(), process_interval, config.diagnostics,
            )
            app.state.memory = MemoryService(memory_store, app.state.diagnostics)
            app.state.feedback = FeedbackService(app.state.memory, config.diagnostics.cpu_high_pct)
            app.state.assistant = Assistant(ToolRegistry(app.state.diagnostics), config.assistant, clock,
                                            memory=app.state.memory, feedback=app.state.feedback,
                                            activity=lambda kind, identity, status: publish(
                                                repository, clock(), "assistant", kind, request_id=str(identity), status=status))
            journal = repository.path.with_name(repository.path.stem + "-desktop-actions.json")
            actions = ActionEngine(WindowsActions(Path(__file__).resolve().parent.parent), clock, journal,
                                   activity=lambda identity, status: publish(repository, clock(), "windows", "action_state",
                                                                             request_id=str(identity), status=status))
            app.state.desktop = DesktopVoice(WindowsSpeech(), actions, app.state.assistant, clock)
            app.state.live = Live(app.state.desktop, app.state.gateway.gateway, clock)
            cleanup = asyncio.create_task(prune_memory(memory_store, app.state.activity))
            try:
                yield
            finally:
                stop.set()
                cleanup.cancel()
                try:
                    await asyncio.gather(cleanup, return_exceptions=True)
                    await app.state.live.close()
                    await app.state.gateway.close()
                    await app.state.desktop.close()
                    await app.state.assistant.close()
                    await worker
                finally:
                    sessions.stop_monitoring(run_id, clock())
                    publish(repository, clock(), "system", "collector_stopped")

    app = FastAPI(title="TRION AI", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.add_middleware(RequestBodyLimit)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"detail": {
                "code": "invalid_request",
                "message": "Check the endpoint parameters in /openapi.json.",
            }},
        )

    @app.exception_handler(sqlite3.Error)
    async def storage_unavailable(request: Request, error: sqlite3.Error) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={"detail": {"code": "storage_unavailable", "message": "Local storage is unavailable."}},
        )

    @app.exception_handler(ArtifactUnavailable)
    async def artifact_unavailable(request: Request, error: ArtifactUnavailable) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": {
            "code": "baseline_storage_unavailable", "message": "Local baseline storage is unavailable.",
        }})

    @app.exception_handler(AssistantBusy)
    async def assistant_busy(request: Request, error: AssistantBusy) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": {
            "code": "assistant_busy", "message": "A diagnostic request is already running. Wait or cancel it before retrying.",
        }})

    @app.exception_handler(MemoryProblem)
    async def memory_error(request: Request, error: MemoryProblem) -> JSONResponse:
        return JSONResponse(status_code=error.status, content={"detail": {"code": error.code, "message": error.detail}})

    def is_stale(timestamp: datetime, interval: float = config.sample_interval_seconds) -> bool:
        age = (clock() - timestamp).total_seconds()
        return age < 0 or age > 3 * interval

    def no_samples() -> HTTPException:
        return HTTPException(
            status_code=503,
            detail={"code": "no_samples", "message": "No telemetry sample is available yet."},
        )

    @app.get("/health")
    def health() -> HealthReading:
        latest = repository.latest()
        timestamp = latest.timestamp_utc if latest is not None else None
        if app.state.worker.done():
            status = "collector_stopped"
        elif timestamp is None:
            status = "collecting"
        elif is_stale(timestamp):
            status = "stale"
        else:
            status = "ok"
        return HealthReading(
            status=status, last_sample_at_utc=timestamp,
            sample_interval_seconds=config.sample_interval_seconds,
        )

    @app.get("/api/v1/metrics/latest")
    def latest_metrics() -> LatestReading:
        sample = repository.latest()
        if sample is None:
            raise no_samples()
        return LatestReading(sample=sample, stale=is_stale(sample.timestamp_utc))

    @app.get("/api/v1/metrics/history")
    def metrics_history(
        start: AwareDatetime,
        end: AwareDatetime,
        limit: Annotated[int, Query(ge=1, le=MAX_HISTORY_ROWS)] = 300,
    ) -> HistoryReading:
        try:
            start, end = start.astimezone(UTC), end.astimezone(UTC)
        except OverflowError as error:
            raise HTTPException(status_code=422, detail={
                "code": "invalid_history_window",
                "message": "Start and end must be representable as UTC timestamps.",
            }) from error
        if not timedelta(0) < end - start <= timedelta(days=MAX_HISTORY_DAYS):
            raise HTTPException(status_code=422, detail={
                "code": "invalid_history_window",
                "message": f"Start must precede end by at most {MAX_HISTORY_DAYS} days.",
            })
        samples = repository.history(start, end, limit + 1)
        return HistoryReading(samples=samples[:limit], truncated=len(samples) > limit)

    @app.get("/api/v1/processes/top")
    def top_processes(
        limit: Annotated[int, Query(ge=1, le=TOP_PROCESS_LIMIT)] = TOP_PROCESS_LIMIT,
    ) -> TopProcessesReading:
        latest = repository.latest_processes()
        if latest is None:
            raise no_samples()
        sample, processes = latest
        return TopProcessesReading(
            timestamp_utc=sample.timestamp_utc,
            stale=is_stale(sample.timestamp_utc, process_interval),
            quality_flags=[flag for flag in sample.quality_flags if flag.startswith("process")],
            processes=processes[:limit],
            sample_interval_seconds=process_interval,
        )

    def busy_response() -> HTTPException:
        return HTTPException(status_code=503, detail={
            "code": "analysis_busy",
            "message": "A data intelligence report is being calculated. Try again shortly.",
        }, headers={"Retry-After": "2"})

    @app.get("/api/v1/intelligence/report")
    def intelligence_report(days: Annotated[int, Query(ge=1, le=MAX_REPORT_DAYS)] = MAX_REPORT_DAYS) -> IntelligenceReport:
        started = time.perf_counter()
        try:
            return intelligence.report(days)
        except AnalysisBusy as error:
            raise busy_response() from error
        finally:
            app.state.performance.record_stage("intelligence_api", time.perf_counter() - started)

    @app.get("/api/v1/intelligence/collector")
    def collector_performance() -> CollectorPerformanceReport:
        return app.state.performance.report()

    @app.get("/api/v1/intelligence/preparation")
    def dataset_preparation(
        days: Annotated[int, Query(ge=1, le=MAX_REPORT_DAYS)] = MAX_REPORT_DAYS,
        window: Annotated[list[int] | None, Query(max_length=3)] = None,
    ) -> PreparationSummary:
        try:
            windows = validate_windows(DEFAULT_WINDOWS if window is None else window)
        except ValueError as error:
            raise HTTPException(422, detail={"code": "invalid_feature_windows", "message": str(error)}) from error
        started = time.perf_counter()
        try:
            return preparation.report(days, windows, app.state.run_id)
        except AnalysisBusy as error:
            raise busy_response() from error
        finally:
            app.state.performance.record_stage("feature_preparation", time.perf_counter() - started)

    def validate_local_write(request: Request) -> None:
        origin = request.headers.get("origin")
        allowed = {f"http://{host}:{port}" for host in ("127.0.0.1", "localhost")
                   for port in (5173, 4173, request.url.port or 80)}
        if origin is not None and origin not in allowed:
            raise HTTPException(403, detail={"code": "invalid_origin", "message": "Use the local TRION dashboard."})
        if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
            raise HTTPException(415, detail={"code": "json_required", "message": "Send an application/json request."})

    app.include_router(memory_router(clock, validate_local_write))
    app.include_router(feedback_router(clock, validate_local_write))
    app.include_router(desktop_router(validate_local_write))
    app.include_router(vault_routes(validate_local_write))
    app.include_router(gateway_routes(validate_local_write))
    app.include_router(integration_routes(validate_local_write))
    app.include_router(activity_routes(clock, validate_local_write))
    app.include_router(live_routes(validate_local_write))
    app.include_router(computer_routes(validate_local_write))
    app.include_router(automation_routes(validate_local_write))
    app.include_router(vision_routes(validate_local_write))
    app.add_exception_handler(VaultError, vault_error)
    app.add_exception_handler(GatewayError, gateway_error)
    app.add_exception_handler(SecureStorageError, secure_storage_error)

    @app.exception_handler(ActionError)
    async def desktop_error(request: Request, error: ActionError) -> JSONResponse:
        return JSONResponse(status_code=error.status, content={"detail": {"code": error.code, "message": error.detail}})

    @app.get("/api/v1/workloads")
    def workload_history() -> WorkloadHistory:
        return sessions.workload_history()

    @app.post("/api/v1/workloads", status_code=201)
    def start_workload(entry: WorkloadStart, request: Request) -> WorkloadSession:
        validate_local_write(request)
        try:
            return sessions.start_workload(entry, clock())
        except WorkloadConflict as error:
            raise HTTPException(409, detail={"code": "workload_conflict",
                              "message": "End the active session first or check the system clock."}) from error

    @app.post("/api/v1/workloads/{session_id}/end")
    def end_workload(session_id: UUID, _entry: WorkloadEnd, request: Request) -> WorkloadSession:
        validate_local_write(request)
        try:
            session = sessions.end_workload(session_id, clock())
        except WorkloadConflict as error:
            raise HTTPException(409, detail={"code": "workload_conflict",
                              "message": "The end time precedes the session start."}) from error
        if session is None:
            raise HTTPException(404, detail={"code": "unknown_workload_session", "message": "Workload session not found."})
        return session

    @app.get("/api/v1/intelligence/baselines")
    def baseline_summary() -> BaselineSummary:
        return baselines.summary()

    @app.post("/api/v1/intelligence/baselines", status_code=201)
    def build_baseline(configuration: BaselineRequest, request: Request) -> BaselineArtifact:
        validate_local_write(request)
        try:
            result = baselines.build(configuration, app.state.run_id)
            publish(repository, clock(), "ml", "candidate_built", status="completed")
            return result
        except AnalysisBusy as error:
            raise busy_response() from error

    @app.get("/api/v1/intelligence/baselines/deviations")
    def baseline_comparison() -> BaselineComparison:
        return baselines.compare(baselines.store.latest())

    @app.get("/api/v1/intelligence/baselines/{version}")
    def baseline_version(version: UUID) -> BaselineArtifact:
        candidate = baselines.store.read(version)
        if candidate is None:
            raise HTTPException(404, detail={"code": "unknown_baseline_version", "message": "Baseline version not found."})
        return candidate

    @app.get("/api/v1/intelligence/models")
    def model_inventory() -> ModelInventory:
        return ml.inventory()

    @app.post("/api/v1/intelligence/models", status_code=201)
    def train_model(configuration: TrainingRequest, request: Request) -> ModelCandidate:
        validate_local_write(request)
        try:
            result = ml.train(configuration, app.state.run_id)
            publish(repository, clock(), "ml", "candidate_built", status="completed")
            return result
        except AnalysisBusy as error:
            raise busy_response() from error
        except TrainingUnavailable as error:
            raise HTTPException(409, detail={"code": "training_unavailable", "message": str(error)}) from error

    @app.get("/api/v1/intelligence/models/{version}")
    def model_version(version: UUID) -> ModelCandidate:
        candidate = ml.store.read(version)
        if candidate is None:
            raise HTTPException(404, detail={"code": "unknown_model_version", "message": "Model version not found."})
        return candidate

    @app.get("/api/v1/intelligence/models/{version}/evaluation")
    def model_evaluation(version: UUID) -> list[ModelComparison]:
        return model_version(version).comparisons

    @app.get("/api/v1/intelligence/models/{version}/evidence")
    def model_evidence(version: UUID) -> ModelEvidence:
        return ml.evidence(model_version(version))

    @app.get("/api/v1/forecasts")
    def forecast_inventory() -> ForecastInventory:
        return forecasting.inventory()

    @app.post("/api/v1/forecasts", status_code=201)
    def build_forecast(configuration: ForecastRequest, request: Request) -> ForecastCandidate:
        validate_local_write(request)
        try:
            result = forecasting.build(configuration)
            publish(repository, clock(), "ml", "candidate_built", status="completed")
            return result
        except AnalysisBusy as error:
            raise busy_response() from error
        except TrainingUnavailable as error:
            raise HTTPException(409, detail={"code": "forecast_unavailable", "message": str(error)}) from error

    @app.get("/api/v1/forecasts/history")
    def forecast_history() -> ForecastHistory:
        return forecasting.recent_history()

    @app.get("/api/v1/forecasts/{version}")
    def forecast_version(version: UUID) -> ForecastCandidate:
        candidate = forecasting.store.read(version)
        if candidate is None:
            raise HTTPException(404, detail={"code": "unknown_forecast_version", "message": "Forecast version not found."})
        return candidate

    @app.get("/api/v1/forecasts/{version}/evaluation")
    def forecast_evaluation(version: UUID) -> list[HorizonForecast]:
        return forecast_version(version).forecasts

    @app.get("/api/v1/forecasts/{version}/storage")
    def storage_forecast(version: UUID) -> StorageOutlook:
        return forecast_version(version).storage

    @app.get("/api/v1/intelligence/unified")
    def unified_intelligence() -> UnifiedIntelligence:
        return integration.unified(app.state.run_id)

    @app.get("/api/v1/intelligence/drift")
    def distribution_drift() -> DriftAssessment | None:
        return integration.drift()

    @app.get("/api/v1/intelligence/comparison")
    def paired_comparison() -> ComparisonEvidence:
        return integration.comparison()

    @app.get("/api/v1/intelligence/forecast-evaluation")
    def frozen_forecast_evaluation() -> ForecastEvidence:
        return integration.forecast_evaluation()

    @app.get("/api/v1/intelligence/readiness")
    def intelligence_readiness() -> ModelReadiness:
        return integration.unified(app.state.run_id).readiness

    @app.get("/api/v1/intelligence/performance")
    def measured_performance() -> PerformanceEvidence:
        return integration.performance(app.state.performance.report())

    @app.get("/api/v1/diagnostics/categories")
    def diagnostic_categories() -> dict[Scope, str]:
        return CATEGORIES

    @app.get("/api/v1/diagnostics/summary")
    def diagnostic_summary() -> DiagnosticReport:
        return app.state.diagnostics.get_current_status()

    @app.get("/api/v1/diagnostics/resources/{category}")
    def diagnose_resource(category: Category) -> DiagnosticReport:
        return app.state.diagnostics.generate_report(ReportRequest(scope=category))

    @app.get("/api/v1/diagnostics/recommendations")
    def diagnostic_recommendations(scope: Scope = "general") -> RecommendationReport:
        return app.state.diagnostics.get_recommendations(ReportRequest(scope=scope))

    @app.get("/api/v1/diagnostics/report")
    def diagnostic_report(scope: Scope = "general") -> DiagnosticReport:
        return app.state.diagnostics.generate_report(ReportRequest(scope=scope))

    @app.get("/api/v1/assistant/config")
    async def assistant_config() -> ProviderStatus:
        return app.state.assistant.provider.status()

    @app.get("/api/v1/assistant/tools")
    async def assistant_tools() -> list[dict]:
        return [{"name": item.name, "description": item.description, "arguments": item.schema.model_json_schema()}
                for item in TOOLS.values()]

    @app.get("/api/v1/assistant/sessions/{session_id}")
    async def assistant_session(session_id: UUID, request: Request, response: Response) -> Conversation:
        response.headers["Cache-Control"] = "no-store"
        return await app.state.assistant.visible(app.state.assistant.state(session_id), authorize_memory(request))

    @app.get("/api/v1/assistant/sessions/{session_id}/events")
    async def assistant_events(session_id: UUID, response: Response) -> list[Activity]:
        response.headers["Cache-Control"] = "no-store"
        state = app.state.assistant.state(session_id)
        return state.turns[-1].events if state.turns else []

    @app.post("/api/v1/assistant/sessions/{session_id}/messages", status_code=202)
    async def assistant_message(session_id: UUID, message: UserMessage, request: Request, response: Response) -> Conversation:
        validate_local_write(request)
        response.headers["Cache-Control"] = "no-store"
        approved = authorize_memory(request)
        state = app.state.assistant.submit(session_id, message, memory_authorized=approved)
        return await app.state.assistant.visible(state, approved)

    @app.post("/api/v1/assistant/sessions/{session_id}/cancel")
    async def assistant_cancel(session_id: UUID, control: ControlRequest, request: Request, response: Response) -> Conversation:
        validate_local_write(request)
        response.headers["Cache-Control"] = "no-store"
        state = app.state.assistant.cancel(session_id, control.request_id)
        return await app.state.assistant.visible(state, authorize_memory(request))

    @app.post("/api/v1/assistant/sessions/{session_id}/clear")
    async def assistant_clear(session_id: UUID, _: dict, request: Request) -> Conversation:
        validate_local_write(request)
        if _:
            raise HTTPException(422, detail={"code": "invalid_request", "message": "The clear request must be empty."})
        return app.state.assistant.clear(session_id)

    return app
