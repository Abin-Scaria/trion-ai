import type { Distribution } from './intelligence'

export const modelsPath = '/api/v1/intelligence/models'

export interface ModelRequest {
  seed: number
  estimators: number
  max_samples: number
  contamination: 'auto' | number
}

interface Deviation {
  feature: string
  unit: string
  observed: number | null
  median: number
  variability: number
  p05: number
  p95: number
  score: number | null
  explanation: string
}

interface ComparisonPartition {
  split: 'validation' | 'test'
  rows: number
  jointly_scoreable: number
  first_utc: string | null
  last_utc: string | null
  forest_scores: Distribution | null
  statistical_scores: Distribution | null
  forest_crossings: number | null
  statistical_crossings: number | null
  forest_only: number | null
  statistical_only: number | null
  both: number | null
  neither: number | null
  inference_per_row_us: number | null
  associated_deviations: Deviation[]
  strongest_utc: string | null
  strongest_workload: string | null
  strongest_score: number | null
  feature_distributions: Record<string, Distribution>
}

export interface ModelCandidate {
  version: string
  baseline_version: string
  created_at_utc: string
  configuration: ModelRequest
  artifact_checksum: string
  previous_holdout_cutoff_utc: string
  examined_through_utc: string
  evaluation_status: string
  evaluation_ready: boolean
  operational_active: false
  features: { feature: string; unit: string; transformation: 'identity' | 'log1p' }[]
  profiles: { context: string; training_rows: number; first_utc: string; last_utc: string; effective_max_samples: number; score_threshold: number }[]
  dataset: { recorded_samples: number; coverage_pct: number | null }
  session_coverage: { coverage_pct: number | null; observed_samples: number; expected_samples: number }
  baseline_audit: {
    replay_complete: boolean
    owner_labelled_rows: number
    near_zero_scale_features: string[]
    training_correlations: Record<string, number>
    partitions: {
      split: string; rows: number; scoreable: number; any_crossings: number; multiple_crossings: number;
      features: { feature: string; unit: string; missing_or_invalid: number; crossings: number;
        sole_crossings: number; distribution: Distribution | null }[]
    }[]
  }
  comparisons: { context: string; validation: ComparisonPartition; test: ComparisonPartition }[]
  validation_preprocessing: {
    rows: number; spearman: number | null; identity_crossings: number; log1p_crossings: number;
    identity_scores: Distribution; log1p_scores: Distribution
  } | null
  blockers: string[]
}

export interface ModelInventory {
  pipeline_ready: true
  training_available: boolean
  training_in_progress: boolean
  candidates: { version: string; created_at_utc: string; evaluation_status: string }[]
  latest: ModelCandidate | null
}

export interface ModelEvidence {
  observation_utc: string | null
  workload: string | null
  profile: string | null
  row_complete: boolean
  operational_score: null
  comparisons: Deviation[]
  explanation: string
}

export async function trainIsolationForest(configuration: ModelRequest, signal: AbortSignal): Promise<void> {
  const response = await fetch(modelsPath, {
    method: 'POST', signal, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(configuration),
  })
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(error?.detail?.message ?? 'Could not train an Isolation Forest candidate.')
  }
}
