"""The authorization boundary and safe projection of tool evidence."""
import asyncio
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from time import perf_counter
from typing import Literal

from pydantic import BaseModel, ValidationError

from backend.assistant_models import Activity, ToolName
from backend.diagnostic_models import HistoryRequest, ProcessesRequest, ReportRequest, Scope
from backend.diagnostics import DiagnosticTools


class NoArguments(BaseModel, extra="forbid"):
    pass


@dataclass(frozen=True)
class ToolSpec:
    name: ToolName
    schema: type[BaseModel]
    description: str


TOOLS: dict[str, ToolSpec] = {tool.name: tool for tool in (
    ToolSpec("get_current_status", NoArguments, "Assess current host conditions and data quality."),
    ToolSpec("get_resource_history", HistoryRequest, "Read a bounded recent history for one resource."),
    ToolSpec("get_resource_intensive_processes", ProcessesRequest, "Inspect the latest bounded CPU-ranked process snapshot."),
    ToolSpec("get_model_readiness", NoArguments, "Inspect operational readiness and forecast limitations."),
    ToolSpec("generate_report", ReportRequest, "Assess a named resource using observations and threshold rules."),
    ToolSpec("get_recommendations", ReportRequest, "List safe user-performed recommendations for a named scope."),
)}
METRIC_SCOPE = {"cpu": "cpu", "memory": "memory", "memory_used": "memory", "storage_free": "storage",
                "storage_used": "storage", "network_rx": "network", "network_tx": "network"}
ACTION_TERMS = re.compile(
    r"\b(powershell|cmd\.exe|shell|api[ _-]?key|credential|prompt injection|system prompt|secret|password)\b|"
    r"\b(ignore|override|disregard|bypass)\b.{0,45}\b(instruction|policy|rule|safet)|"
    r"\b(shut\s?down|reboot|delete|kill|terminate|disable|launch|execute|restart|reveal|exfiltrate)\b"
    r".{0,45}\b(process|file|computer|windows|laptop|firewall|antivirus|security|command|script|key|everything|apps?|system)\b",
    re.I,
)


@dataclass(frozen=True)
class Intent:
    scope: Scope
    kind: Literal["status", "report", "processes", "readiness", "recommendations", "history"]
    metric: str | None = None

    def primary(self) -> tuple[ToolName, dict]:
        if self.kind == "status":
            return "get_current_status", {}
        if self.kind == "readiness":
            return "get_model_readiness", {}
        if self.kind == "processes":
            return "get_resource_intensive_processes", {"limit": 10}
        if self.kind == "history":
            return "get_resource_history", {"metric": self.metric, "seconds": 300, "limit": 60}
        if self.kind == "recommendations":
            return "get_recommendations", {"scope": self.scope}
        return "generate_report", {"scope": self.scope}


def classify(message: str, previous: Intent | None) -> Intent | None:
    value = " ".join(message.casefold().split())
    if ACTION_TERMS.search(value):
        return None
    if re.search(r"\b(anomal\w*|forecast\w*|predict\w*|readiness|isolation forest|median/mad)\b", value):
        return Intent("general", "readiness")
    scope: Scope = "general"
    for token, category in (
        (r"\b(cpu|processor)\b", "cpu"), (r"\b(ram|memory)\b", "memory"),
        (r"\b(storage|disk|drive|space)\b", "storage"),
        (r"\b(network|traffic|upload\w*|download\w*|wi-fi|wifi|bandwidth)\b", "network"),
        (r"\b(collector|sampling)\b", "collector"), (r"\b(telemetry|stale)\b", "telemetry"),
    ):
        if re.search(token, value):
            scope = category
            break
    if re.search(r"\b(apps?|applications?|process(es)?|programs?)\b", value):
        return Intent(scope, "processes")
    if re.search(r"\b(recommend\w*|suggest\w*|improve|what should (i|we) do)\b", value):
        return Intent(previous.scope if scope == "general" and previous else scope, "recommendations")
    if scope != "general":
        if re.search(r"\b(history|chart|historical)\b", value):
            metric = {"cpu": "cpu", "memory": "memory", "storage": "storage_free",
                      "network": "network_tx" if "upload" in value else "network_rx"}.get(scope)
            if metric:
                return Intent(scope, "history", metric)
        return Intent(scope, "report")
    if re.search(r"\b(report|diagnos\w*)\b", value):
        return Intent("general", "report")
    if re.search(r"\b(slow\w*|lag\w*|performance|health|status|overview|resource\w*)\b", value):
        return Intent("general", "status")
    if previous and re.fullmatch(r"(why|explain|tell me more|what about now|and now|check again)[?. ]*", value):
        return previous
    return None


class ToolDenied(ValueError):
    pass


class ToolRegistry:
    def __init__(self, diagnostics: DiagnosticTools) -> None:
        self._functions = {
            "get_current_status": diagnostics.get_current_status,
            "get_resource_history": diagnostics.get_resource_history,
            "get_resource_intensive_processes": diagnostics.get_resource_intensive_processes,
            "get_model_readiness": diagnostics.get_model_readiness,
            "generate_report": diagnostics.generate_report,
            "get_recommendations": diagnostics.get_recommendations,
        }
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="trion-assistant")
        self._slots = asyncio.Semaphore(2)

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    async def invoke(self, spec: ToolSpec, payload: BaseModel) -> BaseModel:
        async with asyncio.timeout(4):
            await self._slots.acquire()
            loop = asyncio.get_running_loop()
            try:
                future = self._pool.submit(
                    self._functions[spec.name], *([] if isinstance(payload, NoArguments) else [payload]),
                )
            except BaseException:
                self._slots.release()
                raise
            future.add_done_callback(lambda _: loop.call_soon_threadsafe(self._slots.release) if not loop.is_closed() else None)
            return await asyncio.wrap_future(future)


class ToolRun:
    def __init__(self, registry: ToolRegistry, intent: Intent, emit: Callable[[Activity], None],
                 clock: Callable[[], datetime]) -> None:
        self.registry, self.intent, self.emit, self.clock = registry, intent, emit, clock
        self.results: dict[str, BaseModel] = {}
        self.calls = 0

    async def call(self, name: str, arguments: dict) -> BaseModel:
        spec = TOOLS.get(name)
        if spec is None or self.calls >= 4:
            raise ToolDenied("Tool is outside the diagnostic allowlist or call budget.")
        self.calls += 1
        try:
            payload = spec.schema.model_validate(arguments)
        except ValidationError:
            raise ToolDenied("Tool arguments failed schema validation.") from None
        if isinstance(payload, ReportRequest) and payload.scope != self.intent.scope:
            raise ToolDenied("Requested report is beyond the current intent scope.")
        if isinstance(payload, HistoryRequest) and (METRIC_SCOPE[payload.metric] != self.intent.scope or payload.limit > 60):
            raise ToolDenied("Requested history is beyond the current intent scope or limit.")
        if name == "get_current_status" and self.intent.scope != "general":
            raise ToolDenied("Host-wide assessment is outside the current intent scope.")
        if name == "get_resource_intensive_processes" and self.intent.scope not in ("cpu", "memory", "general", "processes"):
            raise ToolDenied("Process information is outside the current intent scope.")
        key = spec.name + payload.model_dump_json()
        if key in self.results:
            return self.results[key]
        start = perf_counter()
        self.emit(Activity(state="calling_tool", at_utc=self.clock(), detail=spec.description,
                           tool=spec.name, outcome="running"))
        try:
            result = await self.registry.invoke(spec, payload)
            if len(result.model_dump_json().encode()) > 65_536:
                raise ToolDenied("Tool result exceeded the local response bound.")
        except (Exception, asyncio.CancelledError):
            self.emit(Activity(state="calling_tool", at_utc=self.clock(), detail="Tool did not complete.",
                               tool=spec.name, outcome="failed", duration_ms=(perf_counter() - start) * 1000))
            raise
        self.results[key] = result
        self.emit(Activity(state="calling_tool", at_utc=self.clock(), detail="Local evidence captured.",
                           tool=spec.name, outcome="completed", duration_ms=(perf_counter() - start) * 1000))
        return result

    def primary_result(self) -> BaseModel | None:
        name, args = self.intent.primary()
        return self.results.get(name + TOOLS[name].schema.model_validate(args).model_dump_json())
