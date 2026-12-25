import type { HealthReading, HistoryReading, LatestReading, TopProcessesReading } from './types'

export const POLL_MS = 5_000
export type HistoryMinutes = 15 | 30 | 60

export type Result<T> =
  | { kind: 'ready'; data: T }
  | { kind: 'empty' }
  | { kind: 'error' }

async function get<T>(path: string, signal: AbortSignal): Promise<Result<T>> {
  try {
    const response = await fetch(path, { signal, cache: 'no-store' })
    if (response.ok) {
      return { kind: 'ready', data: await response.json() as T }
    }
    if (response.status === 503) {
      const error = await response.json()
      if (error?.detail?.code === 'no_samples') return { kind: 'empty' }
    }
  } catch {
    // Network failures, aborts and invalid JSON share the endpoint error state.
  }
  return { kind: 'error' }
}

export function readTelemetry(minutes: HistoryMinutes, now: number, signal: AbortSignal,
  historyNeeded: boolean, processesNeeded: boolean) {
  const query = new URLSearchParams({
    start: new Date(now - minutes * 60_000).toISOString(),
    end: new Date(now).toISOString(),
    limit: '1000',
  })

  return Promise.all([
    get<HealthReading>('/health', signal),
    get<LatestReading>('/api/v1/metrics/latest', signal),
    historyNeeded ? get<HistoryReading>('/api/v1/metrics/history?' + query, signal) : { kind: 'empty' } as const,
    processesNeeded ? get<TopProcessesReading>('/api/v1/processes/top?limit=10', signal) : { kind: 'empty' } as const,
  ])
}
