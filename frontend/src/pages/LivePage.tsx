import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { MemoryError, useOwnerKey, ownerRequest } from '../api/memory'
import { AssistantCore, VoiceBay, type CoreState } from '../components/AssistantCore'
import { VisionPanel, visionStopEvent, type VisionStatus } from './VisionPanel'
import { ComputerUsePanel, type ComputerStatus } from './ComputerUsePanel'
import { AutomationPanel, type WorkflowStatus } from './AutomationPanel'
import { ApplicationPanel, type ApplicationTask } from './ApplicationPanel'
import { nativeRequest, nativeView } from '../api/native'
import './live.css'

const root = '/api/v1/live'
const phases: Record<string, [string, CoreState]> = {
  inactive: ['Offline', 'disabled'], connecting: ['Connecting', 'preparing'], ready: ['Ready', 'standby'],
  listening: ['Listening', 'listening'], understanding: ['Understanding', 'transcribing'],
  thinking: ['Thinking', 'thinking'], speaking: ['Speaking', 'speaking'], executing: ['Executing action', 'executing'],
  awaiting_confirmation: ['Awaiting owner confirmation', 'awaiting_confirmation'], interrupted: ['Interrupted', 'standby'],
  reconnecting: ['Reconnecting', 'preparing'], paused: ['Paused', 'standby'], error: ['Error', 'error'], ended: ['Ended', 'disabled'],
}
type Preferences = { mode: 'intelligent' | 'always' | 'silent'; speak_errors: boolean; volume: number; voice: string | null }
type Status = {
  phase: string; detail?: string; mic_enabled?: boolean; mic_active?: boolean; speaker_active?: boolean
  muted?: boolean; speaker_muted?: boolean; paused?: boolean; level?: number; response?: string; transcript?: string | null
  voices?: { name: string; culture: string }[]; microphones?: string[]
  provider?: string; language?: string; elapsed_seconds?: number; reasoning_provider?: string; retry_available?: boolean
  vision?: VisionStatus
  computer?: ComputerStatus
  automation?: WorkflowStatus | null
  applications?: Record<'calculator' | 'notepad' | 'edge' | 'chrome' | 'vscode', boolean>
  application?: ApplicationTask | null
  pending_action?: { id: string; label: string; state: string } | null; capabilities?: Record<string, string>
}
const defaults: Preferences = { mode: 'intelligent', speak_errors: true, voice: null, volume: 65 }
const providerNames: Record<string, string> = { local: 'Local diagnostics', ollama: 'Local Ollama' }
function failureText(failure: unknown) {
  if (failure instanceof MemoryError && failure.status === 404) return 'The running backend does not support Live yet.'
  if (failure instanceof MemoryError && [502, 503, 504].includes(failure.status)) return 'The Live backend is unavailable.'
  return failure instanceof Error ? failure.message : 'Live request failed.'
}

export function LivePage() {
  const key = useOwnerKey()
  const [identity, setIdentity] = useState<string | null>(null)
  const [status, setStatus] = useState<Status>({ phase: 'inactive' })
  const [provider, setProvider] = useState('local')
  const [mic, setMic] = useState(false)
  const [actions, setActions] = useState(false)
  const [transcript, setTranscript] = useState(false)
  const [settings, setSettings] = useState(defaults)
  const [entry, setEntry] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const revision = useRef(0)
  const companion = useRef<string | null>(null)
  const active = !!identity && !!key && status.phase !== 'ended'

  useEffect(() => {
    if (!identity || !active || !key) return
    const controller = new AbortController()
    let timer: number | undefined
    const abandon = () => {
      controller.abort()
      window.clearTimeout(timer)
      void fetch(root + '/control', {
        method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json', 'X-TRION-Memory-Key': key },
        body: JSON.stringify({ session_id: identity, operation: 'end' }),
      }).catch(() => {})
    }
    const tick = async () => {
      if (controller.signal.aborted) return
      const before = revision.current
      try {
        const result = await ownerRequest<Status>(root + '/heartbeat', key, controller.signal, { body: { session_id: identity } })
        if (!controller.signal.aborted && revision.current === before) setStatus(result)
      } catch (failure) {
        if (!controller.signal.aborted && revision.current === before) {
          setError(failureText(failure))
          setStatus({ phase: 'ended', detail: 'Connection lost. The microphone lease expires automatically.' })
        }
      }
      if (!controller.signal.aborted) timer = window.setTimeout(() => void tick(), 700)
    }
    const visibility = () => {
      if (document.hidden && companion.current !== identity) {
        abandon()
        setStatus({ phase: 'ended', detail: 'Live stopped when this window was hidden.' })
      }
    }
    document.addEventListener('visibilitychange', visibility)
    const restored = (event: Event) => {
      if ((event as MessageEvent).data?.type === 'trion:orb-restored') companion.current = null
      if ((event as MessageEvent).data?.type === 'trion:live-section') {
        const section = (event as MessageEvent).data.section
        const heading = section === 'vision' ? 'vision-title' : section === 'workbench' ? 'computer-use'
          : section === 'applications' ? 'application-tasks' : null
        if (heading) window.requestAnimationFrame(() => document.getElementById(heading)?.scrollIntoView())
      }
      if ((event as MessageEvent).data?.type === 'trion:live-ended') {
        companion.current = null
        setStatus({ phase: 'ended', detail: (event as MessageEvent).data.detail })
      }
    }
    nativeView?.addEventListener('message', restored)
    window.addEventListener('pagehide', abandon)
    if (document.hidden) visibility()
    else void tick()
    return () => {
      document.removeEventListener('visibilitychange', visibility)
      nativeView?.removeEventListener('message', restored)
      window.removeEventListener('pagehide', abandon)
      abandon()
    }
  }, [identity, active, key])

  async function request(path: string, body: object, method = 'POST') {
    const current = ++revision.current
    setBusy(true)
    setError('')
    try {
      const result = await ownerRequest<Status>(root + path, key, undefined, { method, body })
      if (revision.current === current) setStatus(result)
      return result
    } catch (failure) {
      if (revision.current === current) setError(failureText(failure))
    } finally {
      if (revision.current === current) setBusy(false)
    }
  }

  async function start() {
    const session_id = crypto.randomUUID()
    const result = await request('/start', { session_id, provider, microphone: mic, microphone_consent: mic,
      actions_consent: actions, transcript })
    if (result) {
      setIdentity(session_id)
      setSettings(defaults)
      if (nativeView) void float(session_id)
    }
  }
  async function float(session: string) {
    try {
      await nativeRequest('live-orb', session)
      companion.current = session
      await nativeRequest('live-orb-hide', session)
    } catch (failure) {
      if (!document.hidden) {
        companion.current = null
        setError(failureText(failure))
      }
    }
  }
  function control(operation: string) {
    if (operation === 'end' || operation === 'pause' || operation === 'emergency')
      window.dispatchEvent(new Event(visionStopEvent))
    void request('/control', { session_id: identity, operation, microphone_consent: mic })
  }
  function send(event: FormEvent) {
    event.preventDefault()
    if (!entry.trim() || busy) return
    void request('/text', { session_id: identity, request_id: crypto.randomUUID(), text: entry.trim() })
      .then(result => { if (result) setEntry('') })
  }
  const [label, core] = phases[status.phase] ?? phases.error

  return <section className="assistant-hud live-hud">
    <header className="live-heading"><div><h1>TRION Live</h1><p>Local conversation with diagnostics and optional voice.</p></div>
      <Link to="/assistant">Back to AI Core</Link></header>
    {!key && <p role="status">Unlock owner controls in <Link to="/memory">System Memory</Link> to start Live.</p>}
    {error && <p role="alert" className="live-error">{error}</p>}
    <div className="live-layout">
      <div className="live-card">
        <AssistantCore state={core} />
        <p role="status"><strong>{label}</strong> {status.detail}</p>
        <VoiceBay label={status.mic_active ? 'Microphone active' : status.speaker_active ? 'Windows speech active' : 'Microphone inactive'}
          active={status.mic_active} level={status.level} />
        {status.speaker_muted && <p>Spoken responses are muted by the desktop host for this session.</p>}
        {active && <div className="live-controls">
          {nativeView && identity && <button type="button" onClick={() => void float(identity)}>Float companion</button>}
          <button type="button" disabled={busy || !status.mic_enabled} onClick={() => control(status.muted ? 'unmute' : 'mute')}>{status.muted ? 'Unmute microphone' : 'Mute microphone'}</button>
          <button type="button" disabled={busy} onClick={() => control(status.paused ? 'resume' : 'pause')}>{status.paused ? 'Resume' : 'Pause'}</button>
          <button type="button" disabled={busy} onClick={() => control('interrupt')}>Interrupt response</button>
          {status.retry_available && <button type="button" disabled={busy} onClick={() => control('retry')}>Retry question</button>}
          <button type="button" onClick={() => control('end')}>End Live</button>
          <button type="button" className="live-stop" onClick={() => control('emergency')}>Emergency stop</button>
        </div>}
      </div>
      <div className="live-card">
      {!active ? <>
        <h2>Session permissions</h2>
        <label>Provider <select value={provider} onChange={e => setProvider(e.target.value)}>
          <option value="local">Local diagnostic assistant</option><option value="ollama">Configured local Ollama</option>
        </select></label>
        <label><input type="checkbox" checked={mic} onChange={e => setMic(e.target.checked)} /> Allow microphone for this session</label>
        <label><input type="checkbox" checked={transcript} onChange={e => setTranscript(e.target.checked)} /> Display recognized text</label>
        <label><input type="checkbox" checked={actions} onChange={e => setActions(e.target.checked)} /> Authorize registered actions</label>
        <label>Language <select defaultValue="en-US"><option value="en-US">English (US)</option></select></label>
        <p>Windows default audio devices. Cloud audio is unavailable. Speech and capture take turns.</p>
        <button type="button" disabled={busy || !key} onClick={() => void start()}>{busy ? 'Starting…' : 'Start Live'}</button>
      </> : <>
        <h2>Conversation</h2>
        <p>{providerNames[status.provider ?? provider]} · {status.language ?? 'en-US'} · {status.elapsed_seconds ?? 0}s</p>
        {status.reasoning_provider && <p>Response provider {providerNames[status.reasoning_provider]}</p>}
        {status.transcript && <p><strong>Heard</strong> {status.transcript}</p>}
        <p className="live-response">{status.response || 'Ask about CPU, memory, storage, network, or diagnostic readiness.'}</p>
        {status.pending_action && <div className="live-action">
          <strong>{status.pending_action.label}</strong>
          {status.pending_action.state === 'countdown' ? <p>Power action countdown is active.</p> : <>
            <p>Save your work before confirming this Windows action.</p>
            <button type="button" disabled={busy} onClick={() => void request('/confirmation', { session_id: identity,
              action_id: status.pending_action?.id, approved: true })}>Confirm {status.pending_action.label}</button>
          </>}
          <button type="button" disabled={busy} onClick={() => control('cancel_action')}>Cancel action</button>
        </div>}
        <form className="live-controls" onSubmit={send}>
          <input aria-label="Live message" value={entry} onChange={e => setEntry(e.target.value)} maxLength={500} />
          <button disabled={busy || status.paused || !!status.pending_action || !entry.trim()}>Send</button>
        </form>
        <details><summary>Response preferences</summary>
          <label>Mode <select value={settings.mode} onChange={e => setSettings({ ...settings, mode: e.target.value as Preferences['mode'] })}>
            <option value="intelligent">Intelligent</option><option value="always">Always Speak</option><option value="silent">Silent</option>
          </select></label>
          <label><input type="checkbox" checked={settings.speak_errors} onChange={e => setSettings({ ...settings, speak_errors: e.target.checked })} /> Speak errors and confirmation prompts</label>
          <label>Volume ({settings.volume}%) <input type="range" min={0} max={100} value={settings.volume} onChange={e => setSettings({ ...settings, volume: Number(e.target.value) })} /></label>
          <label>Voice <select value={settings.voice ?? ''} onChange={e => setSettings({ ...settings, voice: e.target.value || null })}>
            <option value="">Windows default voice</option>{status.voices?.map(voice => <option key={voice.name}>{voice.name}</option>)}
          </select></label>
          <p>Input uses {status.microphones?.length ? 'the Windows default microphone' : 'no available microphone'}.</p>
          <button type="button" disabled={busy} onClick={() => void request('/preferences', { session_id: identity, ...settings }, 'PUT')}>Apply preferences</button>
        </details>
      </>}
      </div>
    </div>
    {active && identity && <VisionPanel identity={identity} owner={key} backend={status.vision}
      question={text => request('/text', { session_id: identity, request_id: crypto.randomUUID(), text, visual: true })} />}
    {active && identity && <ComputerUsePanel identity={identity} owner={key} backend={status.computer} vision={status.vision} />}
    {active && identity && <AutomationPanel session={identity} owner={key} status={status.automation} />}
    {active && identity && status.applications &&
      <ApplicationPanel session={identity} owner={key} installed={status.applications} task={status.application} />}
  </section>
}
