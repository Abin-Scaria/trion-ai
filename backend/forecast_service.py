"""Bounded forecast reads and explicitly initiated local builds."""
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from threading import Lock
from uuid import UUID

from backend.baselines import ArtifactUnavailable
from backend.forecast_data import history, read_series
from backend.forecast_models import ForecastCandidate, ForecastHistory, ForecastInventory, ForecastRequest, WorkerRequest
from backend.forecast_store import ForecastStore
from backend.intelligence_models import ReadinessCriteria
from backend.intelligence_service import AnalysisBusy
from backend.ml_models import TrainingUnavailable
from backend.storage import SQLiteRepository


def run_worker(request: WorkerRequest) -> UUID:
    environment = os.environ.copy()
    environment.update({"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"})
    try:
        response = subprocess.run(
            [sys.executable, "-m", "backend.forecast_worker"], input=request.model_dump_json(),
            encoding="utf-8", capture_output=True, timeout=180,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), env=environment, check=True,
        )
        result = json.loads(response.stdout)
        if "blocked" in result:
            raise TrainingUnavailable(result["blocked"])
        return UUID(result["version"])
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError) as error:
        raise ArtifactUnavailable from error


class ForecastService:
    def __init__(self, repository: SQLiteRepository, clock: Callable[[], datetime], interval: float,
                 criteria: ReadinessCriteria, runner: Callable[[WorkerRequest], UUID] = run_worker) -> None:
        self.repository = repository
        self.clock = clock
        self.interval = interval
        self.criteria = criteria
        self.runner = runner
        self.store = ForecastStore(repository.path)
        self.lock = Lock()
        self.history_lock = Lock()
        self._history: tuple[float, ForecastHistory] | None = None

    def inventory(self) -> ForecastInventory:
        return ForecastInventory(build_in_progress=self.lock.locked(), latest=self.store.latest())

    def recent_history(self) -> ForecastHistory:
        with self.history_lock:
            cached = self._history
            if cached is not None and time.monotonic() - cached[0] < 20:
                return cached[1]
            end = self.clock()
            start = end - timedelta(hours=24)
            series, capped, _ = read_series(self.repository, start, end, ForecastRequest(), self.interval)
            result = history(series, start, end, capped)
            self._history = time.monotonic(), result
            return result

    def build(self, configuration: ForecastRequest) -> ForecastCandidate:
        if not self.lock.acquire(blocking=False):
            raise AnalysisBusy
        try:
            version = self.runner(WorkerRequest(database=self.repository.path, interval=self.interval,
                                               criteria=self.criteria, configuration=configuration))
            candidate = self.store.read(version)
            if candidate is None:
                raise ArtifactUnavailable
            return candidate
        finally:
            self.lock.release()
