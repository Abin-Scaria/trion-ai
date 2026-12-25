import { useState, type FormEvent } from 'react'
import { ownerRequest } from '../api/memory'

export type ApplicationTask = {
  id: string; app: string; operation: string; value: string; inspect: boolean; phase: string; index: number
  detail: string; result: string; pause_requested: boolean
  identity: { executable?: string; title?: string; pid?: number; hwnd?: number; version?: string }
  steps: { expected: string; verified: boolean }[]
}

const names = { calculator: 'Calculator', notepad: 'Notepad', vscode: 'VS Code', edge: 'Edge', chrome: 'Chrome' }
type App = keyof typeof names
const pages = ['https://www.python.org/', 'https://www.microsoft.com/', 'https://www.wikipedia.org/']

export function ApplicationPanel({ session, owner, installed, task }: {
  session: string; owner: string; installed: Record<App, boolean>; task?: ApplicationTask | null
}) {
  const [app, setApp] = useState<App>('calculator')
  const [value, setValue] = useState('')
  const [search, setSearch] = useState(false)
  const [inspect, setInspect] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const browser = app === 'edge' || app === 'chrome'
  const active = task && ['executing', 'paused', 'awaiting_authorization'].includes(task.phase)
  const operation = browser ? search ? 'search' : 'navigate' : app === 'calculator' ? 'calculate' : 'edit'
  const destination = browser && !search ? value || pages[0] : value.trim()

  async function send(path: string, args: object) {
    setBusy(true)
    setError('')
    try {
      await ownerRequest('/api/v1/live/applications/' + path, owner, undefined, { body: { session_id: session, ...args } })
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Application task unavailable.')
    } finally { setBusy(false) }
  }
  function review(event: FormEvent) {
    event.preventDefault()
    if (!busy && destination) void send('plan', { request_id: crypto.randomUUID(), app, operation,
      value: destination, inspect: browser && inspect })
  }
  function control(action: string) {
    if (task) void send('control', { operation: action, task_id: task.id, confirmed: ['approve', 'resume'].includes(action) })
  }
  return <section className="live-card computer-panel" aria-labelledby="application-tasks">
    <h2 id="application-tasks">Application tasks</h2>
    <p>Temporary windows only. Review each task before launch. Keep the target in focus.</p>
    {!active && <form onSubmit={review}>
      <label>Application <select value={app} onChange={e => {
        setApp(e.target.value as App); setValue(''); setSearch(false); setInspect(false)
      }}>
        {(Object.keys(names) as App[]).map(key => <option key={key} value={key} disabled={!installed[key] || key === 'vscode'}>
          {names[key]}{!installed[key] ? ' · unavailable' : key === 'vscode' ? ' · editor control unavailable' : ''}
        </option>)}
      </select></label>
      {browser && <label><input type="checkbox" checked={search} onChange={e => { setSearch(e.target.checked); setValue('') }} /> Search Google</label>}
      {browser && !search ? <label>Public page <select value={destination} onChange={e => setValue(e.target.value)}>
        {pages.map(page => <option key={page}>{page}</option>)}
      </select></label> : <label>{browser ? 'Search text' : app === 'calculator' ? 'Arithmetic' : 'Temporary text'}
        <input value={value} onChange={e => setValue(e.target.value)} maxLength={browser ? 80 : 160}
          placeholder={app === 'calculator' ? '12 + 7' : ''} /></label>}
      {browser && <label><input type="checkbox" checked={inspect} onChange={e => setInspect(e.target.checked)} /> Read visible page text locally</label>}
      {browser && <p>Approval sends the selected address or search text to the named website.</p>}
      <button disabled={busy || !destination || !installed[app]}>Review application task</button>
    </form>}
    {error && <p role="alert" className="live-error">{error}</p>}
    {task && <>
      <p role="status">{names[task.app as App]} · {task.operation} · {task.phase.replaceAll('_', ' ')} · {task.index}/{task.steps.length}</p>
      <p>{task.value}</p>
      {task.identity.title && <p>{task.identity.title} · {task.identity.executable} {task.identity.version}
        {task.identity.pid && <> · PID {task.identity.pid} · HWND {task.identity.hwnd}</>}</p>}
      <ol>{task.steps.map((step, index) => <li key={index}>{step.expected} · {step.verified ? 'Verified' :
        task.phase === 'executing' && task.index === index ? 'Running' : 'Pending'}</li>)}</ol>
      {task.detail && <p>{task.detail}</p>}
      {task.result && <p className="live-response">{task.result}</p>}
      <div className="live-controls">
        {task.phase === 'awaiting_authorization' && <button disabled={busy} onClick={() => control('approve')}>Approve exact task</button>}
        {task.phase === 'paused' && <button disabled={busy} onClick={() => control('resume')}>Confirm resume</button>}
        {task.phase === 'executing' && <button disabled={busy || task.pause_requested} onClick={() => control('pause')}>Pause after step</button>}
        {active && <button className="live-stop" onClick={() => control('cancel')}>Cancel application task</button>}
      </div>
    </>}
  </section>
}
