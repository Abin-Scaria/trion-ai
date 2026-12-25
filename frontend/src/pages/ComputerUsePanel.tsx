import { useRef, useState, type FormEvent } from 'react'
import { ownerRequest } from '../api/memory'
import type { VisionStatus } from './VisionPanel'

const root = '/api/v1/live/computer'
const kinds: Record<string, string> = {
  click_element: 'Click Settings', invoke_element: 'Invoke Settings', focus_element: 'Focus Notes',
  type_text: 'Type text', press_key: 'Press Enter', select_element: 'Select tab',
  scroll: 'Scroll', click_coordinate: 'Click pointer test', double_click: 'Double click pointer test',
  right_click: 'Right click pointer test', wait_for_element: 'Wait for Settings', inspect_result: 'Inspect result',
}
const defaults = ['click_element', 'focus_element', 'select_element', 'scroll']
type HistoryAction = { id: string; kind: string; expected: string; state: string; detail: string; observed_utc?: string }
export type ComputerStatus = {
  phase: string; target_id?: string; target_title?: string; shortcut_active?: boolean
  window_open?: boolean; capture_id?: string; supported: string[]; allowed?: string[]; remaining_seconds?: number; history: HistoryAction[]
}

export function ComputerUsePanel({ identity, owner, backend, vision }: {
  identity: string; owner: string; backend?: ComputerStatus; vision?: VisionStatus
}) {
  const [actions, setActions] = useState(defaults)
  const [shortcut, setShortcut] = useState('ctrl_shift_f11')
  const [instruction, setInstruction] = useState('')
  const [delay, setDelay] = useState<0 | 3>(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const latest = useRef(0)
  if (!backend) return null
  const enabled = ['ready', 'waiting', 'executing', 'inspecting'].includes(backend.phase)
  const permittedActions = actions.filter(kind => backend.supported.includes(kind))

  async function send(path: string, fields: object) {
    const current = ++latest.current
    setBusy(true)
    setError('')
    try {
      await ownerRequest<ComputerStatus>(root + path, owner, undefined, { body: { session_id: identity, ...fields } })
      return true
    } catch (failure) {
      if (current === latest.current) setError(failure instanceof Error ? failure.message : 'The Workbench request failed.')
      return false
    } finally {
      if (current === latest.current) setBusy(false)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!instruction.trim() || busy || !backend?.target_id || !backend.capture_id) return
    void send('/command', { request_id: crypto.randomUUID(), instruction: instruction.trim(), delay_seconds: delay,
      target_id: backend.target_id, capture_id: backend.capture_id })
      .then(ok => { if (ok) setInstruction('') })
  }

  return <section className="live-card computer-panel" aria-labelledby="computer-use">
    <h2 id="computer-use">Computer Use</h2>
    <p>Control is scoped to the temporary TRION Workbench. Start it, share an approved window in Vision, then grant specific actions.</p>
    <p role="status">Computer Control <strong>{backend.phase}</strong>
      {enabled && <span> · {backend.remaining_seconds}s remaining</span>}</p>
    {error && <p role="alert" className="live-error">{error}</p>}
    {!backend.window_open && <>
      <label>Temporary emergency shortcut <select value={shortcut} onChange={event => setShortcut(event.target.value)}>
        <option value="ctrl_shift_f11">Ctrl+Shift+F11</option><option value="ctrl_alt_f11">Ctrl+Alt+F11</option>
        <option value="disabled">Disabled</option>
      </select></label>
      <button type="button" disabled={busy || backend.phase === 'opening'}
        onClick={() => void send('/prepare', { approved: true, shortcut })}>Open TRION Workbench</button>
    </>}
    {backend.window_open && <>
      <p><strong>Authorized target offered</strong> {backend.target_title}</p>
      <p>{backend.shortcut_active ? 'Emergency shortcut registered for this Workbench.' : 'Emergency shortcut inactive.'}</p>
      {!enabled && <fieldset>
        <legend>Permitted actions</legend>
        <div className="computer-actions">{backend.supported.filter(kind => kinds[kind]).map(kind =>
          <label key={kind}><input type="checkbox" checked={actions.includes(kind)}
            onChange={event => setActions(current => event.target.checked ? [...current, kind] : current.filter(value => value !== kind))} />
            {kinds[kind]}</label>)}</div>
        <button type="button" disabled={busy || !permittedActions.length || vision?.phase !== 'active' || vision.surface !== 'window'}
          onClick={() => void send('/authorize', { approved: true, target_id: backend.target_id, capture_id: vision?.target_id,
            actions: permittedActions })}>{backend.phase === 'paused' ? 'Resume with new permission' : 'Grant Workbench control'}</button>
        {vision?.phase !== 'active' && <p>Choose the Workbench window in Vision first.</p>}
      </fieldset>}
      {enabled && <>
        <p>{backend.allowed?.map(kind => kinds[kind] ?? kind).join(', ')}</p>
        {/^(?:click|double[ -]click|right[ -]click) pointer test[.?!]?$/i.test(instruction.trim()) &&
          <p>Target: Pointer test in {backend.target_title}. Windows checks current bounds before sending input.</p>}
        <form className="live-controls" onSubmit={submit}>
          <input aria-label="Workbench command" value={instruction} placeholder="Click Settings" maxLength={220}
            onChange={event => setInstruction(event.target.value)} />
          <label>Start <select value={delay} onChange={event => setDelay(event.target.value === '3' ? 3 : 0)}>
            <option value={0}>Now</option><option value={3}>After 3 seconds</option>
          </select></label>
          <button disabled={busy || backend.phase !== 'ready' || !instruction.trim()}>Run command</button>
        </form>
        <p>For pointer actions or typing, bring the Workbench forward. Use the delay when starting from this panel.</p>
      </>}
      <div className="live-controls">
        {enabled && <button type="button" onClick={() => void send('/control', { operation: 'pause' })}>Pause control</button>}
        <button type="button" onClick={() => void send('/control', { operation: 'cancel' })}>Cancel action</button>
        <button type="button" onClick={() => void send('/control', { operation: 'disable' })}>Disable and close Workbench</button>
        <button type="button" className="live-stop" onClick={() => void send('/control', { operation: 'emergency' })}>Stop computer control now</button>
      </div>
    </>}
    <h3>Action history</h3>
    {backend.history.length ? <ol className="vision-lines">{backend.history.map(action => <li key={action.id}>
      <strong>{kinds[action.kind] ?? action.kind}</strong> · <span data-outcome={action.state}>{action.state}</span>
      <p>Expected: {action.expected}. {action.detail}</p>
      {action.observed_utc && <time dateTime={action.observed_utc}>{new Date(action.observed_utc).toLocaleTimeString()}</time>}
    </li>)}</ol> : <p>No Workbench actions yet.</p>}
  </section>
}
