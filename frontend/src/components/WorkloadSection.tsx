import { useEffect, useRef, useState, type FormEvent } from 'react'
import { workloadLabels, writeWorkload, type WorkloadCategory, type WorkloadHistory } from '../api/intelligence'
import { useReading } from '../hooks/useIntelligence'
import { timestamp } from './format'
import { AnalysisState } from './IntelligenceSections'

export function WorkloadSection({ refresh }: { refresh: number }) {
  const [revision, setRevision] = useState(0)
  const reading = useReading<WorkloadHistory>('/api/v1/workloads', refresh + revision)
  const active = reading.kind === 'ready' ? reading.data.active : null
  const [category, setCategory] = useState<WorkloadCategory>('unlabelled')
  const [note, setNote] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const request = useRef<AbortController | null>(null)

  useEffect(() => () => request.current?.abort(), [])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (reading.kind !== 'ready' || request.current) return
    const controller = new AbortController()
    request.current = controller
    setPending(true)
    setError('')
    try {
      await writeWorkload(active, category, note.trim(), AbortSignal.any([controller.signal, AbortSignal.timeout(8000)]))
      if (!active) setNote('')
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : 'Could not update the workload session.')
    } finally {
      request.current = null
      if (!controller.signal.aborted) {
        setPending(false)
        setRevision(value => value + 1)
      }
    }
  }

  return <section className="section" aria-labelledby="workload-sessions">
    <div className="section-heading"><h2 id="workload-sessions">Owner-labelled workloads</h2></div>
    <AnalysisState reading={reading} subject="workload sessions" />
    {error && <p className="reading-state error" role="alert">{error}</p>}
    {reading.kind === 'ready' && <div className="panel analysis-panel">
      <p role="status">Current workload <strong>{active ? workloadLabels[active.category] : 'Unlabelled'}</strong>{active && ' · started ' + timestamp(active.start_utc)}</p>
      <p className="analysis-note">Labels apply from session start and are kept separate from inferred CPU workload groups.</p>
      <form onSubmit={submit} className="workload-form">
        {!active && <>
          <label>Workload category
            <select value={category} disabled={pending} onChange={event => setCategory(event.target.value as WorkloadCategory)}>
              {Object.entries(workloadLabels).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
            </select>
          </label>
          <label>Optional non-sensitive note
            <input value={note} maxLength={240} disabled={pending} onChange={event => setNote(event.target.value)} />
          </label>
        </>}
        <button type="submit" className="analysis-refresh" disabled={pending}>
          {active ? 'End workload session' : 'Start workload session'}
        </button>
      </form>
      {reading.data.recent.length > 0 ? <details className="analysis-features">
        <summary>Recent workload sessions ({reading.data.recent.length})</summary>
        <div className="table-scroll" role="region" aria-label="Workload history" tabIndex={0}>
          <table><thead><tr><th scope="col">Owner label</th><th scope="col">Start</th><th scope="col">End</th><th scope="col">Note</th></tr></thead>
            <tbody>{reading.data.recent.map(session => <tr key={session.id}>
              <th scope="row">{workloadLabels[session.category]}</th><td>{timestamp(session.start_utc)}</td>
              <td>{session.end_utc ? timestamp(session.end_utc) : 'Active'}</td><td>{session.note ?? '—'}</td></tr>)}</tbody>
          </table>
        </div>
      </details> : <p className="analysis-note">No workload sessions recorded.</p>}
    </div>}
  </section>
}
