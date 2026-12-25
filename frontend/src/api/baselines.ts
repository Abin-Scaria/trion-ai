import type { Distribution, PreparationSummary } from './intelligence'

export const baselinePath = '/api/v1/intelligence/baselines'

interface FeatureDecision {
  feature: string
  unit: string
  selected: boolean
  reason: string
  training_observations: number | null
  correlated_with: string | null
  correlation: number | null
}

interface FeatureProfile {
  feature: string
  unit: string
  count: number
  median: number
  mad: number
  iqr: number
  p05: number
  p95: number
  scale: number
  scale_method: 'mad' | 'iqr'
}

interface Deviation {
  feature: string
  unit: string
  observed: number | null
  median: number
  variability: number
  variability_method: 'mad' | 'iqr'
  p05: number
  p95: number
  score: number | null
  direction: 'high' | 'low' | 'at_median' | null
  explanation: string
}

interface EvaluationPartition {
  split: 'validation' | 'test'
  available_rows: number
  scored_rows: number
  supported_seconds: number
  sufficient: boolean
  threshold_crossings: number | null
  crossing_pct: number | null
  row_max_abs_score: Distribution | null
  example: { timestamp_utc: string; workload: string; deviation: Deviation } | null
}

export interface BaselineArtifact {
  version: string
  previous_version: string | null
  created_at_utc: string
  configuration: { days: number; threshold: number }
  decisions: FeatureDecision[]
  profiles: {
    context: string
    training_rows: number
    train_start_utc: string
    train_end_utc: string
    features: FeatureProfile[]
  }[]
  splits: PreparationSummary['splits']
  dataset: { coverage_pct: number | null }
  session_coverage: PreparationSummary['coverage']
  evaluations: { context: string; validation: EvaluationPartition; test: EvaluationPartition }[]
  evaluation_ready: boolean
  operational_active: false
  blockers: string[]
}

export interface BaselineSummary {
  pipeline_ready: true
  candidate: BaselineArtifact | null
  operational_active: false
}

export interface BaselineComparison {
  version: string | null
  observation_utc: string | null
  workload: string | null
  owner_labelled: boolean
  profile: string | null
  profile_source: 'workload' | 'general' | 'unavailable'
  operational_active: false
  explanation: string
  comparisons: Deviation[]
}

export async function buildCandidate(days: number, threshold: number, signal: AbortSignal): Promise<void> {
  const response = await fetch(baselinePath, {
    method: 'POST', signal, headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ days, threshold }),
  })
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new Error(data?.detail?.message ?? 'Could not build a baseline candidate.')
  }
}
