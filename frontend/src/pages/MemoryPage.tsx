import { Archive, Clock3, Database, Download, LockKeyhole, Search, ShieldCheck } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import { diagnosticScopes, type Scope } from '../api/diagnostics'
import {
  lockOwner, MemoryError, memoryRequest, setOwnerKey, statuses, useOwnerKey, type MemoryCard, type MemoryRecord,
  type MemorySettings, type MemorySummary,
} from '../api/memory'
import { MemoryDetail } from '../components/MemoryDetail'
import { FeedbackHistory } from '../components/FeedbackHistory'
import { timestamp } from '../components/format'
import './memory.css'

const perPage = 15
const initial = { q: '', category: '', kind: '', status: '', start: '', end: '' }

function Unlock() {
  const [draft, setDraft] = useState('')
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  async function unlock(event: FormEvent) {
    event.preventDefault()
    setPending(true)
    setError('')
    try {
      await memoryRequest<MemorySummary>('/summary', draft.trim())
      setOwnerKey(draft.trim())
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'System Memory could not be unlocked.') }
    finally { setPending(false) }
  }
  return <section className="hud-panel memory-locked" aria-labelledby="memory-lock-title">
    <LockKeyhole aria-hidden="true" />
    <h2 id="memory-lock-title">Owner access required</h2>
    <p>From the project virtual environment, run <code>python -m backend.memory_access</code> to read the local key.</p>
    <form className="memory-form" onSubmit={event => void unlock(event)}>
      <label>System Memory owner key<input type="password" autoComplete="off" spellCheck={false}
        required maxLength={64} value={draft} onChange={event => setDraft(event.target.value)} /></label>
      {error && <p role="alert">{error}</p>}
      <button className="memory-button memory-primary" disabled={pending}>Unlock System Memory</button>
    </form>
  </section>
}

function Retention({ summary, ownerKey, changed }: { summary: MemorySummary; ownerKey: string; changed(message: string): void }) {
  const [days, setDays] = useState(String(summary.settings.retention_days))
  const [detail, setDetail] = useState(summary.settings.response_detail)
  const [confirm, setConfirm] = useState(false)
  const [clear, setClear] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function apply(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const update = await memoryRequest<{settings: MemorySettings; expired_records_deleted: number}>('/settings', ownerKey,
        undefined, { method: 'PUT', body: { settings: { retention_days: Number(days), response_detail: detail },
          confirm_expiration: confirm } })
      changed(update.expired_records_deleted ? 'Policy saved. Expired records were removed.' : 'Memory policy saved.')
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'Could not update the policy.') }
    finally { setBusy(false) }
  }
  async function erase(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const result = await memoryRequest<{deleted: number}>('/clear', ownerKey, undefined, { body: { confirmation: clear } })
      setClear('')
      changed(result.deleted + ' saved records removed.')
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'Could not clear memory.') }
    finally { setBusy(false) }
  }
  return <section className="hud-panel memory-panel" aria-labelledby="memory-retention">
    <h2 id="memory-retention"><Clock3 size={18} aria-hidden="true" /> Retention and preferences</h2>
    <p className="memory-muted">Retention starts when a record is saved. This policy applies to archived reports, outcomes, and feedback.</p>
    <form className="memory-form" onSubmit={event => void apply(event)}>
      <label>Keep saved records for (days)<input type="number" required min={1} max={365} value={days}
        onChange={event => setDays(event.target.value)} /></label>
      <label>Assistant response detail<select value={detail} onChange={event => setDetail(event.target.value as typeof detail)}>
        <option value="standard">Standard</option><option value="concise">Concise</option><option value="detailed">Detailed</option>
      </select></label>
      {Number(days) < summary.settings.retention_days && <label className="memory-check"><input type="checkbox" checked={confirm}
        onChange={event => setConfirm(event.target.checked)} /> Remove records older than the new retention window</label>}
      <button className="memory-button" disabled={busy}>Apply memory settings</button>
    </form>
    <details className="memory-entry-detail">
      <summary>Clear saved memory</summary>
      <form className="memory-form" onSubmit={event => void erase(event)}>
        <p>Clears saved records, outcomes, and feedback. Local telemetry and exported files are separate.</p>
        <label>Type CLEAR SYSTEM MEMORY<input value={clear} onChange={event => setClear(event.target.value)} /></label>
        <button className="memory-button memory-danger" disabled={busy || clear !== 'CLEAR SYSTEM MEMORY'}>Clear saved records</button>
      </form>
    </details>
    {error && <p role="alert">{error}</p>}
  </section>
}

function Workspace({ ownerKey }: { ownerKey: string }) {
  const [summary, setSummary] = useState<MemorySummary>()
  const [records, setRecords] = useState<MemoryCard[]>()
  const [detail, setDetail] = useState<MemoryRecord>()
  const [draft, setDraft] = useState(initial)
  const [filters, setFilters] = useState(initial)
  const [offset, setOffset] = useState(0)
  const [revision, setRevision] = useState(0)
  const [error, setError] = useState('')
  const [detailError, setDetailError] = useState('')
  const [notice, setNotice] = useState('')
  const [selection, setSelection] = useState<string[]>([])
  const [params, setParams] = useSearchParams()
  const recordId = params.get('record')
  const select = (id?: string) => setParams(id ? { record: id } : {}, { replace: true })

  useEffect(() => {
    const lifetime = new AbortController()
    const query = new URLSearchParams({ limit: String(perPage), offset: String(offset) })
    for (const [key, value] of Object.entries(filters)) {
      if (value) query.set(key, key === 'start' || key === 'end' ? value + 'T00:00:00Z' : value)
    }
    Promise.all([memoryRequest<MemorySummary>('/summary', ownerKey, lifetime.signal),
      memoryRequest<MemoryCard[]>('/records?' + query, ownerKey, lifetime.signal)]).then(([data, cards]) => {
      if (!lifetime.signal.aborted) { setSummary(data); setRecords(cards); setError('') }
    }).catch(failure => {
      if (lifetime.signal.aborted) return
      if (failure instanceof MemoryError && failure.status === 403) setOwnerKey('')
      else setError(failure instanceof Error ? failure.message : 'System Memory could not be reached.')
    })
    return () => lifetime.abort()
  }, [ownerKey, filters, offset, revision])

  useEffect(() => {
    if (!recordId) return
    const lifetime = new AbortController()
    memoryRequest<MemoryRecord>('/records/' + encodeURIComponent(recordId), ownerKey, lifetime.signal)
      .then(data => { if (!lifetime.signal.aborted) { setDetail(data); setDetailError('') } })
      .catch(failure => { if (!lifetime.signal.aborted) setDetailError(failure.message) })
    return () => lifetime.abort()
  }, [ownerKey, recordId, revision])

  function applyFilters(event: FormEvent) {
    event.preventDefault()
    setRecords(undefined)
    setOffset(0)
    setFilters({ ...draft })
  }

  function change(message: string) { setNotice(message); setRevision(current => current + 1) }
  async function download() {
    setError('')
    try {
      const data = await memoryRequest('/export', ownerKey, undefined, { body: { ids: selection } })
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }))
      const link = document.createElement('a')
      link.href = url
      link.download = 'trion-system-memory.json'
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      setNotice('Selected records exported locally.')
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'Export failed.') }
  }
  const shown = recordId === detail?.id ? detail : undefined
  return <>
    {notice && <p className="memory-flash" role="status">{notice}</p>}
    {error && <div className="memory-error" role="alert">{error} <button className="memory-button" onClick={() => {
      setError(''); setRevision(current => current + 1)
    }}>Retry</button></div>}
    {!summary && !error && <p role="status">Loading System Memory…</p>}
    {summary && <>
      <div className="memory-stats" aria-label="Memory summary">
        {[
          ['Saved records', String(summary.total), summary.diagnostics + ' diagnostic reports'],
          ['Open incidents', String(summary.open_incidents), 'Includes under review and unresolved'],
          ['Resolved incidents', String(summary.resolved_incidents), 'Owner-set status'],
          ['Saved data', summary.payload_bytes >= 1024 ? (summary.payload_bytes / 1024).toFixed(1) + ' KiB' : summary.payload_bytes + ' B',
            summary.total + ' of ' + summary.record_limit + ' records'],
        ].map(([title, value, description]) => <article className="hud-panel memory-stat" key={title}>
          <span>{title}</span><strong>{value}</strong><small>{description}</small>
        </article>)}
      </div>
      <div className="memory-layout">
        <section className="hud-panel memory-panel" aria-labelledby="memory-timeline">
          <header><h2 id="memory-timeline"><Archive size={18} aria-hidden="true" /> Diagnostic timeline</h2>
            <span className="memory-tag">{summary.search_mode === 'fts5' ? 'FTS5 search' : 'Keyword search'}</span></header>
          <form className="memory-filters memory-form" onSubmit={applyFilters}>
            <label className="memory-search">Search saved memory<input type="search" value={draft.q} maxLength={100}
              placeholder="Search titles, notes or findings" onChange={event => setDraft({ ...draft, q: event.target.value })} /></label>
            <label>Resource<select value={draft.category} onChange={event => setDraft({ ...draft, category: event.target.value })}>
              <option value="">All resources</option>{Object.entries(diagnosticScopes).map(([value, label]) =>
                <option value={value} key={value}>{label}</option>)}
            </select></label>
            <label>Type<select value={draft.kind} onChange={event => setDraft({ ...draft, kind: event.target.value })}>
              <option value="">All types</option><option value="diagnostic">Diagnostic</option><option value="incident">Incident</option>
            </select></label>
            <label>Incident status<select value={draft.status} onChange={event => setDraft({ ...draft, status: event.target.value })}>
              <option value="">Any status</option>{Object.entries(statuses).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select></label>
            <label>Saved from (UTC)<input type="date" value={draft.start} onChange={event => setDraft({ ...draft, start: event.target.value })} /></label>
            <label>Saved before (UTC)<input type="date" value={draft.end} onChange={event => setDraft({ ...draft, end: event.target.value })} /></label>
            <button className="memory-button memory-primary"><Search size={15} aria-hidden="true" /> Search</button>
          </form>
          {!records && !error && <p className="memory-muted" role="status">Loading saved records…</p>}
          {records?.length === 0 && <div className="memory-empty">
            <Archive size={23} aria-hidden="true" />
            <h3>{summary.total ? 'No records match these filters' : 'No saved memories yet'}</h3>
            <p>{summary.total ? 'Change the search or filters to see more records.' : 'Run a diagnostic, then choose Save to System Memory on its report.'}</p>
            {!summary.total && <Link to="/intelligence#diagnostics-heading">Open diagnostics</Link>}
          </div>}
          {!!records?.length && <ul className="memory-timeline">{records.map(record => <li key={record.id}>
            <input type="checkbox" aria-label={'Select for export: ' + record.title} checked={selection.includes(record.id)}
              disabled={selection.length >= 10 && !selection.includes(record.id)}
              onChange={() => setSelection(current => current.includes(record.id) ? current.filter(id => id !== record.id) : [...current, record.id])} />
            <button type="button" className="memory-record" aria-pressed={recordId === record.id} onClick={() => {
              setDetailError(''); select(record.id)
            }}>
              <strong>{record.title}</strong>
              <span>{diagnosticScopes[record.category as Scope]} · {timestamp(record.captured_utc)}</span>
              <small>{record.relevance.join(' · ')}{record.has_improved_outcome && ' · Owner reported improvement'}</small>
            </button><span className="memory-tag">{record.status ? statuses[record.status] : 'Diagnostic'}</span>
          </li>)}</ul>}
          <div className="memory-actions">
            {offset > 0 && <button className="memory-button" onClick={() => setOffset(offset - perPage)}>Previous</button>}
            {records?.length === perPage && <button className="memory-button" onClick={() => setOffset(offset + perPage)}>Next</button>}
            {!!selection.length && <button className="memory-button" onClick={() => void download()}><Download size={15} aria-hidden="true" />
              Export selected ({selection.length})</button>}
          </div>
        </section>
        <Retention key={summary.settings.retention_days + ':' + summary.settings.response_detail} summary={summary}
          ownerKey={ownerKey} changed={message => { setSelection([]); setDetail(undefined); change(message) }} />
      </div>
      {recordId && <section className="hud-panel memory-panel memory-detail" aria-label="Saved memory details">
        {detailError ? <p role="alert">{detailError}</p> : shown ? <MemoryDetail key={shown.id} record={shown} ownerKey={ownerKey}
          changed={updated => { setDetail(updated); change('Saved changes locally.') }}
          removed={() => { select(); setDetail(undefined); setSelection(items => items.filter(id => id !== recordId)); change('Saved record deleted.') }} />
          : <p role="status">Loading historical evidence…</p>}
      </section>}
      <FeedbackHistory ownerKey={ownerKey} refresh={revision} />
    </>}
  </>
}

export function MemoryPage() {
  const key = useOwnerKey()
  const [lockError, setLockError] = useState('')
  const [locking, setLocking] = useState(false)
  async function lock() {
    setLocking(true)
    setLockError('')
    try { await lockOwner() }
    catch { setLockError('The desktop session could not be revoked. Retry or lock Windows to stop desktop authorization.') }
    finally { setLocking(false) }
  }
  return <div className="assistant-hud memory-hud">
    <header className="hud-heading"><div>
      <p className="hud-kicker"><span /> TRION AI / LOCAL ARCHIVE</p>
      <h1>System Memory</h1>
      <p>Saved diagnostics, incidents and owner-reported outcomes</p>
    </div>
    {key ? <button className="memory-button" disabled={locking} onClick={() => void lock()}><LockKeyhole size={16} aria-hidden="true" /> Lock memory</button> :
      <span className="hud-connection"><ShieldCheck size={16} aria-hidden="true" /> Owner-controlled</span>}
    </header>
    {lockError && <p className="memory-error" role="alert">{lockError}</p>}
    {key ? <Workspace key={key} ownerKey={key} /> : <Unlock />}
    <p className="memory-foot"><Database size={14} aria-hidden="true" /> Saved records are stored in local SQLite.</p>
  </div>
}
