import type { Distribution, CollectorPerformance } from './intelligence'

export const intelligenceRoot = '/api/v1/intelligence'

export interface Reference {
  endpoint: string
  available: boolean
  captured_utc: string | null
  version: string | null
}

export interface ReadinessState {
  models: {
    key: string
    candidate_version: string | null
    preliminary_evaluation: boolean
    formally_ready: boolean
    operational_active: false
    blockers: string[]
    horizons: { horizon_seconds: number; preliminary: boolean; formally_ready: boolean; test_forecasts: number }[]
  }[]
}

export interface IntegratedSummary {
  as_of_utc: string
  telemetry_state: 'current' | 'stale' | 'unavailable'
  latest: { timestamp_utc: string; cpu_pct: number | null; ram_pct: number | null } | null
  dataset: { recorded_samples: number; coverage_pct: number | null } | null
  quality: { valid_samples: number; valid_data_pct: number | null; gap_count: number } | null
  monitoring: { recorded_runs: number; unclosed_runs: number; owner_sessions_returned: number; active_owner_category: string | null }
  readiness: ReadinessState
  sources: Record<string, Reference>
  limitations: string[]
}

export interface DriftAssessment {
  source_model: string | null
  training_rows: number
  recent_rows: number
  recent_from_utc: string
  recent_to_utc: string
  owner_labelled_recent: number
  columns: {
    feature: string; unit: string; training_valid: number; recent_valid: number; training_blocks: number; recent_blocks: number;
    training_median: number | null; recent_median: number | null; median_shift: number | null;
    training_iqr: number | null; recent_iqr: number | null; wasserstein: number | null; normalized_distance: number | null;
    ks_distance: number | null; status: string
  }[]
  limitations: string[]
}

interface ComparisonCohort {
  context: string
  statistical_batch_ms: number | null
  results: {
    rows: number; jointly_scoreable: number; incomplete_rows: number; first_utc: string | null; last_utc: string | null
    forest_scores: Distribution | null; statistical_scores: Distribution | null
    forest_crossings: number | null; statistical_crossings: number | null
    both: number | null; neither: number | null; forest_only: number | null; statistical_only: number | null
    inference_batch_ms: number | null
    strongest_utc: string | null; strongest_workload: string | null; associated_deviations: { feature: string; explanation: string }[]
  }
}

export interface ComparisonEvidence {
  evaluation: Reference
  start_utc: string | null
  end_utc: string | null
  fresh_rows: number
  baseline_version: string | null
  isolation_version: string | null
  statistical_threshold: number | null
  forest_threshold: number | null
  cohorts: ComparisonCohort[]
  limitations: string[]
}

export interface ForecastEvidence {
  evaluation: Reference
  start_utc: string | null
  calibration_end_utc: string | null
  end_utc: string | null
  candidate_version: string | null
  comparisons: {
    resource: string; horizon_seconds: number; unit: 'percent' | 'bytes'; frozen_algorithm: string
    calibration_count: number; test_count: number; empirical_radius: number | null; formal_ready: boolean
    methods: { algorithm: string; metrics: {
      forecasts: number; mae: number | null; rmse: number | null; median_absolute_error: number | null; interval_coverage_pct: number | null
    } }[]
  }[]
}

export interface PerformanceEvidence {
  rolling: CollectorPerformance
  run: {
    started_utc: string; ended_utc: string; elapsed_seconds: number; dashboard_rounds: number; request_failures: number
    backend_cpu_pct_one_core: number; backend_cpu_pct_host: number | null; rss_bytes: Distribution
    latency_ms: Record<string, Distribution>; collector: CollectorPerformance; conditions: string[]
  } | null
  anomaly_inference: ComparisonCohort[]
}
