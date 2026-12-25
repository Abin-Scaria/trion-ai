import { useState, type FormEvent } from 'react'
import { diagnosticScopes, type DiagnosticObservation, type DiagnosticReport } from '../api/diagnostics'
import { memoryRequest, type MemoryRecord, type OutcomeStatus, statuses, outcomeStatuses } from '../api/memory'
import { bytes, percent, rate, timestamp } from './format'
import { FeedbackEditor } from './FeedbackEditor'

const metrics: Record<string, string> = { cpu: 'Host CPU', memory: 'Host RAM', memory_used: 'RAM used',
  storage_used: 'Storage used', storage_free: 'Storage free', network_rx: 'Host download', network_tx: 'Host upload' }
export const metricLabel = (metric: string) => metrics[metric] ?? metric.replaceAll('_', ' ')
export function savedValue(item: DiagnosticObservation) {
  if (item.value === null) return 'Unavailable'
  if (item.unit === 'bytes') return bytes(item.value, item.value >= 2 ** 30 ? 'GiB' : 'MiB')
  if (item.unit === 'bytes_per_second') return rate(item.value)
  if (item.unit === 'percent') return percent(item.value)
  return item.value.toLocaleString('en-GB', { maximumFractionDigits: 2 }) + ' ' + item.unit.replaceAll('_', ' ')
}

function OutcomeEditor({ record, index, ownerKey, changed }: {
  record: MemoryRecord; index: number; ownerKey: string; changed(record: MemoryRecord): void
}) {
  const rec = record.snapshot.recommendations[index]
  const existing = record.outcomes.find(item => item.recommendation_id === rec.finding_id)
  const [attempted, setAttempted] = useState(existing?.attempted ?? false)
  const [status, setStatus] = useState<OutcomeStatus>(existing?.status ?? 'pending')
  const [notes, setNotes] = useState(existing?.notes ?? '')
  const [after, setAfter] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function save(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      let afterReportId = existing?.after?.source_report_id
      if (after) {
        const res = await fetch('/api/v1/diagnostics/report?scope=' + record.category, { cache: 'no-store', signal: AbortSignal.timeout(8000) })
        if (!res.ok) throw new Error('Could not capture the current diagnostic report.')
        const report: DiagnosticReport = await res.json()
        afterReportId = report.id
      }
      changed(await memoryRequest<MemoryRecord>('/records/' + record.id + '/outcomes', ownerKey, undefined,
        { body: { recommendation_id: rec.finding_id, attempted, status: attempted ? status : 'pending', notes,
          ...(after && attempted ? { after_report_id: afterReportId } : {}) } }))
      setAfter(false)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not save the outcome.')
    } finally { setBusy(false) }
  }
  return <details className="memory-entry-detail">
    <summary>{rec.action}</summary>
    <p>{rec.reason} {rec.limitation}</p>
    {existing && <p><strong>Owner-reported outcome</strong> · {existing.attempted ? outcomeStatuses[existing.status] : 'Unattempted'}
      {existing.notes ? ' · ' + existing.notes : ''}</p>}
    {existing?.after && <details className="memory-entry-detail">
      <summary>Before and after observations</summary>
      <p>Before {timestamp(record.captured_utc)} · After {timestamp(existing.after.captured_utc)}. This comparison does not establish the cause of any change.</p>
      <ul>{existing.after.observed.map(item => {
        const previous = record.snapshot.observed.find(value => value.metric === item.metric && value.unit === item.unit)
        return previous ? <li key={item.metric}>{metricLabel(item.metric)} · {savedValue(previous)} → {savedValue(item)}</li> : null
      })}</ul>
    </details>}
    {record.kind === 'incident' && <form className="memory-form" onSubmit={event => void save(event)}>
      <label className="memory-check"><input type="checkbox" checked={attempted}
        onChange={event => setAttempted(event.target.checked)} /> I attempted this recommendation</label>
      <label>Reported outcome<select disabled={!attempted} value={status} onChange={event => setStatus(event.target.value as OutcomeStatus)}>
        {Object.entries(outcomeStatuses).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
      </select></label>
      <label>Outcome notes<textarea maxLength={1000} value={notes} onChange={event => setNotes(event.target.value)} /></label>
      <label className="memory-check"><input type="checkbox" disabled={!attempted} checked={after}
        onChange={event => setAfter(event.target.checked)} /> Attach a new report as after evidence</label>
      {error && <p role="alert">{error}</p>}
      <button className="memory-button" disabled={busy}>Save owner outcome</button>
    </form>}
    <details className="memory-entry-detail">
      <summary>Record recommendation feedback</summary>
      <FeedbackEditor reportId={record.snapshot.source_report_id} target="recommendation" memoryId={record.id}
        recommendationId={rec.finding_id} saved={() => changed(record)} />
    </details>
  </details>
}

export function MemoryDetail({ record, ownerKey, changed, removed }: {
  record: MemoryRecord; ownerKey: string; changed(record: MemoryRecord): void; removed(): void
}) {
  const [title, setTitle] = useState(record.title)
  const [notes, setNotes] = useState(record.notes)
  const [status, setStatus] = useState(record.status)
  const [confirm, setConfirm] = useState(false)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  async function update(event: FormEvent) {
    event.preventDefault()
    setPending(true)
    setError('')
    try {
      changed(await memoryRequest<MemoryRecord>('/records/' + record.id, ownerKey, undefined,
        { method: 'PATCH', body: { title, notes, status } }))
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'Could not update the record.') }
    finally { setPending(false) }
  }
  async function remove() {
    setPending(true)
    setError('')
    try {
      await memoryRequest('/records/' + record.id + '/delete', ownerKey, undefined, { body: { confirmation: 'DELETE' } })
      removed()
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'Could not delete the record.') }
    finally { setPending(false) }
  }
  return <>
    <div className="memory-detail-title"><div><p className="hud-kicker">{diagnosticScopes[record.category]} · Historical evidence</p>
      <h2>{record.title}</h2></div><span className="memory-tag">{record.status ? statuses[record.status] : 'Diagnostic report'}</span></div>
    <p className="memory-muted">Captured {timestamp(record.captured_utc)} · Saved {timestamp(record.created_utc)}
      {' · '}Expires {timestamp(record.expires_utc)}</p>
    <details className="memory-entry-detail" open>
      <summary>Observed measurements</summary>
      <dl className="memory-observations">{record.snapshot.observed.map(item => <div key={item.metric}>
        <dt>{metricLabel(item.metric)}</dt><dd>{savedValue(item)}</dd>
        <small>{item.quality} at capture{item.observed_utc ? ' · ' + timestamp(item.observed_utc) : ''}</small>
      </div>)}</dl>
    </details>
    <details className="memory-entry-detail">
      <summary>Findings, possible contributors and limitations</summary>
      <ul>{record.snapshot.findings.map(item => <li key={item.id}>{item.title} · {item.status.replaceAll('_', ' ')}
        <p>{item.limitations.join(' ')}</p></li>)}
        {record.snapshot.inferred.map(item => <li key={item.finding_id}>Inferred · {item.explanation}
          <p>{[...item.alternatives, ...item.contradictions, ...item.missing_information].join(' ')}</p></li>)}</ul>
      {record.snapshot.limitations.map(item => <p key={item}>{item}</p>)}
      <p>Model readiness at capture · {record.snapshot.readiness.filter(item => item.formally_ready).length}
        {' formally ready; '}{record.snapshot.readiness.filter(item => item.operational_active).length} operational.</p>
    </details>
    <details className="memory-entry-detail">
      <summary>Evidence provenance</summary>
      <p>Source report <code>{record.snapshot.source_report_id}</code></p>
      <ul>{record.snapshot.evidence.map(item => <li key={item.id}>{item.label} · {
        record.evidence_availability.find(source => source.evidence_id === item.id)?.state.replaceAll('_', ' ') ?? 'Unknown'}
        {item.end_utc && ' · ' + timestamp(item.end_utc)}</li>)}</ul>
      <p>Preserved measurements describe the original observation. Source availability is checked against local retention.</p>
    </details>
    <h3>Recommendations and outcomes</h3>
    {record.snapshot.recommendations.length ? record.snapshot.recommendations.map((item, index) =>
      <OutcomeEditor key={item.finding_id} record={record} index={index} ownerKey={ownerKey} changed={changed} />)
      : <p className="memory-muted">This report had no recommendations.</p>}
    <h3>Owner notes</h3>
    <form className="memory-form" onSubmit={event => void update(event)}>
      <label>Title<input required maxLength={100} value={title} onChange={event => setTitle(event.target.value)} /></label>
      {status && <label>Incident status<select value={status} onChange={event => setStatus(event.target.value as typeof status)}>
        {Object.entries(statuses).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>}
      <label>Notes<textarea maxLength={1000} value={notes} onChange={event => setNotes(event.target.value)} /></label>
      {error && <p role="alert">{error}</p>}
      <button className="memory-button" disabled={pending}>Save changes</button>
    </form>
    <div className="memory-actions">
      {confirm ? <><button className="memory-button memory-danger" disabled={pending} onClick={() => void remove()}>Confirm deletion</button>
        <button className="memory-button" onClick={() => setConfirm(false)}>Cancel deletion</button></> :
        <button className="memory-button memory-danger" onClick={() => setConfirm(true)}>Delete this record</button>}
    </div>
  </>
}
