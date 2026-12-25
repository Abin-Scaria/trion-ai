import { useEffect, useState } from 'react'
import { POLL_MS, readTelemetry, type HistoryMinutes, type Result } from '../api/telemetry'
import type { HealthReading, HistoryReading, LatestReading, TopProcessesReading } from '../api/types'

export type Reading<T> = {
  kind: Result<T>['kind'] | 'loading'
  data?: T
}

function update<T>(previous: Reading<T>, next: Result<T>): Reading<T> {
  return next.kind === 'error' ? { kind: 'error', data: previous.data } : next
}

const initial = {
  health: { kind: 'loading' } as Reading<HealthReading>,
  latest: { kind: 'loading' } as Reading<LatestReading>,
  history: { kind: 'loading' } as Reading<HistoryReading>,
  processes: { kind: 'loading' } as Reading<TopProcessesReading>,
  minutes: 15 as HistoryMinutes,
  now: 0,
}

export function useTelemetry(minutes: HistoryMinutes, historyNeeded: boolean, processesNeeded: boolean) {
  const [state, setState] = useState(initial)

  useEffect(() => {
    const lifetime = new AbortController()
    let timer: number

    async function poll() {
      const start = Date.now()
      const signal = AbortSignal.any([lifetime.signal, AbortSignal.timeout(4_000)])
      const [health, latest, history, processes] = await readTelemetry(minutes, start, signal, historyNeeded, processesNeeded)
      if (lifetime.signal.aborted) return

      const now = Date.now()
      setState(previous => ({
        health: update(previous.health, health),
        latest: update(previous.latest, latest),
        history: update(previous.minutes === minutes ? previous.history : initial.history, history),
        processes: update(previous.processes, processes),
        minutes,
        now,
      }))
      timer = window.setTimeout(poll, Math.max(0, POLL_MS - (now - start)))
    }

    timer = window.setTimeout(poll, 0)
    return () => {
      window.clearTimeout(timer)
      lifetime.abort()
    }
  }, [minutes, historyNeeded, processesNeeded])

  return { ...state, history: state.minutes === minutes ? state.history : initial.history }
}

export type Telemetry = ReturnType<typeof useTelemetry>
