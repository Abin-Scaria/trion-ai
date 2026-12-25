"""Conservative, fixed-window resource comparisons with explicit evidence gates."""
from dataclasses import dataclass
from datetime import datetime, timedelta

from agent.models import HostSample
from backend.diagnostic_evidence import observation, capacity
from backend.feedback_models import Evaluation, ResourceChange, WindowEvidence
from backend.intelligence import distribution
from backend.memory_models import Snapshot
from backend.sessions import SessionRepository
from backend.storage import SQLiteRepository

SPAN = timedelta(seconds=120)
TICK = timedelta(microseconds=1)
TARGETS = {
    "cpu-high": ("cpu", "lower"), "cpu-sustained": ("cpu_pressure", "lower"),
    "memory-high": ("memory", "lower"),
    "memory-growth": ("memory", "lower"), "storage-low": ("storage_free", "higher"),
    "storage-growth": ("storage_free", "higher"), "network_rx-high": ("network_rx", "lower"),
    "network_tx-high": ("network_tx", "lower"),
}
SPECS = {
    "cpu": ("percent", 5), "memory": ("percent", 3), "storage_free": ("bytes", 256 * 2**20),
    "network_rx": ("bytes_per_second", 128 * 1024), "network_tx": ("bytes_per_second", 128 * 1024),
    "cpu_pressure": ("percent", 20),
}
SCOPE_METRICS = {
    "cpu": ("cpu", "cpu_pressure"), "memory": ("memory",), "storage": ("storage_free",),
    "network": ("network_rx", "network_tx"), "processes": ("cpu", "memory"),
    "general": tuple(SPECS),
}


@dataclass(frozen=True)
class CapturedWindow:
    evidence: WindowEvidence
    rows: tuple[HostSample, ...]
    interval: float | None


def anchor(snapshot: Snapshot) -> datetime | None:
    return max((entry.observed_utc for entry in snapshot.observed
                if entry.metric in SPECS and entry.observed_utc is not None
                and entry.quality == "valid" and entry.freshness == "current"), default=None)


def load_window(repository: SQLiteRepository, end: datetime) -> CapturedWindow:
    start = end - SPAN
    rows = tuple(repository.history(start, end + TICK, 241))
    workloads, runs, capped = SessionRepository(repository).context_windows(start, end + TICK)
    matching = [run for run in runs if run.start_utc <= start and run.last_sample_utc
                and run.last_sample_utc >= end and (run.stop_utc is None or run.stop_utc >= end)]
    interval = matching[0].interval_seconds if len(matching) == 1 and len(runs) == 1 else None
    expected = int(SPAN.total_seconds() / interval) + 1 if interval else None
    labels = [item.category for item in workloads if item.start_utc <= start
              and (item.end_utc is None or item.end_utc > end) and item.category != "unlabelled"]
    workload = labels[0] if len(labels) == 1 and len(workloads) == 1 and not capped else None
    continuous = bool(not capped and interval and expected and len(rows) < 241
                      and len(rows) >= max(6, .8 * expected)
                      and rows[-1].timestamp_utc == end
                      and rows[0].timestamp_utc - start <= timedelta(seconds=1.5 * interval)
                      and all(0 < (right.timestamp_utc - left.timestamp_utc).total_seconds() <= 1.5 * interval
                              for left, right in zip(rows, rows[1:])))
    return CapturedWindow(WindowEvidence(from_utc=start, to_utc=end, samples=len(rows), expected=expected,
                                         workload=workload, continuous=continuous), rows, interval)


def series(window: CapturedWindow, key: str, cpu_limit: float) -> list[float]:
    if window.interval is None:
        return []
    metric = "cpu" if key == "cpu_pressure" else key
    result = []
    valid_times = []
    for row in window.rows:
        reading = observation(metric, row, window.evidence.to_utc, window.interval)
        if reading.value is not None:
            valid_times.append(row.timestamp_utc)
            value = reading.value
            result.append(100.0 * (value >= cpu_limit) if key == "cpu_pressure" else value)
    if not result or not window.evidence.expected or len(result) < max(6, .8 * window.evidence.expected):
        return []
    gap = timedelta(seconds=1.5 * window.interval)
    if (valid_times[0] - window.evidence.from_utc > gap or window.evidence.to_utc - valid_times[-1] > gap
            or any(right - left > gap for left, right in zip(valid_times, valid_times[1:]))):
        return []
    return result


def disks_match(before: CapturedWindow, after: CapturedWindow) -> bool:
    volumes = {(r.disk_volume, capacity(r, "disk")) for r in (*before.rows, *after.rows)}
    return bool(volumes) and len(volumes) == 1 and next(iter(volumes))[1] is not None


def process_changes(before: Snapshot, after: Snapshot) -> list[ResourceChange]:
    changes = []
    for key, unit in (("process_cpu", "percent_one_core"), ("process_rss", "bytes")):
        def value(source: Snapshot) -> float | None:
            return next((item.observation.value for item in source.findings
                         if item.observation.metric == key and item.observation.freshness == "current"
                         and item.observation.quality in ("valid", "partial")), None)
        a, b = value(before), value(after)
        changes.append(ResourceChange(metric=key, unit=unit, before=a, after=b, delta=None, comparable=False,
                                      direction="unavailable",
                                      note="CPU-ranked snapshots can differ in process identity and coverage. No matched process trend is established."))
    return changes


def assess(repository: SQLiteRepository, before: Snapshot, after: Snapshot, recommendation: str,
           default_cpu_limit: float) -> Evaluation:
    result = Evaluation(before_report_id=before.source_report_id, after_report_id=after.source_report_id,
                        state="insufficient_evidence",
                        limitations=["An observed change after an action does not establish what caused it."])
    begin, end = anchor(before), anchor(after)
    if before.scope != after.scope or not begin or not end or end - begin < SPAN + TICK:
        result.limitations.append("Two distinct, non-overlapping 120-second windows with fresh capture anchors are required.")
        return result
    first, second = load_window(repository, begin), load_window(repository, end)
    result.before_window, result.after_window = first.evidence, second.evidence
    continuous = first.evidence.continuous and second.evidence.continuous and first.interval == second.interval
    matched = bool(first.evidence.workload and first.evidence.workload == second.evidence.workload)
    if not continuous:
        result.limitations.append("Collection gaps, restart boundaries, missing history, or different cadences make the windows incomparable.")
    if not matched:
        result.limitations.append("Matching owner-labelled workloads are required for a comparable assessment. Changed or unlabelled workloads can explain resource differences.")
    cpu_limit = next((item.threshold.value for item in before.findings if item.id in ("cpu-high", "cpu-sustained")
                      and item.threshold), default_cpu_limit)
    for key in SCOPE_METRICS.get(before.scope, ()):
        a, b = series(first, key, cpu_limit), series(second, key, cpu_limit)
        sa, sb = distribution(a), distribution(b)
        minimum = SPECS[key][1]
        # A median of binary observations collapses the pressure fraction, so use the mean for this one metric.
        av = (sa.mean if key == "cpu_pressure" else sa.median) if sa else None
        bv = (sb.mean if key == "cpu_pressure" else sb.median) if sb else None
        bound = max(minimum, (sa.iqr + sb.iqr) / 2) if sa and sb and key != "cpu_pressure" else minimum
        delta = bv - av if av is not None and bv is not None else None
        comparable = bool(continuous and matched and delta is not None and (key != "storage_free" or disks_match(first, second)))
        direction = ("unavailable" if delta is None else "higher" if delta >= bound else
                     "lower" if delta <= -bound else "within_variation")
        note = f"Share of valid samples at or above {cpu_limit:g}% CPU." if key == "cpu_pressure" else (
            "Window medians. A change can reflect normal variability." if key != "storage_free" else
            "Window medians. A comparable result requires the same system volume and capacity.")
        result.changes.append(ResourceChange(metric=key, unit=SPECS[key][0], before=av, after=bv,
                                             delta=delta, comparable=comparable, material_change=bound, direction=direction, note=note))
    if before.scope in ("cpu", "memory", "processes", "general") or recommendation.startswith("process-"):
        result.changes.extend(process_changes(before, after))
    target = TARGETS.get(recommendation)
    if target:
        change = next((item for item in result.changes if item.metric == target[0] and item.comparable), None)
        if change:
            result.state = ("observed_improvement" if change.direction == target[1] else "no_clear_change"
                            if change.direction == "within_variation" else "observed_deterioration")
    else:
        result.limitations.append("This recommendation has no supported directional resource outcome rule.")
    return result
