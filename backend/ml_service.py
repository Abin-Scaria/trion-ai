"""Loopback orchestration of isolated model builds and read-only candidate evidence."""
import json
import os
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime, timedelta
from threading import Lock
from uuid import UUID

from backend.baseline_stats import deviation, valid
from backend.baselines import ArtifactStore, ArtifactUnavailable
from backend.features import FEATURE_SCHEMA, extract
from backend.intelligence_models import ReadinessCriteria
from backend.intelligence_service import AnalysisBusy
from backend.ml_models import ModelCandidate, ModelEvidence, ModelInventory, TrainingRequest, TrainingUnavailable, WorkerRequest
from backend.ml_store import ModelStore
from backend.preparation import read_source
from backend.storage import SQLiteRepository

WORKER_TIMEOUT_SECONDS = 180


def run_worker(request: WorkerRequest) -> UUID:
    environment = os.environ.copy()
    environment.update({"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"})
    try:
        response = subprocess.run(
            [sys.executable, "-m", "backend.ml_worker"], input=request.model_dump_json(),
            encoding="utf-8", capture_output=True, timeout=WORKER_TIMEOUT_SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), env=environment, check=True,
        )
        result = json.loads(response.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        raise ArtifactUnavailable from error
    if not isinstance(result, dict):
        raise ArtifactUnavailable
    if "blocked" in result:
        raise TrainingUnavailable(result["blocked"])
    try:
        return UUID(result["version"])
    except (KeyError, TypeError, ValueError) as error:
        raise ArtifactUnavailable from error


class MLService:
    def __init__(
        self, repository: SQLiteRepository, clock: Callable[[], datetime], interval: float,
        criteria: ReadinessCriteria, runner: Callable[[WorkerRequest], UUID] = run_worker,
    ) -> None:
        self.repository = repository
        self.clock = clock
        self.interval = interval
        self.criteria = criteria
        self.runner = runner
        self.store = ModelStore(repository.path)
        self.baselines = ArtifactStore(repository.path.parent / (repository.path.stem + "-baselines"))
        self.lock = Lock()

    def inventory(self) -> ModelInventory:
        baseline = self.baselines.latest()
        available = baseline is not None and any(
            item.context == "general" and len(item.features) >= 2 for item in baseline.profiles
        )
        candidates = self.store.recent()
        latest = self.store.read(candidates[0].version) if candidates else None
        if candidates and latest is None:
            raise ArtifactUnavailable
        return ModelInventory(training_available=available, candidates=candidates, latest=latest,
                              training_in_progress=self.lock.locked())

    def train(self, configuration: TrainingRequest, run_id: int) -> ModelCandidate:
        if not self.lock.acquire(blocking=False):
            raise AnalysisBusy
        try:
            version = self.runner(WorkerRequest(database=self.repository.path, interval=self.interval,
                                               criteria=self.criteria, run_id=run_id, configuration=configuration))
            candidate = self.store.read(version)
            if candidate is None:
                raise ArtifactUnavailable
            return candidate
        finally:
            self.lock.release()

    def evidence(self, candidate: ModelCandidate) -> ModelEvidence:
        empty = ModelEvidence(
            version=candidate.version, observation_utc=None, workload=None, owner_labelled=False, profile=None,
            row_complete=False, comparisons=[], explanation="A recent compatible telemetry window is unavailable.",
        )
        if candidate.source_schema != FEATURE_SCHEMA:
            return empty
        now = self.clock()
        start = now - timedelta(seconds=max(candidate.rolling_windows_seconds) + 3 * self.interval)
        source = read_source(self.repository, start, now, limit=1_000)
        if source.truncated:
            return empty
        columns = frozenset(item.feature for item in candidate.features)
        latest = None
        for row in extract(source.observations, source.workloads, source.run_windows, candidate.rolling_windows_seconds,
                           self.interval, columns=columns, partition=False):
            latest = row
        if latest is None or (now - latest.timestamp_utc).total_seconds() > 3 * self.interval:
            return empty
        labelled = latest.workload_session_id is not None
        scoped = next((item for item in candidate.profiles if item.context == latest.workload), None) if labelled else None
        profile = scoped or next(item for item in candidate.profiles if item.context == "general")
        return ModelEvidence(
            version=candidate.version, observation_utc=latest.timestamp_utc, workload=latest.workload,
            owner_labelled=labelled, profile=profile.context,
            row_complete=all(valid(latest.features.get(item.feature)) for item in candidate.features),
            comparisons=[deviation(item, latest.features.get(item.feature), 3.5, offline=False)
                         for item in profile.historical],
            explanation="Latest feature readings against candidate training distributions. Operational scoring is disabled.",
        )
