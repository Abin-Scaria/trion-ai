export const forecastsPath = '/api/v1/forecasts'

export type Resource = 'cpu' | 'ram' | 'storage'
export type Unit = 'percent' | 'bytes'

export interface HistoryPoint {
  timestamp_utc: string
  value: number
  observations: number
  segment: number
}

export interface ResourceHistory {
  resource: Resource
  unit: Unit
  bucket_seconds: number
  observed_utc: string | null
  observed_value: number | null
  capacity_bytes: number | null
  available_bytes: number | null
  volume: string | null
  missing_readings: number
  gap_count: number
  points: HistoryPoint[]
}

export interface ForecastHistory {
  start_utc: string
  end_utc: string
  truncated: boolean
  resources: ResourceHistory[]
}

interface Evaluation {
  stage: 'validation' | 'calibration' | 'test'
  start_utc: string
  end_utc: string
  forecasts: number
  methods: {
    algorithm: string
    metrics: {
      forecasts: number
      mae: number | null
      rmse: number | null
      median_absolute_error: number | null
      interval_coverage_pct: number | null
    }
  }[]
}

export interface HorizonForecast {
  resource: Resource
  horizon_seconds: number
  unit: Unit
  algorithm: string
  selection_reason: string
  training_first_utc: string | null
  training_last_utc: string | null
  training_buckets: number
  origin_utc: string | null
  target_utc: string | null
  observed_value: number | null
  forecast_value: number | null
  interval: { lower: number; upper: number; calibration_forecasts: number } | null
  configured_threshold: number | null
  saturation: string
  supporting_trend: string
  status: 'unavailable' | 'preliminary' | 'validated_for_review'
  evaluation_ready: boolean
  operational_ready: false
  evaluation: Evaluation[]
  limitations: string[]
}

interface StorageTrend {
  window_seconds: number
  observed_span_seconds: number
  buckets: number
  linear_bytes_per_day: number | null
  robust_bytes_per_day: number | null
  direction: string
}

interface Crossing {
  threshold_pct: number
  status: 'unavailable' | 'already_reached' | 'estimated_for_review'
  estimated_utc: string | null
  scenario_early_utc: string | null
  scenario_late_utc: string | null
  reason: string
}

export interface StorageOutlook {
  observation_utc: string | null
  used_bytes: number | null
  available_bytes: number | null
  capacity_bytes: number | null
  volume: string | null
  short_trend: StorageTrend
  long_trend: StorageTrend
  threshold: Crossing
  exhaustion: Crossing
}

export interface ForecastCandidate {
  version: string
  previous_version: string | null
  created_at_utc: string
  previous_holdout_cutoff_utc: string
  examined_through_utc: string
  operational_active: false
  dataset: { recorded_samples: number; coverage_pct: number | null }
  history: ForecastHistory
  forecasts: HorizonForecast[]
  storage: StorageOutlook
  limitations: string[]
}

export interface ForecastInventory {
  pipeline_ready: true
  build_in_progress: boolean
  latest: ForecastCandidate | null
  operational_active: false
}

export interface ForecastRequest {
  history_days: number
  utilization_bucket_seconds: 10 | 15 | 30 | 60
  storage_bucket_minutes: 15 | 30 | 60
  storage_threshold_pct: number
}

export async function buildForecast(configuration: ForecastRequest, signal: AbortSignal): Promise<void> {
  const response = await fetch(forecastsPath, {
    method: 'POST', signal, headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(configuration),
  })
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new Error(data?.detail?.message ?? 'Could not build a forecast candidate.')
  }
}
