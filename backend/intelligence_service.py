import time
from collections.abc import Callable
from datetime import datetime, timedelta
from threading import Lock

from backend.intelligence import analyze
from backend.intelligence_models import IntelligenceReport, ReadinessCriteria
from backend.storage import SQLiteRepository

MAX_REPORT_DAYS = 14
MAX_REPORT_ROWS = 250_000
CACHE_SECONDS = 30


class AnalysisBusy(Exception):
    """A previous report is still being computed."""


class IntelligenceService:
    def __init__(
        self, repository: SQLiteRepository, clock: Callable[[], datetime],
        interval: float, criteria: ReadinessCriteria,
    ) -> None:
        self.repository = repository
        self.clock = clock
        self.interval = interval
        self.criteria = criteria
        self._lock = Lock()
        self._cache: dict[int, tuple[float, IntelligenceReport]] = {}

    def report(self, days: int) -> IntelligenceReport:
        if not self._lock.acquire(blocking=False):
            raise AnalysisBusy
        try:
            cached = self._cache.get(days)
            if cached is not None and time.monotonic() - cached[0] < CACHE_SECONDS:
                return cached[1]
            end = self.clock()
            start = end - timedelta(days=days)
            with self.repository.analysis_rows(start, end, MAX_REPORT_ROWS + 1) as rows:
                result = analyze(rows, start=start, end=end, interval=self.interval,
                                 limit=MAX_REPORT_ROWS, criteria=self.criteria)
            self._cache[days] = (time.monotonic(), result)
            return result
        finally:
            self._lock.release()
