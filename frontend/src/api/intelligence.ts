export interface Distribution {
  count: number
  mean: number
  median: number
  minimum: number
  maximum: number
  sample_stddev: number | null
  mad: number
  iqr: number
  p05: number
  p25: number
  p75: number
  p95: number
}

export interface FeatureQuality {
  key: string
  label: string
  unit: 'percent' | 'bytes' | 'bytes_per_second'
  valid: number
  missing: number
  invalid: number
  excluded: number
  stats: Distribution | null
}

interface Gap {
  start_utc: string
  end_utc: string
  elapsed_seconds: number
}

export interface IntelligenceReport {
  dataset: {
    window_start_utc: string
    window_end_utc: string
    recorded_samples: number
    row_limit: number
    truncated: boolean
    earliest_utc: string | null
    latest_utc: string | null
    observation_seconds: number
    estimated_monitored_seconds: number
    expected_samples: number
    observed_samples: number
    coverage_pct: number | null
  }
  quality: {
    valid_samples: number
    incomplete_samples: number
    invalid_samples: number
    duplicate_timestamps: number
    invalid_timestamps: number
    valid_data_pct: number | null
    chronological: boolean | null
    acquisition_order_reversals: number
    partial_process_samples: number
    quality_flags: Record<string, number>
    configured_interval_seconds: number
    gap_threshold_seconds: number
    intervals: Distribution | null
    gap_count: number
    largest_gaps: Gap[]
    features: FeatureQuality[]
  }
  readiness: {
    state: 'insufficient_data' | 'collecting_data' | 'preliminary_analysis' | 'ready_for_baseline'
    criteria: { idle_cpu_max_pct: number; active_cpu_min_pct: number }
    checks: { label: string; met: boolean; detail: string }[]
    inferred_idle_samples: number
    inferred_active_samples: number
  }
}

export interface CollectorPerformance {
  successful_samples: number
  window_limit: number
  start_utc: string | null
  end_utc: string | null
  observed_seconds: number | null
  collector_wall_ms: Distribution | null
  backend_cpu_pct_one_core: number | null
  backend_rss_bytes: number | null
  intervals_seconds: Distribution | null
  logical_cpus?: number | null
  backend_cpu_pct_host?: number | null
  stage_wall_ms?: Record<string, Distribution>
}

export interface PreparationSummary {
  schema_version: string
  state: 'insufficient_data' | 'preliminary' | 'prepared'
  start_utc: string
  end_utc: string
  windows_seconds: number[]
  valid_timestamps: number
  duplicate_rows: number
  invalid_timestamps: number
  owner_labelled_rows: number
  sample_limit: number
  truncated: boolean
  coverage: {
    known_runs: number
    recorded_starts: number
    recorded_stops: number
    unclosed_runs: number
    expected_samples: number
    observed_samples: number
    coverage_pct: number | null
    unknown_observations: number
    unexpected_gaps: number
    between_closed_runs_gaps: number
    unknown_gaps: number
  }
  features: { name: string; unit: string; available_rows: number; training_rows: number }[]
  splits: {
    split: 'train' | 'validation' | 'test'
    rows: number
    complete_rows: number
    first_utc: string | null
    last_utc: string | null
  }[]
}

export const workloadLabels = {
  idle: 'Idle',
  browsing: 'Browsing',
  coding: 'Coding',
  video_playback: 'Video playback',
  gaming: 'Gaming',
  multitasking: 'Multitasking',
  other: 'Other',
  unlabelled: 'Unlabelled',
}
export type WorkloadCategory = keyof typeof workloadLabels

export interface WorkloadSession {
  id: string
  category: WorkloadCategory
  start_utc: string
  end_utc: string | null
  note: string | null
}

export interface WorkloadHistory {
  active: WorkloadSession | null
  recent: WorkloadSession[]
}

export type AnalysisReading<T> =
  | { kind: 'ready'; data: T }
  | { kind: 'loading' | 'unavailable' | 'busy' | 'error' }

export async function readIntelligence<T>(path: string, signal: AbortSignal): Promise<AnalysisReading<T>> {
  try {
    const response = await fetch(path, { signal, cache: 'no-store' })
    if (response.ok) return { kind: 'ready', data: await response.json() as T }
    if (response.status === 404) return { kind: 'unavailable' }
    if (response.status === 503 && (await response.json())?.detail?.code === 'analysis_busy') return { kind: 'busy' }
  } catch {
    // Failed transport, timeouts and invalid responses share the error state.
  }
  return { kind: 'error' }
}

export async function writeWorkload(
  active: WorkloadSession | null, category: WorkloadCategory, note: string, signal: AbortSignal,
): Promise<void> {
  const path = '/api/v1/workloads' + (active ? '/' + active.id + '/end' : '')
  const response = await fetch(path, {
    method: 'POST', signal, headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(active ? {} : { category, note: note || null }),
  })
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new Error(data?.detail?.message ?? 'Could not update the workload session.')
  }
}
