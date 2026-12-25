import { AudioLines, ShieldCheck } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import type { DesktopStatus, SpeechSettings } from '../api/desktop'
import type { useDesktop } from '../hooks/useDesktop'
import { timestamp } from './format'

export const voiceLabels = {
  disabled: 'Voice disabled', standby: 'Voice standby', wake_detected: 'Wake word detected',
  preparing: 'Preparing microphone', listening: 'Listening', transcribing: 'Transcribing',
  review: 'Review recognized command', thinking: 'Processing voice request', calling_tool: 'Calling diagnostic tool',
  speaking: 'Speaking', awaiting_confirmation: 'Awaiting action confirmation', executing: 'Executing authorized action',
  completed: 'Voice task completed', error: 'Voice error',
}

function VoiceSettings({ data, save }: { data: DesktopStatus; save(settings: SpeechSettings): void }) {
  const [settings, set] = useState(data.settings)
  function update(event: FormEvent) { event.preventDefault(); save(settings) }
  return <details className="memory-entry-detail">
    <summary>Voice settings</summary>
    <form className="memory-form" onSubmit={update}>
      <label>Speech voice<select value={settings.voice ?? ''} onChange={event => set({ ...settings, voice: event.target.value || null })}>
        <option value="">Windows default</option>
        {data.providers.voices.map(voice => <option key={voice.name} value={voice.name}>{voice.name} ({voice.culture})</option>)}
      </select></label>
      <label>Speech rate<input type="number" min={-5} max={5} required value={settings.rate}
        onChange={event => set({ ...settings, rate: Number(event.target.value) })} /></label>
      <label>Speech volume<input type="number" min={0} max={100} required value={settings.volume}
        onChange={event => set({ ...settings, volume: Number(event.target.value) })} /></label>
      <label className="memory-check"><input type="checkbox" checked={settings.speak}
        onChange={event => set({ ...settings, speak: event.target.checked })} /> Speak local responses</label>
      {data.wake_available && <label>Wake sensitivity<input type="number" min=".1" max=".99" step=".01" required
        value={settings.sensitivity} onChange={event => set({ ...settings, sensitivity: Number(event.target.value) })} /></label>}
      <button className="memory-button" type="submit">Apply voice settings</button>
    </form>
  </details>
}

export function DesktopPanel({ desktop }: { desktop: ReturnType<typeof useDesktop> }) {
  const { key, status, post, history, busy, error } = desktop
  const [target, setTarget] = useState('')
  const pending = status?.action.pending
  const confirmation = useRef<HTMLDivElement>(null)
  const pendingId = pending?.id
  const needsConfirmation = pending?.state === 'awaiting_confirmation'
  useEffect(() => {
    if (pendingId && needsConfirmation) confirmation.current?.focus()
  }, [pendingId, needsConfirmation])
  const countdown = pending?.submit_utc && pending.state === 'countdown'
    ? Math.max(0, Math.ceil((Date.parse(pending.submit_utc) - Date.now()) / 1000)) : null
  const microphone = !!status?.providers.microphones && status.providers.recognizers.includes('en-US')
  const capturing = status && ['preparing', 'listening', 'transcribing', 'thinking', 'calling_tool', 'speaking', 'wake_detected'].includes(status.phase)
  return <section className="hud-panel memory-panel desktop-panel" aria-labelledby="desktop-voice-title">
    <header><h2 id="desktop-voice-title" tabIndex={-1}><AudioLines size={17} aria-hidden="true" /> Voice and Windows actions</h2></header>
    {!key ? <p><Link to="/memory">Unlock System Memory</Link> to enable local microphone access or authorize desktop actions.</p> : <>
      {error && <p role="alert" className="hud-error">{error}</p>}
      {!status && !error && <p role="status">Checking local desktop providers…</p>}
      {status && <div className="desktop-grid">
        <section aria-label="Voice controls">
          <h3>Local voice</h3>
          <p className="memory-muted">{status.providers.probe === 'ready' ?
            (status.providers.microphone_names.join(', ') || status.providers.microphones + ' capture devices') : 'Windows speech inventory pending or unavailable.'}</p>
          <p className="memory-muted">{status.providers.recognizers.includes('en-US') ? 'English (US) Windows dictation installed.' :
            'English (US) Windows dictation unavailable.'}</p>
          <p className="memory-muted">{status.wake_available ? 'Hey Trion detector registered.' : 'Hey Trion model unavailable. Push-to-talk is the supported fallback.'}</p>
          <p className="memory-muted" aria-live="polite">{status.detail}</p>
          {status.enabled && status.expires_utc && <p className="memory-muted">Voice authorization ends {timestamp(status.expires_utc)}.</p>}
          {!status.enabled ? <>
            <p>Enabling push-to-talk permits short local captures after you press the button.</p>
            <div className="memory-actions">
              <button className="memory-button memory-primary" disabled={busy || !microphone || !status.action.desktop_unlocked}
                onClick={() => void post('/voice/enable', { mode: 'push_to_talk', consent: true })}>Enable push-to-talk</button>
              <button className="memory-button" disabled={busy || !microphone || !status.wake_available || !status.action.desktop_unlocked}
                onClick={() => void post('/voice/enable', { mode: 'hands_free', consent: true })}>Enable hands-free mode</button>
              <button className="memory-button" disabled={busy} onClick={() => void post('/refresh')}>Refresh devices</button>
            </div>
          </> : <>
            <div className="memory-actions">
              <button className="memory-button memory-primary" disabled={busy || status.muted || capturing}
                onClick={() => void post('/voice/capture')}>Push to talk</button>
              <button className="memory-button" disabled={busy} onClick={() => void post('/voice/mute', { muted: !status.muted })}>
                {status.muted ? 'Unmute microphone' : 'Mute microphone'}</button>
              {capturing || status.capture_id ? <button className="memory-button" disabled={busy} onClick={() => void post('/voice/stop')}>
                {status.phase === 'speaking' ? 'Stop speaking' : 'Cancel voice activity'}</button> : null}
              <button className="memory-button" disabled={busy} onClick={() => void post('/voice/disable')}>
                {status.mode === 'hands_free' ? 'Disable hands-free mode' : 'Disable voice'}</button>
            </div>
            {status.capture_id && status.captured_text && <div className="hud-historical">
              <p>Recognized command</p><p>{status.captured_text}</p>
              <button className="memory-button" disabled={busy || status.muted}
                onClick={() => void post('/voice/dispatch', { capture_id: status.capture_id })}>Use recognized command</button>
            </div>}
            <VoiceSettings data={status} save={settings => void post('/voice/settings', { settings })} />
          </>}
          {status.result && <p className="desktop-voice-result">{status.result}</p>}
        </section>
        <section aria-label="Windows action controls">
          <h3><ShieldCheck size={16} aria-hidden="true" /> Authorized actions</h3>
          <p className="memory-muted">{status.action.authorized && status.action.expires_utc ?
            'Actions enabled until ' + timestamp(status.action.expires_utc) : 'Actions are disarmed.'}</p>
          {!status.action.desktop_unlocked && <p>TRION needs an unlocked local Windows desktop.</p>}
          {status.action.authorized ?
            <button className="memory-button" onClick={() => void post('/actions/disarm')}>Disarm actions</button> :
            <button className="memory-button" disabled={busy || !status.action.desktop_unlocked}
              onClick={() => void post('/actions/arm', { consent: true })}>Enable actions for 10 minutes</button>}
          <form className="memory-form" onSubmit={event => { event.preventDefault(); void post('/actions/propose', { target }) }}>
            <label>Registered target<select value={target} onChange={event => setTarget(event.target.value)}>
              <option value="">Choose a target</option>{status.action.targets.map(item =>
                <option key={item.id} value={item.id} disabled={!item.available}>{item.label}{item.available ? '' : ' · unavailable'}</option>)}
            </select></label>
            <button className="memory-button" disabled={busy || !target || !status.action.authorized || !!pending}>Request selected action</button>
          </form>
          {pending && <div ref={confirmation} tabIndex={-1} className="desktop-confirm" role="group" aria-label="Pending action">
            <strong>{pending.label}</strong><p>{pending.detail}</p>
            {countdown !== null && <p>Windows submission in {countdown} s</p>}
            <div className="memory-actions">
              {pending.state === 'awaiting_confirmation' && status.action.confirmation_challenge &&
                <button className="memory-button memory-danger" disabled={busy} onClick={() => void post('/actions/confirm', {
                  action_id: pending.id, target: pending.target, challenge: status.action.confirmation_challenge,
                })}>Confirm {pending.label}</button>}
              {['awaiting_confirmation', 'countdown'].includes(pending.state) &&
                <button className="memory-button" disabled={busy} onClick={() => void post('/actions/cancel', { action_id: pending.id })}>
                  Cancel pending action</button>}
            </div>
          </div>}
        </section>
      </div>}
      {status && <section aria-label="Recent Windows actions" className="desktop-history">
        <h3>Recent Windows actions</h3>
        {!status.action.history_persistent && <p className="memory-muted">History is available only for this process.</p>}
        {history.length ? <ul>{history.slice(0, 8).map(item => <li key={item.id}>
          <strong>{item.label}</strong> · {item.state.replaceAll('_', ' ')} · <time dateTime={item.updated_utc}>{timestamp(item.updated_utc)}</time>
          <p>{item.detail}</p>
        </li>)}</ul> : <p className="memory-muted">No action requests recorded.</p>}
      </section>}
    </>}
  </section>
}
