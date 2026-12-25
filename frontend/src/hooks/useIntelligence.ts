import { useEffect, useState } from 'react'
import {
  readIntelligence, type AnalysisReading, type CollectorPerformance, type IntelligenceReport, type PreparationSummary,
} from '../api/intelligence'

export function useReading<T>(path: string, refresh: number): AnalysisReading<T> {
  const [reading, setReading] = useState<{ path: string; refresh: number; result: AnalysisReading<T> }>()
  useEffect(() => {
    const lifetime = new AbortController()
    let attempts = 0
    let timer: number
    async function load() {
      const signal = AbortSignal.any([lifetime.signal, AbortSignal.timeout(20_000)])
      const result = await readIntelligence<T>(path, signal)
      if (lifetime.signal.aborted) return
      setReading({ path, refresh, result })
      if (result.kind === 'busy' && attempts++ < 2) timer = window.setTimeout(load, 2000)
    }
    timer = window.setTimeout(load, 0)
    return () => {
      window.clearTimeout(timer)
      lifetime.abort()
    }
  }, [path, refresh])
  return reading?.path === path && reading.refresh === refresh ? reading.result : { kind: 'loading' }
}

export function useIntelligence(days: number, refresh: number) {
  return {
    report: useReading<IntelligenceReport>('/api/v1/intelligence/report?days=' + days, refresh),
    collector: useReading<CollectorPerformance>('/api/v1/intelligence/collector', refresh),
    preparation: useReading<PreparationSummary>('/api/v1/intelligence/preparation?days=' + days, refresh),
  }
}
