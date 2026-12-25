from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from agent.models import HostSample, ProcessSample
from backend.api import Settings, create_app
from backend.diagnostic_models import DiagnosticReport, DiagnosticSettings, HistoryRequest, ProcessesRequest, ReportRequest
from backend.diagnostics import DiagnosticTools
from backend.intelligence_integration import IntegrationService
from backend.intelligence_models import ReadinessCriteria
from backend.intelligence_service import IntelligenceService
from backend.performance import CollectorPerformance
from backend.sessions import SessionRepository
from backend.storage import SQLiteRepository

NOW = datetime(2026, 12, 10, 10, tzinfo=UTC)
GIB = 2**30
ROOT = "/api/v1/diagnostics"


def sample(seconds_before: int = 0, **updates: object) -> HostSample:
    return HostSample(
        timestamp_utc=NOW - timedelta(seconds=seconds_before), cpu_pct=30, ram_pct=45,
        ram_used_bytes=7 * GIB, ram_total_bytes=16 * GIB, disk_volume="C:\\",
        disk_used_bytes=75 * GIB, disk_total_bytes=100 * GIB,
        network_rx_bytes_per_sec=10_000, network_tx_bytes_per_sec=5_000, quality_flags=[],
    ).model_copy(update=updates)


def tools(
    path: Path, rows: list[HostSample], *, snapshot_index: int = -1, processes: list[ProcessSample] | None = None,
    now: datetime = NOW, collector: CollectorPerformance | None = None, running: bool = True,
    run_start: datetime = NOW - timedelta(hours=2), thresholds: DiagnosticSettings | None = None,
) -> DiagnosticTools:
    repository = SQLiteRepository(path)
    cutoff = NOW - timedelta(days=14)
    device = repository.initialize(NOW, cutoff)
    run = SessionRepository(repository).start_monitoring(run_start, 5)
    snapshot = snapshot_index % len(rows) if rows else None
    for index, item in enumerate(rows):
        repository.record(device, item, processes if snapshot == index else None, cutoff, run)
    quality = IntelligenceService(repository, lambda: now, 5, ReadinessCriteria())
    integration = IntegrationService(repository, quality, lambda: now, 5)
    return DiagnosticTools(integration, run, (collector or CollectorPerformance()).report, lambda: running,
                           15, thresholds or DiagnosticSettings(), monotonic=lambda: 1)


def test_sustained_pressure_and_aligned_process_are_distinct_observations(database_path: Path) -> None:
    history = [sample(age, cpu_pct=91 if age else 40) for age in range(120, -1, -5)]
    adapter = tools(database_path, history, processes=[
        ProcessSample(pid=21, executable="C:\\test\\editor.exe", cpu_pct=123, rss_bytes=None),
    ], snapshot_index=-2)
    report = adapter.generate_report(ReportRequest(scope="cpu"))
    findings = {item.id: item for item in report.findings}
    pressure = findings["cpu-sustained"]
    assert pressure.observation.value == 40
    assert pressure.history and pressure.history.valid_samples == 25
    assert pressure.threshold and pressure.threshold.value == 85
    assert "24/25" in pressure.limitations[0]
    assert not {"cpu-high", "cpu-spike"} & findings.keys()
    factor = next(item for item in report.contributors if item.finding_id == "cpu-sustained")
    assert factor.strength == "limited" and factor.processes[0].executable == "editor.exe"
    assert factor.processes[0].cpu_pct_one_core == 123
    assert report.processes.quality == "partial"
    assert report.id == adapter.generate_report(ReportRequest(scope="cpu")).id
    assert report.id != adapter.get_current_status().id
    process = adapter.generate_report(ReportRequest(scope="processes"))
    assert any(item.id == "process-cpu" and item.observation.unit == "percent_one_core" for item in process.findings)


def test_isolated_spike_requires_valid_neighbors_and_timestamp(database_path: Path) -> None:
    rows = [sample(age, cpu_pct=93 if age == 10 else 20) for age in range(120, -1, -5)]
    report = tools(database_path, rows).generate_report(ReportRequest(scope="cpu"))
    relevant = [item for item in report.findings if item.category == "cpu"]
    assert [item.id for item in relevant] == ["cpu-spike"]
    assert relevant[0].observation.observed_utc == NOW - timedelta(seconds=10)
    assert relevant[0].history and relevant[0].history.valid_samples == 3


def test_collection_gap_and_unaligned_process_cannot_support_sustained_attribution(database_path: Path) -> None:
    history = [sample(age, cpu_pct=91) for age in range(120, -1, -5) if not 30 <= age <= 60]
    adapter = tools(database_path, history, processes=[
        ProcessSample(pid=9, executable="test.exe", cpu_pct=900, rss_bytes=10),
    ], snapshot_index=0)
    report = adapter.generate_report(ReportRequest(scope="cpu"))
    assert {item.id for item in report.findings if item.category == "cpu"} == {"cpu-high", "cpu-pressure-unassessed"}
    assert report.contributors[0].strength == "insufficient_evidence"
    assert report.contributors[0].processes == []
    assert adapter.get_resource_intensive_processes(ProcessesRequest(limit=1)).freshness == "stale"


def test_growth_and_network_use_separate_supported_windows(database_path: Path) -> None:
    history = [
        sample(age, ram_pct=94, ram_used_bytes=10 * GIB + (3600 - age) * 3_000_000 // 2,
               disk_used_bytes=92 * GIB + (3600 - age) * 500_000,
               network_rx_bytes_per_sec=2_000_000 if age <= 120 else 10_000)
        for age in range(3600, -1, -5)
    ]
    adapter = tools(database_path, history, processes=[
        ProcessSample(pid=11, executable="viewer.exe", cpu_pct=7, rss_bytes=4 * GIB),
    ])
    report = adapter.get_current_status()
    by_id = {item.id: item for item in report.findings}
    assert {"memory-high", "memory-growth", "storage-low", "storage-growth", "network_rx-high"} <= by_id.keys()
    assert "network_tx-high" not in by_id
    network = next(item for item in report.contributors if item.finding_id == "network_rx-high")
    assert network.processes == [] and "Per-process traffic" in network.missing_information[0]
    assert next(item for item in report.contributors if item.finding_id == "storage-low").strength == "supported"
    source_ids = {source.id for source in report.evidence}
    assert all(set(item.evidence_ids) <= source_ids for item in [*report.findings, *report.contributors])
    recommendations = adapter.get_recommendations(ReportRequest())
    assert recommendations.report_id == report.id
    assert all(item.finding_id in by_id and item.manual_action_required for item in recommendations.recommendations)
    words = " ".join(item.action.lower() for item in recommendations.recommendations)
    assert not any(token in words for token in ("disable", "terminate", "delete", "restart"))


def test_stale_invalid_and_missing_readings_are_not_live_pressure(database_path: Path) -> None:
    item = sample(cpu_pct=101, ram_pct=95, disk_used_bytes=999 * GIB, network_tx_bytes_per_sec=-1,
                  quality_flags=["ram_unavailable", "network_warmup"])
    report = tools(database_path, [item], now=NOW + timedelta(minutes=1)).get_current_status()
    assert report.assessment == "insufficient_evidence"
    assert {item.id for item in report.findings} == {"telemetry-stale", "collector-unassessed"}
    by_metric = {item.metric: item for item in report.observations}
    for metric in ("cpu", "memory", "storage_free", "network_tx"):
        assert by_metric[metric].value is None and by_metric[metric].freshness == "stale"
    assert "invalid_measurement" in by_metric["cpu"].flags


def test_trends_require_comparable_capacity_and_active_run(database_path: Path) -> None:
    rows = [sample(age, ram_total_bytes=(16 if age < 200 else 24) * GIB)
            for age in range(900, -1, -5)]
    report = tools(database_path, rows, run_start=NOW - timedelta(minutes=3)).generate_report(ReportRequest(scope="memory"))
    finding = next(item for item in report.findings if item.id == "memory-growth-unassessed")
    assert finding.history and "capacity" in finding.history.detail and "active collector run" in finding.history.detail


def test_tool_limits_schema_and_collector_budget(database_path: Path) -> None:
    with pytest.raises(ValidationError):
        HistoryRequest(metric="filesystem")
    with pytest.raises(ValidationError):
        HistoryRequest(metric="cpu", seconds=3601)
    with pytest.raises(ValidationError):
        ProcessesRequest(limit="3")
    with pytest.raises(ValidationError):
        ReportRequest.model_validate({"scope": "cpu", "command": "example"})
    with pytest.raises(ValidationError):
        DiagnosticSettings(cpu_high_pct=float("nan"))
    monitor = CollectorPerformance()
    for age in range(45, -1, -5):
        monitor.record(sample(age).timestamp_utc, 5.2)
    adapter = tools(database_path, [sample(10), sample(5, cpu_pct=None), sample()],
                    collector=monitor)
    history = adapter.get_resource_history(HistoryRequest(metric="cpu", limit=2))
    assert history.truncated and [point.value for point in history.points] == [None, 30]
    report = adapter.generate_report(ReportRequest(scope="collector"))
    assert report.findings[0].id == "collector-budget"
    assert report.findings[0].observation.value == 5200
    assert report.findings[0].threshold and report.findings[0].threshold.value == 5000
    assert not any(item.operational_active for item in adapter.get_model_readiness().models)
    assert DiagnosticReport.model_validate_json(report.model_dump_json()) == report


def test_read_only_routes_and_empty_state(database_path: Path) -> None:
    collect_allowed = Event()

    def collect() -> tuple[HostSample, list[ProcessSample]]:
        collect_allowed.wait(5)
        return sample(), []

    app = create_app(Settings(database_path=database_path, disk_volume="C:\\"), collect=collect, clock=lambda: NOW)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        try:
            assert set(client.get(ROOT + "/categories").json()) == {
                "general", "cpu", "memory", "storage", "network", "processes", "telemetry", "collector",
            }
            summary = DiagnosticReport.model_validate(client.get(ROOT + "/summary").json())
            assert summary.assessment == "insufficient_evidence"
            assert summary.findings[0].id == "telemetry-missing"
            assert summary.id == DiagnosticReport.model_validate(client.get(ROOT + "/report").json()).id
            assert client.get(ROOT + "/recommendations").json()["report_id"] == str(summary.id)
            assert client.get(ROOT + "/resources/cpu").json()["scope"] == "cpu"
            for path in ("/resources/thermal", "/report?scope=shutdown", "/recommendations?scope=all"):
                rejection = client.get(ROOT + path)
                assert rejection.status_code == 422 and rejection.json()["detail"]["code"] == "invalid_request"
            assert client.post(ROOT + "/report").status_code == 405
            assert all(not model.operational_active for model in summary.model_readiness.models)
        finally:
            collect_allowed.set()
