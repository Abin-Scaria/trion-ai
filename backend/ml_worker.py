"""Run one explicitly requested training job in an isolated local process."""
import json
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import uuid4

from agent.collector import utc_now
from backend.baseline_models import BaselineArtifact, BaselineProfile
from backend.baseline_stats import COLUMNS, CONTEXTS, estimate, feature_selection, pick_profile, profile
from backend.baselines import ArtifactStore, ArtifactUnavailable
from backend.features import FEATURE_SCHEMA, TICK, monitoring_windows, session_coverage
from backend.intelligence import analyze
from backend.intelligence_service import MAX_REPORT_ROWS
from backend.ml_data import MAX_ROWS, audit_baseline, context_rows, fresh_cut, split_fresh
from backend.ml_forest import (
    MIN_TRAIN_ROWS, ModelBundle, compare_partition, fit_forest, prepare_matrix, validate_preprocessing, workload_eligible,
)
from backend.ml_models import FeatureInput, ModelCandidate, ModelComparison, ModelProfile, TrainingUnavailable, WorkerRequest
from backend.ml_store import ModelStore, versions
from backend.preparation import Source, read_source
from backend.sessions import SessionRepository
from backend.storage import SQLiteRepository


def baseline_cutoff(store: ArtifactStore, baseline: BaselineArtifact) -> datetime:
    """Preserve the maximum examined boundary over the baseline's ancestry."""
    cutoff = baseline.dataset.window_end_utc
    current = baseline
    visited = set()
    while current.previous_version is not None:
        if current.version in visited or len(visited) >= 128:
            raise TrainingUnavailable("Baseline ancestry is too large or inconsistent to verify a fresh cutoff.")
        visited.add(current.version)
        previous = store.read(current.previous_version)
        if previous is None:
            raise TrainingUnavailable("A previous baseline version is missing. Fresh evaluation cannot be verified.")
        cutoff = max(cutoff, previous.dataset.window_end_utc)
        current = previous
    return cutoff


def omit_straddling_sessions(source: Source, cutoff: datetime) -> Source:
    crossing = [item for item in source.workloads if item.start_utc <= cutoff
                and (item.end_utc is None or item.end_utc > cutoff)]
    if not crossing:
        return source
    end = max(item.end_utc or source.end for item in crossing)
    start = min(end, source.end)
    return replace(source, observations=[row for row in source.observations if row.stamp >= end], start=start,
                   run_windows=monitoring_windows(source.runs, start, source.end))


def create_candidate(request: WorkerRequest, clock: Callable[[], datetime] = utc_now) -> ModelCandidate:
    repo = SQLiteRepository(request.database)
    baseline_store = ArtifactStore(repo.path.parent / (repo.path.stem + "-baselines"))
    baseline = baseline_store.latest()
    if baseline is None or baseline.feature_schema != FEATURE_SCHEMA:
        raise TrainingUnavailable("Build a compatible statistical candidate before requesting an Isolation Forest.")
    general = pick_profile(baseline.profiles, "unlabelled", False)
    if general is None:
        raise TrainingUnavailable("The statistical candidate needs a general training profile.")
    audit, train = audit_baseline(repo, baseline, general)
    if not audit.replay_complete or baseline.source_truncated:
        raise TrainingUnavailable("The frozen statistical baseline could not be replayed from complete retained history.")
    decisions, selected = feature_selection(train)
    if len(selected) < 2:
        raise TrainingUnavailable("Training-only selection needs at least two usable features.")
    features = tuple(FeatureInput(feature=item.feature, unit=item.unit,
                                  transformation="log1p" if item.feature.startswith("network_") else "identity")
                     for item in selected)
    complete, matrix = prepare_matrix(train, FEATURE_SCHEMA, features)
    if len(complete) < MIN_TRAIN_ROWS:
        raise TrainingUnavailable("Isolation Forest needs at least 100 complete training rows.")
    historical = [estimate(item.feature, [row.features[item.feature] for row in complete]) for item in features]
    if any(item is None for item in historical):
        raise TrainingUnavailable("An input becomes constant in the complete training rows.")
    stored = ModelStore(repo.path)
    previous = stored.latest()
    cutoff = max(baseline_cutoff(baseline_store, baseline),
                 previous.examined_through_utc if previous else baseline.dataset.window_end_utc)
    now = clock()
    if now <= cutoff:
        raise TrainingUnavailable("The system clock has not advanced beyond the recorded evaluation cutoff.")
    fresh_start = min(now, cutoff + TICK)
    fresh_end = min(now, cutoff + timedelta(days=2))
    fresh = omit_straddling_sessions(read_source(repo, fresh_start, fresh_end, limit=MAX_ROWS), cutoff)
    cut = fresh_cut(fresh, request.interval)
    splits = split_fresh(fresh, cut, COLUMNS, tuple(baseline.rolling_windows_seconds), request.interval)

    with repo.analysis_rows(max(now - timedelta(days=14), baseline.dataset.window_start_utc), now, MAX_REPORT_ROWS + 1) as rows:
        readiness = analyze(rows, start=max(now - timedelta(days=14), baseline.dataset.window_start_utc), end=now,
                            interval=request.interval, limit=MAX_REPORT_ROWS, criteria=request.criteria)

    pools = {"general": (complete, [item for item in historical if item is not None], matrix)}
    sessions, _, context_capped = SessionRepository(repo).context_windows(
        complete[0].timestamp_utc, complete[-1].timestamp_utc + TICK,
    )
    closed = {str(item.id) for item in sessions if item.end_utc is not None and item.end_utc <= complete[-1].timestamp_utc}
    if not context_capped:
        for context in CONTEXTS:
            owner = [row for row in context_rows(complete, context) if row.workload_session_id in closed]
            if not workload_eligible(owner, closed, request.interval):
                continue
            scoped_rows, scoped_matrix = prepare_matrix(owner, FEATURE_SCHEMA, features)
            stats = [estimate(item.feature, [row.features[item.feature] for row in scoped_rows]) for item in features]
            if all(item is not None for item in stats):
                pools[context] = scoped_rows, [item for item in stats if item is not None], scoped_matrix

    forests = {}
    profiles = []
    evaluations = []
    validation_preprocessing = None
    examined = cutoff
    for context, (training, stats, inputs) in pools.items():
        model = fit_forest(inputs, request.configuration)
        forests[context] = model
        history = profile(training, stats, context)
        comparator = pick_profile(baseline.profiles, context, context != "general") or general
        profiles.append(ModelProfile(
            context=context, training_rows=len(training), first_utc=training[0].timestamp_utc,
            last_utc=training[-1].timestamp_utc, effective_max_samples=int(model.max_samples_),
            score_threshold=-float(model.offset_), historical=stats,
            training_sessions=len({row.workload_session_id for row in training if row.workload_session_id is not None}),
        ))
        validation_rows = context_rows(splits["validation"], context)
        validation = compare_partition(
            "validation", validation_rows, features, model, comparator, history, baseline.configuration.threshold,
            request.interval, permit_scores=not fresh.truncated,
        )
        if context == "general" and validation.forest_scores is not None:
            validation_preprocessing = validate_preprocessing(
                training, validation_rows, features, model, request.configuration, comparator, request.interval,
            )
        # The primary transform and threshold policy were fixed on training. The validation arm is descriptive.
        test = compare_partition(
            "test", context_rows(splits["test"], context), features, model, comparator, history,
            baseline.configuration.threshold, request.interval,
            permit_scores=not fresh.truncated and validation.forest_scores is not None,
        )
        for measured in (validation, test):
            if measured.forest_scores is not None and measured.last_utc is not None:
                examined = max(examined, measured.last_utc)
        evaluations.append(ModelComparison(context=context, validation=validation, test=test))

    normal = evaluations[0]
    blockers = [f"{check.label} · {check.detail}" for check in readiness.readiness.checks if not check.met]
    if fresh.truncated:
        blockers.append("Fresh observations or context sessions hit the bounded query cap.")
    if normal.validation.forest_scores is None or normal.test.forest_scores is None:
        blockers.append("Each fresh partition needs 100 jointly scoreable rows and 10 sample-supported minutes.")
    status = ("ready_for_evaluation_review" if not blockers else
              "preliminary_fresh_evaluation" if normal.validation.forest_scores is not None else "pending_fresh_data")
    coverage = session_coverage(fresh.observations, fresh.runs, fresh.run_windows, fresh.start, fresh.end,
                                request.interval, request.run_id)
    candidate = ModelCandidate(
        version=uuid4(), source_schema=FEATURE_SCHEMA, baseline_version=baseline.version, created_at_utc=clock(),
        configuration=request.configuration, libraries=versions(), artifact_checksum="", features=list(features),
        rolling_windows_seconds=baseline.rolling_windows_seconds,
        selection=decisions, profiles=profiles, dataset=readiness.dataset, readiness=readiness.readiness,
        session_coverage=coverage, previous_holdout_cutoff_utc=cutoff, examined_through_utc=examined,
        evaluation_status=status, evaluation_ready=not blockers, comparisons=evaluations,
        validation_preprocessing=validation_preprocessing, baseline_audit=audit,
        limitations=[
            "The initial comparison uses the saved statistical training partition. Its previously inspected holdouts are audited separately.",
            "Complete-case comparison can exclude periods with unavailable measurements.",
            "Threshold crossings on unlabelled telemetry describe score behaviour. Independent labels are needed to measure detection quality.",
            "Associated statistical deviations describe the observation and do not identify the tree model's cause.",
            "Operational scoring and activation are disabled.",
        ],
        blockers=blockers,
    )
    return stored.write(candidate, ModelBundle(FEATURE_SCHEMA, features, forests))


def main() -> None:
    request = WorkerRequest.model_validate_json(sys.stdin.read(16_384))
    try:
        candidate = create_candidate(request)
    except TrainingUnavailable as error:
        print(json.dumps({"blocked": str(error)}))
    except ArtifactUnavailable:
        print(json.dumps({"storage_error": True}))
    else:
        print(json.dumps({"version": str(candidate.version)}))


if __name__ == "__main__":
    main()
