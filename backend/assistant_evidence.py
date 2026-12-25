"""Compose user-facing statements from typed local evidence, never provider prose."""
from datetime import datetime
from statistics import median

from pydantic import BaseModel

from backend.assistant_models import AssistantEvidence, Claim, Reply
from backend.assistant_tools import Intent
from backend.diagnostic_models import DiagnosticReport, HistoryEvidence, ProcessEvidence, RecommendationReport
from backend.intelligence_integration import ModelReadiness

LABELS = {
    "cpu": "Host CPU", "memory": "Host RAM", "memory_used": "RAM used", "storage_used": "System volume used",
    "storage_free": "System volume available", "network_rx": "Host download", "network_tx": "Host upload",
    "collector_duration_p95": "Collection duration P95", "collector_duration_median": "Median collection duration",
    "collector_scan_median": "Median process scan duration", "collector_interval_median": "Median sampling interval",
}


def measurement(value: float, unit: str) -> str:
    if unit == "bytes":
        scale, label = (2**30, "GiB") if value >= 2**30 else (2**20, "MiB")
        return f"{value / scale:.1f} {label}"
    if unit == "bytes_per_second":
        return f"{value / 1024:,.2f} KiB/s"
    if unit == "percent":
        return f"{value:.1f}%"
    return f"{value:,.2f} " + ("ms" if unit == "milliseconds" else "s")


def compose(result: BaseModel, intent: Intent, provider: str, now: datetime) -> Reply:
    reply = Reply(provider="gemini" if provider == "gemini" else "local", summary="")
    if isinstance(result, DiagnosticReport):
        reply.save_report_id = result.id
        reply.save_scope = result.scope
        if result.available_ram_bytes is not None:
            reply.live_readings["memory_available"] = measurement(result.available_ram_bytes, "bytes")
        reply.summary = {
            "conditions_observed": "The diagnostic rules found observed conditions in this scope.",
            "insufficient_evidence": "Some conditions cannot be assessed from the captured evidence.",
            "no_supported_pressure": "The captured evidence did not support a resource-pressure finding in this scope.",
        }[result.assessment]
        reply.evidence = [
            AssistantEvidence(id=item.id, label=item.label, endpoint=item.endpoint,
                              captured_utc=item.end_utc, available=item.available)
            for item in result.evidence
        ]
        for item in result.observations:
            source = "collector" if item.metric.startswith("collector_") else "latest"
            label = LABELS.get(item.metric, item.metric)
            value = measurement(item.value, item.unit) if item.value is not None else "unavailable"
            if item.freshness == "current" and item.quality == "valid" and item.value is not None:
                reply.live_readings[item.metric] = value
            reply.observations.append(Claim(text=f"{label}: {value} ({item.freshness}, {item.quality}).", evidence_ids=[source]))
        for item in result.findings:
            claim = Claim(text=item.title + ". " + " ".join(item.limitations), evidence_ids=item.evidence_ids)
            (reply.observations if item.status == "observed" else reply.missing).append(claim)
        for item in result.contributors[:6]:
            statement = [item.explanation, *item.contradictions, *item.alternatives, *item.missing_information]
            if item.processes:
                statement.append("Visible candidates: " + ", ".join(p.executable or "unnamed process" for p in item.processes) + ".")
            reply.contributors.append(Claim(text=" ".join(statement), evidence_ids=item.evidence_ids))
        findings = {item.id: item.evidence_ids for item in result.findings}
        reply.recommendations = [Claim(text=f"{item.action} {item.limitation}", recommendation_id=item.finding_id,
                                       evidence_ids=findings.get(item.finding_id, [])) for item in result.recommendations[:6]]
        if result.model_readiness.models:
            reply.evidence.append(AssistantEvidence(id="readiness", label="Operational model readiness",
                                                    endpoint="/api/v1/intelligence/readiness", captured_utc=result.created_utc))
            reply.model_limits = [Claim(text="Experimental model and forecast results do not drive these diagnostic rules.",
                                        evidence_ids=["readiness"])]
    elif isinstance(result, ProcessEvidence):
        reply.summary = ("Available process readings from the latest captured snapshot."
                         if result.processes else "No process readings are available.")
        reply.evidence = [AssistantEvidence(id="processes", label="Latest CPU-ranked process snapshot",
                                            endpoint="/api/v1/processes/top", captured_utc=result.observation_utc,
                                            available=bool(result.processes))]
        fields = "rss_bytes" if intent.scope == "memory" else "cpu_pct_one_core"
        rows = sorted(result.processes, key=lambda row: (-(getattr(row, fields) or 0), row.pid))
        for process in rows[:5]:
            rss = measurement(process.rss_bytes, "bytes") if process.rss_bytes is not None else "unavailable"
            cpu = f"{process.cpu_pct_one_core:.1f}% of one logical core" if process.cpu_pct_one_core is not None else "unavailable"
            reply.observations.append(Claim(text=f"{process.executable or 'Unnamed process'} (PID {process.pid}) — "
                                                 f"CPU {cpu}, resident memory {rss}.", evidence_ids=["processes"]))
        reply.missing = [Claim(text=f"Snapshot is {result.freshness} with {result.quality} evidence. {result.limitation}",
                               evidence_ids=["processes"])]
    elif isinstance(result, HistoryEvidence):
        source = result.source
        valid = [point.value for point in result.points if point.value is not None]
        label = LABELS[result.metric]
        reply.summary = f"{label} history contains {len(valid)} valid readings out of {len(result.points)} returned."
        reply.evidence = [AssistantEvidence(id=source.id, label=source.label, endpoint=source.endpoint,
                                            available=source.available, captured_utc=source.end_utc)]
        if valid:
            reply.observations = [Claim(text=f"The returned values ranged from {measurement(min(valid), result.unit)} "
                                             f"to {measurement(max(valid), result.unit)} with a median of "
                                             f"{measurement(median(valid), result.unit)}.", evidence_ids=[source.id])]
        reply.missing = [Claim(text=f"Evidence freshness is {result.freshness}. Missing intervals and unavailable readings "
                                    "are excluded from the summary. " + ("The returned window is truncated." if result.truncated else ""),
                               evidence_ids=[source.id])]
    elif isinstance(result, ModelReadiness):
        reply.summary = ("Operational anomaly scoring, predictions, and alerts are disabled."
                         if all(not item.operational_active for item in result.models)
                         else "See the reported readiness state for each model.")
        reply.evidence = [AssistantEvidence(id="readiness", label="Model readiness and evaluation counts",
                                            endpoint="/api/v1/intelligence/readiness", captured_utc=now)]
        names = {"statistical": "Median/MAD", "isolation": "Isolation Forest", "cpu": "CPU forecast",
                 "ram": "RAM forecast", "storage": "Storage forecast"}
        for model in result.models:
            counts = ", ".join(f"{h.horizon_seconds // 60} min: {h.test_forecasts} test pairs" for h in model.horizons)
            detail = " ".join(model.blockers[:3])
            reply.model_limits.append(Claim(text=f"{names.get(model.key, model.key)} — {detail}" +
                                                 (f" Evaluation: {counts}." if counts else ""), evidence_ids=["readiness"]))
        reply.missing = [Claim(text="Unlabelled threshold crossings do not establish detection accuracy.",
                               evidence_ids=["readiness"])]
    elif isinstance(result, RecommendationReport):
        reply.save_report_id = result.report_id
        reply.save_scope = intent.scope
        reply.summary = ("The following manual checks are supported by the captured findings."
                         if result.recommendations else "No recommendation was supported by this diagnostic scope.")
        reply.evidence = [AssistantEvidence(id="report", label="Supporting diagnostic report",
                                            endpoint="/api/v1/diagnostics/report?scope=" + intent.scope,
                                            captured_utc=result.created_utc)]
        reply.recommendations = [Claim(text=f"{item.action} {item.reason} {item.limitation}", evidence_ids=["report"],
                                       recommendation_id=item.finding_id)
                                 for item in result.recommendations[:6]]
    else:
        raise TypeError("Unexpected result schema.")
    validate(reply)
    return reply


def validate(reply: Reply) -> None:
    ids = {item.id for item in reply.evidence}
    if len(ids) != len(reply.evidence) or any(
        not item.endpoint.startswith(("/api/v1/metrics/", "/api/v1/processes/", "/api/v1/intelligence/",
                                      "/api/v1/diagnostics/", "/health")) for item in reply.evidence
    ):
        raise ValueError("Invalid local evidence reference.")
    for group in (reply.observations, reply.contributors, reply.recommendations, reply.missing, reply.model_limits):
        if any(not claim.evidence_ids or not set(claim.evidence_ids) <= ids for claim in group):
            raise ValueError("An assistant claim lost its local evidence.")
