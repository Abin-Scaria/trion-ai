import type { ReactNode } from 'react'
import type { Reading, Telemetry } from '../hooks/useTelemetry'
import { freshness, qualityLabel, timestamp } from './format'

type Tone = 'good' | 'warn' | 'bad' | 'neutral'

export function Status({ children, tone = 'neutral' }: { children: ReactNode; tone?: Tone }) {
  return <span className={'status status-' + tone}><span aria-hidden="true" />{children}</span>
}

export function Connection({ health }: { health: Telemetry['health'] }) {
  if (health.kind === 'loading') return <Status>Connecting</Status>
  if (health.kind === 'error') return <Status tone="bad">Backend unavailable</Status>
  return <Status tone="good">Backend connected</Status>
}

export function ReadingState({ reading, subject }: { reading: Reading<unknown>; subject: string }) {
  if (reading.kind === 'ready') return null
  const message = {
    loading: 'Loading ' + subject + '…',
    empty: 'No ' + subject + ' available yet.',
    error: reading.data
      ? 'Could not refresh ' + subject + '. Showing the last received data.'
      : 'Could not load ' + subject + '. Check the local TRION backend.',
  }[reading.kind]
  return <p className={'reading-state ' + reading.kind} role="status">{message}</p>
}

export function SampleDetails({ time, stale, telemetry, flags, cached, interval }: {
  time: string
  stale: boolean
  telemetry: Telemetry
  flags: string[]
  cached: boolean
  interval?: number
}) {
  const age = freshness(time, stale, interval ?? telemetry.health.data?.sample_interval_seconds, telemetry.now)
  const label = age === 'Stale' ? age : cached ? 'Last received' : age
  return (
    <div className="sample-details">
      <Status tone={label === 'Current' ? 'good' : 'warn'}>{label}</Status>
      <span>Last updated <time dateTime={time}>{timestamp(time)}</time></span>
      <Status tone={flags.length ? 'warn' : 'neutral'}>{flags.length ? 'Quality flags' : 'No quality flags'}</Status>
      {flags.length > 0 && <span>{flags.map(qualityLabel).join(' · ')}</span>}
    </div>
  )
}

export function CollectorNote({ health }: { health: Telemetry['health'] }) {
  if (health.kind !== 'ready' || !health.data || health.data.status === 'ok') return null
  const notes: Record<string, string> = {
    collecting: 'The collector is preparing its first sample.',
    stale: 'The collector is reporting stale telemetry.',
    collector_stopped: 'The backend is reachable and the collector has stopped.',
  }
  return <p className="reading-state empty" role="status">{notes[health.data.status] ?? 'Collector status: ' + health.data.status}</p>
}
