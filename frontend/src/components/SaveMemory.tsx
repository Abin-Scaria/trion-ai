import { BookmarkPlus } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { memoryRequest, useOwnerKey, type MemoryRecord } from '../api/memory'
import { diagnosticScopes, type Scope } from '../api/diagnostics'

export function SaveMemory({ reportId, scope }: { reportId: string; scope: Scope }) {
  const key = useOwnerKey()
  const [title, setTitle] = useState(diagnosticScopes[scope] + ' diagnostic')
  const [kind, setKind] = useState<'diagnostic' | 'incident'>('diagnostic')
  const [notes, setNotes] = useState('')
  const [saving, setSaving] = useState(false)
  const [record, setRecord] = useState<MemoryRecord>()
  const [error, setError] = useState('')
  async function save(event: FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError('')
    try {
      setRecord(await memoryRequest<MemoryRecord>('/records', key, undefined,
        { body: { report_id: reportId, kind, title, notes } }))
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not save this report.')
    } finally { setSaving(false) }
  }
  return <details className="memory-save">
    <summary><BookmarkPlus size={15} aria-hidden="true" /> Save to System Memory</summary>
    {record ? <p role="status">Saved locally. <Link to={'/memory?record=' + record.id}>View saved record</Link></p> :
      !key ? <p><Link to="/memory">Unlock System Memory</Link> to save this evidence.</p> :
        <form className="memory-form" onSubmit={event => void save(event)}>
          <label>Save as<select value={kind} onChange={event => setKind(event.target.value as typeof kind)}>
            <option value="diagnostic">Diagnostic report</option><option value="incident">Open incident</option>
          </select></label>
          <label>Title<input value={title} required maxLength={100} onChange={event => setTitle(event.target.value)} /></label>
          <label>Owner notes<textarea maxLength={1000} value={notes} onChange={event => setNotes(event.target.value)}
            placeholder="Optional context. Keep credentials and private paths out of notes." /></label>
          {error && <p role="alert">{error}</p>}
          <button type="submit" className="memory-button memory-primary" disabled={saving}>Confirm local save</button>
        </form>}
  </details>
}
