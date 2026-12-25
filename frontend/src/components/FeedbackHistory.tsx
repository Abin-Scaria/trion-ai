import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router'
import {
  feedbackRequest, outcomes, ratings, type FeedbackCard, type FeedbackRecord, type OutcomeCounts, type Readiness,
} from '../api/feedback'
import { FeedbackEditor } from './FeedbackEditor'
import { timestamp } from './format'

const pageSize = 15
const title = (id: string) => id.replaceAll('_', ' ').replaceAll('-', ' ')

export function FeedbackHistory({ ownerKey, refresh }: { ownerKey: string; refresh: number }) {
  const [rows, setRows] = useState<FeedbackCard[]>()
  const [readiness, setReadiness] = useState<Readiness>()
  const [scores, setScores] = useState<OutcomeCounts[]>()
  const [selected, setSelected] = useState<FeedbackRecord>()
  const [offset, setOffset] = useState(0)
  const [revision, setRevision] = useState(0)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [confirm, setConfirm] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [exportOffset, setExportOffset] = useState<number | null>(0)
  const [params, setParams] = useSearchParams()
  const id = params.get('feedback')

  useEffect(() => {
    const life = new AbortController()
    Promise.all([
      feedbackRequest<FeedbackCard[]>('/history?limit=' + pageSize + '&offset=' + offset, ownerKey, life.signal),
      feedbackRequest<Readiness>('/readiness', ownerKey, life.signal),
      feedbackRequest<OutcomeCounts[]>('/outcomes', ownerKey, life.signal),
    ]).then(([list, quality, summaries]) => {
      if (!life.signal.aborted) { setRows(list); setReadiness(quality); setScores(summaries); setError('') }
    }).catch(failure => { if (!life.signal.aborted) setError(failure.message) })
    return () => life.abort()
  }, [ownerKey, offset, revision, refresh])

  useEffect(() => {
    if (!id) return
    const life = new AbortController()
    feedbackRequest<FeedbackRecord>('/records/' + encodeURIComponent(id), ownerKey, life.signal)
      .then(record => { if (!life.signal.aborted) { setSelected(record); setConfirm(false) } })
      .catch(failure => { if (!life.signal.aborted) { setSelected(undefined); setError(failure.message) } })
    return () => life.abort()
  }, [id, ownerKey, revision, refresh])

  function select(id?: string) {
    const next = new URLSearchParams(params)
    if (id) next.set('feedback', id)
    else next.delete('feedback')
    setParams(next, { replace: true })
  }

  async function remove() {
    if (!id) return
    setError(''); setDeleting(true)
    try {
      await feedbackRequest('/records/' + id + '/delete', ownerKey, undefined, { body: { confirmation: 'DELETE' } })
      select(); setSelected(undefined); setConfirm(false); setNotice('Owner feedback deleted.')
      setOffset(0); setRevision(count => count + 1)
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'Deletion failed.') }
    finally { setDeleting(false) }
  }

  async function download() {
    if (exportOffset === null) return
    try {
      const data = await feedbackRequest<{next_offset: number | null}>('/export', ownerKey, undefined,
        { body: { offset: exportOffset, limit: 50 } })
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }))
      const link = document.createElement('a')
      link.href = url; link.download = 'trion-feedback.json'; link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      setExportOffset(data.next_offset)
      setNotice('Feedback dataset page exported locally.')
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'Export failed.') }
  }

  return <section className="hud-panel memory-panel memory-detail" aria-labelledby="feedback-history">
    <header><h2 id="feedback-history">Feedback history</h2>
      {!!readiness?.rows && exportOffset !== null && <button className="memory-button" onClick={() => void download()}>
        {exportOffset ? 'Export next dataset page' : 'Export feedback dataset'}</button>}</header>
    {error && <p className="memory-error" role="alert">{error} <button className="memory-button" onClick={() => {
      setError(''); setRevision(count => count + 1)
    }}>Retry</button></p>}
    {notice && <p role="status" className="memory-flash">{notice}</p>}
    {!rows && !error && <p role="status">Loading owner feedback…</p>}
    {readiness && <aside className="feedback-readiness">
      <strong>{readiness.state === 'review_candidate' ? 'Feedback ready for manual review' : 'Insufficient feedback for learning'}</strong>
      <p>{readiness.rows} saved · {readiness.attempted_rows} attempted · {readiness.comparable_labelled_reports} comparable labelled reports</p>
      {readiness.limitations.map(item => <p key={item}>{item}</p>)}
    </aside>}
    {rows?.length === 0 && <p className="memory-muted">No owner feedback is saved. Rate an assistant report or record an attempted recommendation.</p>}
    {!!rows?.length && <ul className="memory-timeline">{rows.map(item => <li key={item.id}>
      <button className="memory-record" aria-pressed={id === item.id} onClick={() => select(item.id)}>
        <strong>{ratings[item.rating]}</strong>
        <span>{item.scope} · {item.recommendation_id ? title(item.recommendation_id) : 'Response quality'} · {timestamp(item.created_utc)}</span>
        {item.attempted !== null && <small>{item.attempted ? 'Attempted · Owner outcome ' + outcomes[item.outcome] : 'Not attempted'}</small>}
      </button>
    </li>)}</ul>}
    <div className="memory-actions">
      {offset > 0 && <button className="memory-button" onClick={() => setOffset(offset - pageSize)}>Previous feedback</button>}
      {rows?.length === pageSize && <button className="memory-button" onClick={() => setOffset(offset + pageSize)}>More feedback</button>}
    </div>
    {!!scores?.length && <details className="memory-entry-detail">
      <summary>Previous recommendation outcomes</summary>
      <ul>{scores.map(item => <li key={item.scope + ':' + item.recommendation_id}>
        <strong>{item.scope} · {title(item.recommendation_id)}</strong>
        <p>{item.attempted} attempted · {item.helpful} helpful · {item.partially_helpful} partial · {item.unhelpful} unhelpful · {item.uncertain} uncertain</p>
        <p>{item.owner_resolved} owner-reported resolved · {item.measured_improvements} measured improvements / {item.comparable} comparable ·
          {' '}{item.not_attempted} not attempted · Last feedback {timestamp(item.last_feedback_utc)}</p>
      </li>)}</ul>
    </details>}
    {selected?.id === id && selected && <section className="feedback-readiness" aria-label="Edit saved feedback">
      <h3>Correct owner feedback</h3>
      <FeedbackEditor key={selected.id} reportId={selected.report_id} target={selected.target} existing={selected}
        memoryId={selected.memory_id ?? undefined} recommendationId={selected.recommendation_id ?? undefined}
        saved={record => { setSelected(record); setRevision(current => current + 1) }} />
      {confirm ? <><button className="memory-button memory-danger" disabled={deleting} onClick={() => void remove()}>Confirm feedback deletion</button>
        <button className="memory-button" onClick={() => setConfirm(false)}>Cancel feedback deletion</button></> :
        <button className="memory-button memory-danger" onClick={() => setConfirm(true)}>Delete this feedback</button>}
    </section>}
  </section>
}
