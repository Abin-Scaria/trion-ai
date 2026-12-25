import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import {
  feedbackRequest, outcomes, ratings, type Evaluation, type FeedbackRecord, type Rating, type ReportedOutcome, type Target,
} from '../api/feedback'
import { memoryRequest, useOwnerKey, type MemoryCard, type MemoryRecord } from '../api/memory'
import { bytes, percent, rate, timestamp } from './format'

const stateLabel = {
  insufficient_evidence: 'Insufficient evidence',
  no_clear_change: 'No clear change',
  observed_improvement: 'Measured improvement',
  observed_deterioration: 'Measured deterioration',
}

function value(number: number | null, unit: string) {
  if (number === null) return 'Unavailable'
  if (unit === 'percent') return percent(number)
  if (unit === 'bytes') return bytes(number, number < 2 ** 30 ? 'MiB' : 'GiB')
  if (unit === 'bytes_per_second') return rate(number)
  if (unit === 'percent_one_core') return percent(number) + ' of one logical core'
  return number.toFixed(2)
}

export function EvaluationDetails({ result }: { result: Evaluation }) {
  return <section className="feedback-comparison" aria-label="Before-and-after evidence">
    <h4>{stateLabel[result.state]}</h4>
    {([['Before', result.before_window], ['After', result.after_window]] as const).map(([label, window]) =>
      window && <p key={label}>{label} · {timestamp(window.to_utc)} · {window.samples}/{window.expected ?? '?'} samples ·{' '}
        {window.workload ?? 'Unlabelled workload'} · {window.continuous ? 'Continuous' : 'Gap or missing evidence'}</p>)}
    {result.changes.length > 0 && <div className="table-scroll">
      <table><thead><tr><th>Resource</th><th>Before</th><th>After</th><th>Assessment</th></tr></thead>
        <tbody>{result.changes.map(item => <tr key={item.metric}>
          <th scope="row">{item.metric.replaceAll('_', ' ')}</th><td>{value(item.before, item.unit)}</td>
          <td>{value(item.after, item.unit)}</td><td>{item.comparable ? item.direction.replaceAll('_', ' ') : 'Not comparable'}</td>
        </tr>)}</tbody>
      </table>
    </div>}
    {result.limitations.map(item => <p key={item}>{item}</p>)}
    {[...new Set(result.changes.map(item => item.note).filter(Boolean))].map(note => <p key={note}>{note}</p>)}
  </section>
}

interface EditorProps {
  reportId: string; target: Target; memoryId?: string; recommendationId?: string; existing?: FeedbackRecord;
  suggested?: Rating; saved(record: FeedbackRecord): void
}

export function FeedbackEditor({ reportId, target, memoryId, recommendationId, existing, suggested, saved }: EditorProps) {
  const ownerKey = useOwnerKey()
  const [rating, setRating] = useState<Rating>(suggested ?? existing?.rating ?? 'helpful')
  const [attempted, setAttempted] = useState(existing?.attempted ?? false)
  const [outcome, setOutcome] = useState<ReportedOutcome>(existing?.outcome ?? 'pending')
  const [notes, setNotes] = useState(existing?.notes ?? '')
  const [evaluation, setEvaluation] = useState<Evaluation | null>(existing?.evaluation ?? null)
  const [after, setAfter] = useState<string>()
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState<'save' | 'compare'>()
  const recommendation = target === 'recommendation'
  const selectedRatings = Object.entries(ratings).filter(([key]) => recommendation ?
    key !== 'incorrect_explanation' : ['helpful', 'partially_helpful', 'not_helpful', 'incorrect_explanation'].includes(key))

  function choose(next: Rating) {
    setRating(next)
    if (next === 'not_attempted') { setAttempted(false); setOutcome('pending'); setAfter(undefined); setEvaluation(null) }
    if (next === 'problem_resolved' || next === 'problem_persists' || next === 'outcome_uncertain') {
      setAttempted(true)
      setOutcome(next === 'problem_resolved' ? 'resolved' : next === 'problem_persists' ? 'persists' : 'uncertain')
    }
  }

  async function followUp() {
    setBusy('compare'); setError(''); setMessage('')
    try {
      const result = await feedbackRequest<Evaluation>('/follow-up', ownerKey, undefined,
        { body: { memory_id: memoryId, recommendation_id: recommendationId } })
      setEvaluation(result)
      setAfter(result.after_report_id)
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'Follow-up diagnostic failed.') }
    finally { setBusy(undefined) }
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    setBusy('save'); setError(''); setMessage('')
    const effective = recommendation && !attempted ? 'not_attempted' : rating
    const body = {
      rating: effective, attempted: recommendation ? attempted : null,
      outcome: recommendation && attempted ? outcome : 'pending', notes, ...(after && attempted ? { after_report_id: after } : {}),
    }
    try {
      const record = await feedbackRequest<FeedbackRecord>(existing ? '/records/' + existing.id : '/records', ownerKey, undefined,
        { method: existing ? 'PATCH' : 'POST', body: existing ? body : { ...body, report_id: reportId, target,
          ...(memoryId ? { memory_id: memoryId } : {}), ...(recommendationId ? { recommendation_id: recommendationId } : {}) } })
      setMessage('Owner feedback saved locally.')
      saved(record)
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'Feedback could not be saved.') }
    finally { setBusy(undefined) }
  }

  if (!ownerKey) return <p><Link to="/memory">Unlock System Memory</Link> to record owner feedback.</p>
  return <form className="memory-form feedback-editor" onSubmit={event => void save(event)}>
    <label>Rating<select value={rating} onChange={event => choose(event.target.value as Rating)}>
      {selectedRatings.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    </select></label>
    {recommendation && <>
      <label className="memory-check"><input type="checkbox" checked={attempted}
        onChange={event => {
          setAttempted(event.target.checked)
          if (!event.target.checked) { setOutcome('pending'); setAfter(undefined); setEvaluation(null) }
          else if (rating === 'not_attempted') setRating('helpful')
        }} /> Recommendation attempted</label>
      <label>Owner-reported outcome<select value={outcome} disabled={!attempted}
        onChange={event => setOutcome(event.target.value as ReportedOutcome)}>
        {Object.entries(outcomes).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      <button type="button" className="memory-button" disabled={!attempted || Boolean(busy)}
        onClick={() => void followUp()}>{busy === 'compare' ? 'Evaluating follow-up…' : 'Run follow-up diagnostic'}</button>
    </>}
    {evaluation && <EvaluationDetails result={evaluation} />}
    <label>Feedback notes<textarea value={notes} maxLength={1000} onChange={event => setNotes(event.target.value)}
      placeholder="Optional. Keep personal information and credentials out of notes." /></label>
    {message && <p role="status">{message}</p>}
    {error && <p className="memory-error" role="alert">{error}</p>}
    <button className="memory-button memory-primary" disabled={Boolean(busy)}>Confirm owner feedback</button>
  </form>
}

export function AssistantFeedback({ reportId, proposed }: { reportId: string; proposed?: Rating | null }) {
  const key = useOwnerKey()
  const [rating, setRating] = useState<Rating>()
  const [saved, setSaved] = useState<FeedbackRecord>()
  const [record, setRecord] = useState<MemoryRecord>()
  const [recommendation, setRecommendation] = useState('')
  const [note, setNote] = useState('')
  async function findReport() {
    setNote('')
    try {
      const cards = await memoryRequest<MemoryCard[]>('/records?report_id=' + encodeURIComponent(reportId), key)
      if (!cards.length) { setNote('Save this report to System Memory before recording recommendation feedback.'); return }
      const detail = await memoryRequest<MemoryRecord>('/records/' + cards[0].id, key)
      setRecord(detail)
      setRecommendation(detail.snapshot.recommendations[0]?.finding_id ?? '')
    } catch (failure) { setNote(failure instanceof Error ? failure.message : 'The saved report could not be loaded.') }
  }
  if (proposed) {
    return <div className="feedback-buttons">
      {key ? <button type="button" className="memory-button" onClick={() => void findReport()}>Review proposed feedback</button> :
        <Link to="/memory">Unlock System Memory</Link>}
      {note && <p role="status">{note}</p>}
      {record && <><label>Recommendation<select value={recommendation} onChange={event => setRecommendation(event.target.value)}>
        {record.snapshot.recommendations.map(item => <option key={item.finding_id} value={item.finding_id}>{item.action}</option>)}
      </select></label>
        {recommendation && <FeedbackEditor key={recommendation} reportId={reportId} target="recommendation" memoryId={record.id}
          recommendationId={recommendation} suggested={proposed} saved={setSaved} />}
      </>}
      {saved && <Link to={'/memory?feedback=' + saved.id}>View feedback history</Link>}
    </div>
  }
  return <div className="feedback-buttons">
    <button type="button" className="memory-button" aria-pressed={rating === 'helpful'} onClick={() => setRating('helpful')}>Helpful</button>
    <button type="button" className="memory-button" aria-pressed={rating === 'not_helpful'} onClick={() => setRating('not_helpful')}>Not helpful</button>
    {rating && <FeedbackEditor key={rating} reportId={reportId} target="response" suggested={rating}
      existing={saved} saved={setSaved} />}
  </div>
}
