"""Explicit local candidate creation and bounded reads. Activation is outside Day 5."""
import json
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime, timedelta
from itertools import chain
from pathlib import Path
from threading import Lock
from uuid import UUID, uuid4

from backend.baseline_models import (
    BaselineArtifact, BaselineComparison, BaselineRequest, BaselineSummary, ProfileEvaluation,
)
from backend.baseline_stats import (
    COLUMNS, MIN_HELD_OUT, MIN_HELD_OUT_SECONDS, WINDOWS, HeldOut, deviation, feature_selection,
    fit_profiles, pick_profile,
)
from backend.features import FEATURE_SCHEMA, SPLITS, SplitSummary, extract, session_coverage
from backend.intelligence import analyze
from backend.intelligence_models import ReadinessCriteria
from backend.intelligence_service import MAX_REPORT_ROWS, AnalysisBusy
from backend.preparation import read_source
from backend.storage import SQLiteRepository


class ArtifactUnavailable(Exception):
    """A candidate artifact could not be read or written."""


class ArtifactStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._cached: BaselineArtifact | None = None

    def read(self, version: UUID) -> BaselineArtifact | None:
        cached = self._cached
        if cached is not None and cached.version == version:
            return cached
        try:
            path = self.directory / f"{version}.json"
            result = BaselineArtifact.model_validate_json(path.read_bytes())
            if result.version != version:
                raise ValueError("Version mismatch")
            return result
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as error:
            raise ArtifactUnavailable from error

    def latest(self) -> BaselineArtifact | None:
        try:
            pointer = (self.directory / "latest-candidate.json").read_text(encoding="utf-8")
            version = UUID(json.loads(pointer)["version"])
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError, KeyError) as error:
            raise ArtifactUnavailable from error
        found = self.read(version)
        if found is None:
            raise ArtifactUnavailable
        self._cached = found
        return found

    def write(self, candidate: BaselineArtifact) -> None:
        pointer = self.directory / "latest-candidate.json"
        staged = self.directory / f".{candidate.version}.tmp"
        artifact_staged = self.directory / f".{candidate.version}.artifact.tmp"
        artifact = self.directory / f"{candidate.version}.json"
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            if artifact.exists():
                raise FileExistsError(artifact)
            with artifact_staged.open("x", encoding="utf-8") as output:
                output.write(candidate.model_dump_json(indent=2) + "\n")
            artifact_staged.rename(artifact)
            with staged.open("x", encoding="utf-8") as output:
                output.write(json.dumps({"version": str(candidate.version)}) + "\n")
            staged.replace(pointer)
            self._cached = candidate
        except OSError as error:
            raise ArtifactUnavailable from error
        finally:
            with suppress(OSError):
                staged.unlink(missing_ok=True)
            with suppress(OSError):
                artifact_staged.unlink(missing_ok=True)


class BaselineService:
    def __init__(
        self, repository: SQLiteRepository, clock: Callable[[], datetime],
        interval: float, criteria: ReadinessCriteria,
    ) -> None:
        self.repository = repository
        self.clock = clock
        self.interval = interval
        self.criteria = criteria
        self.store = ArtifactStore(repository.path.parent / (repository.path.stem + "-baselines"))
        self.lock = Lock()

    def summary(self) -> BaselineSummary:
        return BaselineSummary(candidate=self.store.latest())

    def build(self, configuration: BaselineRequest, run_id: int) -> BaselineArtifact:
        if not self.lock.acquire(blocking=False):
            raise AnalysisBusy
        try:
            candidate = self._fit(configuration, run_id)
            self.store.write(candidate)
            return candidate
        finally:
            self.lock.release()

    def _fit(self, configuration: BaselineRequest, run_id: int) -> BaselineArtifact:
        previous = self.store.latest()
        end = self.clock()
        start = end - timedelta(days=configuration.days)
        limit = min(180_000, max(48_000, int(2 * 86_400 / self.interval) + 1))
        source = read_source(self.repository, start, end, limit=limit)
        with self.repository.analysis_rows(start, end, MAX_REPORT_ROWS + 1) as rows:
            report = analyze(rows, start=start, end=end, interval=self.interval,
                             limit=MAX_REPORT_ROWS, criteria=self.criteria)
        prepared = extract(source.observations, source.workloads, source.run_windows,
                           WINDOWS, self.interval, columns=COLUMNS)
        train = []
        first_held = []
        splits = {name: SplitSummary(split=name, rows=0, complete_rows=0, first_utc=None, last_utc=None) for name in SPLITS}
        for row in prepared:
            if row.split != "train":
                first_held.append(row)
                break
            train.append(row)

        decisions, general = feature_selection(train)
        profiles = fit_profiles(train, general)
        accumulators = {item.context: {"validation": HeldOut(), "test": HeldOut()} for item in profiles}
        selected_keys = [feature.feature for feature in general]
        scoped = {item.context: item for item in profiles if item.context != "general"}
        for row in chain(train, first_held, prepared):
            split = splits[row.split]
            split.rows += 1
            split.first_utc = split.first_utc or row.timestamp_utc
            split.last_utc = row.timestamp_utc
            split.complete_rows += bool(selected_keys) and all(row.features.get(key) is not None for key in selected_keys)
            if row.split == "train" or source.truncated or not profiles:
                continue
            accumulators["general"][row.split].observe(row, general, configuration.threshold, self.interval)
            owner_profile = scoped.get(row.workload) if row.workload_session_id is not None else None
            if owner_profile is not None:
                accumulators[owner_profile.context][row.split].observe(
                    row, owner_profile.features, configuration.threshold, self.interval,
                )

        evaluations = [
            ProfileEvaluation(context=context, validation=partitions["validation"].report("validation"),
                              test=partitions["test"].report("test"))
            for context, partitions in accumulators.items()
        ] if not source.truncated else []
        coverage = session_coverage(source.observations, source.runs, source.run_windows,
                                    source.start, source.end, self.interval, run_id)
        blockers = [f"{check.label} · {check.detail}" for check in report.readiness.checks if not check.met]
        if source.truncated:
            blockers.append("The feature source or session list was capped. Use a shorter complete window.")
        if not general:
            blockers.append("No training feature met the minimum sample count and variability requirements.")
        elif not evaluations or not (evaluations[0].validation.sufficient and evaluations[0].test.sufficient):
            blockers.append(
                f"Validation and test each need {MIN_HELD_OUT} complete selected-feature rows "
                f"and {MIN_HELD_OUT_SECONDS // 60} minutes of sample-supported time."
            )
        return BaselineArtifact(
            schema_version="trion-robust-v1", feature_schema=FEATURE_SCHEMA, version=uuid4(),
            previous_version=previous.version if previous else None, created_at_utc=self.clock(),
            configuration=configuration, sample_interval_seconds=self.interval, rolling_windows_seconds=list(WINDOWS),
            split_strategy="observed-count-v1", dataset=report.dataset, readiness=report.readiness,
            session_coverage=coverage, source_truncated=source.truncated, splits=list(splits.values()),
            decisions=decisions, profiles=profiles, evaluations=evaluations, evaluation_ready=not blockers, blockers=blockers,
        )

    def compare(self, candidate: BaselineArtifact | None) -> BaselineComparison:
        if candidate is None or not candidate.profiles:
            return BaselineComparison(
                version=candidate.version if candidate else None, observation_utc=None, workload=None,
                owner_labelled=False, profile=None, profile_source="unavailable",
                readiness_state=candidate.readiness.state if candidate else None,
                explanation="Build a candidate with enough valid training data to compare readings.", comparisons=[],
            )
        now = self.clock()
        source = read_source(self.repository, now - timedelta(seconds=max(WINDOWS) + 3 * self.interval), now, limit=1_000)
        row = None
        if not source.truncated:
            for item in extract(source.observations, source.workloads, source.run_windows, WINDOWS,
                                self.interval, columns=COLUMNS, partition=False):
                row = item
        fresh = row is not None and 0 <= (now - row.timestamp_utc).total_seconds() <= 3 * self.interval
        if not fresh or row is None:
            return BaselineComparison(
                version=candidate.version, observation_utc=row.timestamp_utc if row else None, workload=None,
                owner_labelled=False, profile=None, profile_source="unavailable", readiness_state=candidate.readiness.state,
                explanation="A recent, uncapped telemetry window is required for a comparison.", comparisons=[],
            )
        owner_labelled = row.workload_session_id is not None
        selected = pick_profile(candidate.profiles, row.workload, owner_labelled)
        return BaselineComparison(
            version=candidate.version, observation_utc=row.timestamp_utc, workload=row.workload, owner_labelled=owner_labelled,
            profile=selected.context if selected else None, readiness_state=candidate.readiness.state,
            profile_source=("general" if selected.context == "general" else "workload") if selected else "unavailable",
            explanation="Latest readings compared with candidate training ranges. Live deviation scores and alerts are disabled.",
            comparisons=[deviation(item, row.features.get(item.feature), candidate.configuration.threshold, offline=False)
                         for item in selected.features] if selected else [],
        )
