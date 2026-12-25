import { useState, type FormEvent } from 'react'
import { ownerRequest } from '../api/memory'

export type WorkflowStatus = {
  id: string; label: string; phase: string; index: number; seconds: number; pause_requested: boolean
  steps: { kind: string; expected: string; outcome: string }[]
}
const root = '/api/v1/live/automation'

export function AutomationPanel({ session, owner, status }: {
  session: string; owner: string; status: WorkflowStatus | null | undefined
}) {
  const [objective, setObjective] = useState('')
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  if (status === undefined) return null
  const active = status && ['awaiting_authorization', 'executing', 'paused'].includes(status.phase)
  async function send(path: string, body: object) {
    setPending(true)
    setError('')
    try {
      await ownerRequest(root + path, owner, undefined, { body: { session_id: session, ...body } })
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Workflow request failed.')
    } finally {
      setPending(false)
    }
  }
  function create(event: FormEvent) {
    event.preventDefault()
    if (objective.trim()) void send('/create', { objective: objective.trim(), request_id: crypto.randomUUID() })
  }
  return <section className="live-card computer-panel" aria-labelledby="automation-title">
    <h2 id="automation-title">Workbench workflows</h2>
    <p>Review the plan before it runs. Each step needs a verified result before the next begins.</p>
    {!active && <form className="live-controls" onSubmit={create}>
      <input aria-label="Workflow objective" maxLength={220} value={objective}
        placeholder="Open settings and select details" onChange={event => setObjective(event.target.value)} />
      <button disabled={pending || !objective.trim()}>Review plan</button>
    </form>}
    {error && <p role="alert">{error}</p>}
    {status && <>
      <p role="status"><strong>{status.label}</strong> · {status.phase.replaceAll('_', ' ')}
        {status.pause_requested && ' · pausing after the current step'}</p>
      <ol className="vision-lines">{status.steps.map((step, i) =>
        <li key={i}>{step.expected} · <span data-outcome={step.outcome === 'verified' ? 'completed' : step.outcome}>
          {status.phase === 'executing' && i === status.index ? 'in progress' : step.outcome}</span></li>)}</ol>
      <div className="live-controls">
        {(status.phase === 'awaiting_authorization' || status.phase === 'paused') &&
          <button disabled={pending} onClick={() => void send('/control', { task_id: status.id,
            operation: status.phase === 'paused' ? 'resume' : 'approve', confirmed: true })}>
            {status.phase === 'paused' ? 'Confirm resume' : 'Authorize and run'}</button>}
        {status.phase === 'executing' && <button disabled={status.pause_requested}
          onClick={() => void send('/control', { task_id: status.id, operation: 'pause' })}>Pause after this step</button>}
        {active && <button className="live-stop"
          onClick={() => void send('/control', { task_id: status.id, operation: 'cancel' })}>Cancel workflow</button>}
      </div>
    </>}
  </section>
}
