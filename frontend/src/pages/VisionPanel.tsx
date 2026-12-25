import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { ownerRequest } from '../api/memory'
import { nativeView } from '../api/native'

const root = '/api/v1/live/vision'
export const visionStopEvent = 'trion:vision-stop'
type Surface = 'window' | 'monitor'
type Word = { text: string; x: number; y: number; width: number; height: number }
type Candidate = { id: string; title: string; application: string; foreground: boolean }
type Inspection = {
  title?: string; application?: string; observed_utc?: string; detail: string
  elements: { id: number; parent: number | null; name: string; type: string; patterns: string[]
    reference: { enabled: boolean; rectangle: { x: number; y: number }; dpi_scale: number } }[]
}
export type VisionStatus = {
  phase: 'off' | 'selecting' | 'active'
  target_id?: string; surface?: Surface; detail?: string; requested?: boolean; frame_utc?: string
  width?: number; height?: number; fresh?: boolean; lines?: Word[][]; ocr_provider?: string
}

export function VisionPanel({ identity, owner, backend, question }: {
  identity: string; owner: string; backend?: VisionStatus; question: (text: string) => Promise<unknown>
}) {
  const [surface, setSurface] = useState<Surface>('window')
  const [mode, setMode] = useState<'ondemand' | 'continuous'>('ondemand')
  const [intervalSeconds, setIntervalSeconds] = useState(8)
  const [exclusions, setExclusions] = useState('')
  const [state, setState] = useState<VisionStatus>({ phase: 'off' })
  const [label, setLabel] = useState('')
  const [input, setInput] = useState('')
  const [error, setError] = useState('')
  const [working, setWorking] = useState(false)
  const [paused, setPaused] = useState(false)
  const [windows, setWindows] = useState<Candidate[]>([])
  const [windowId, setWindowId] = useState('')
  const [inspection, setInspection] = useState<Inspection | null>(null)
  const live = useRef<MediaStream | null>(null)
  const media = useRef<HTMLVideoElement>(null)
  const revision = useRef(0)
  const controller = useRef<AbortController | null>(null)
  const target = useRef<string | null>(null)
  const sourceLabel = useRef('')
  const activeSince = useRef(0)

  const stop = useCallback((operation = 'stop') => {
    const hadPermission = target.current !== null
    revision.current++
    live.current?.getTracks().forEach(track => track.stop())
    live.current = null
    if (media.current) media.current.srcObject = null
    controller.current?.abort()
    controller.current = null
    target.current = null
    sourceLabel.current = ''
    setState({ phase: 'off' })
    setPaused(operation === 'pause')
    setLabel('')
    setWindows([])
    setInspection(null)
    setWindowId('')
    setWorking(false)
    if (hadPermission) void fetch(root + '/' + operation, {
      method: 'POST', keepalive: true, cache: 'no-store',
      headers: { 'Content-Type': 'application/json', 'X-TRION-Memory-Key': owner },
      body: JSON.stringify({ session_id: identity }),
    }).catch(() => {})
  }, [identity, owner])

  useEffect(() => {
    const hidden = () => { if (document.hidden) stop() }
    const abandon = () => stop()
    const nativeStop = (event: Event) => { if ((event as MessageEvent).data?.type === visionStopEvent) stop() }
    document.addEventListener('visibilitychange', hidden)
    window.addEventListener('pagehide', abandon)
    window.addEventListener(visionStopEvent, abandon)
    nativeView?.addEventListener('message', nativeStop)
    return () => {
      document.removeEventListener('visibilitychange', hidden)
      window.removeEventListener('pagehide', abandon)
      window.removeEventListener(visionStopEvent, abandon)
      nativeView?.removeEventListener('message', nativeStop)
      abandon()
    }
  }, [stop])

  const frame = useCallback(async () => {
    const video = media.current
    const track = live.current?.getVideoTracks()[0]
    if (!video || !track || !target.current || controller.current || document.hidden) return
    if (track.label !== sourceLabel.current || track.getSettings().displaySurface !== surface) {
      setError('Screen source changed. Authorize the new source.')
      stop()
      return
    }
    if (track.readyState !== 'live' || track.muted || video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA ||
        !video.videoWidth || !video.videoHeight) return
    const guard = new AbortController()
    controller.current = guard
    setWorking(true)
    const current = revision.current
    const canvas = document.createElement('canvas')
    try {
      const scale = Math.min(1, 1600 / Math.max(video.videoWidth, video.videoHeight),
        Math.sqrt(1_920_000 / video.videoWidth / video.videoHeight))
      canvas.width = Math.max(1, Math.floor(video.videoWidth * scale))
      canvas.height = Math.max(1, Math.floor(video.videoHeight * scale))
      const context = canvas.getContext('2d', { alpha: false })
      if (!context) throw new Error('This view cannot read the selected frame.')
      context.drawImage(video, 0, 0, canvas.width, canvas.height)
      let jpeg = canvas.toDataURL('image/jpeg', .8).split(',')[1]
      if (jpeg.length > 560_000) jpeg = canvas.toDataURL('image/jpeg', .55).split(',')[1]
      if (jpeg.length > 560_000) throw new Error('This frame exceeds the local processing limit.')
      const next = await ownerRequest<VisionStatus>(root + '/frame', owner, guard.signal,
        { body: { session_id: identity, target_id: target.current, jpeg } })
      if (revision.current === current && !guard.signal.aborted) setState(next)
    } catch (failure) {
      if (revision.current === current && !guard.signal.aborted) {
        setError(failure instanceof Error ? failure.message : 'Screen capture failed.')
        stop()
      }
    } finally {
      canvas.width = canvas.height = 0
      if (controller.current === guard) controller.current = null
      if (revision.current === current) setWorking(false)
    }
  }, [identity, owner, stop, surface])

  useEffect(() => {
    if (state.phase !== 'active') return
    if (backend?.requested) void frame()
    if (backend && backend.phase === 'off' && performance.now() - activeSince.current > 1500) stop()
  }, [backend, frame, state.phase, stop])
  useEffect(() => {
    if (state.phase !== 'active' || mode !== 'continuous') return
    const timer = window.setInterval(() => void frame(), intervalSeconds * 1000)
    return () => window.clearInterval(timer)
  }, [frame, intervalSeconds, mode, state.phase])

  async function authorize() {
    const current = ++revision.current
    setError('')
    setWorking(true)
    try {
      const next = await ownerRequest<VisionStatus>(root + '/authorize', owner, undefined, { body: {
        session_id: identity, approved: true, surface, cloud_screen_consent: false,
        exclusion_words: exclusions.split(',').map(value => value.trim()).filter(Boolean).slice(0, 12),
      } })
      if (revision.current === current) {
        target.current = next.target_id ?? null
        setState(next)
        setPaused(false)
      }
    } catch (failure) {
      if (revision.current === current) setError(failure instanceof Error ? failure.message : 'Screen permission failed.')
    } finally {
      if (revision.current === current) setWorking(false)
    }
  }

  async function choose() {
    const current = revision.current
    const selected = state.target_id
    if (!selected || !navigator.mediaDevices?.getDisplayMedia) return
    setWorking(true)
    setError('')
    try {
      const stream = await navigator.mediaDevices.getDisplayMedia({
        video: { displaySurface: surface, frameRate: { ideal: 3, max: 5 } },
        audio: false,
        selfBrowserSurface: 'exclude', surfaceSwitching: 'exclude', systemAudio: 'exclude',
      } as DisplayMediaStreamOptions)
      if (revision.current !== current || document.hidden) {
        stream.getTracks().forEach(track => track.stop())
        return
      }
      live.current = stream
      const track = stream.getVideoTracks()[0]
      if (!track || track.getSettings().displaySurface !== surface)
        throw new Error('Choose the requested window or monitor in the system picker.')
      track.addEventListener('ended', () => stop(), { once: true })
      track.addEventListener('mute', () => stop(), { once: true })
      const next = await ownerRequest<VisionStatus>(root + '/select', owner, undefined, { body: {
        session_id: identity, target_id: selected, surface, label: track.label.slice(0, 160),
      } })
      if (revision.current !== current) return
      if (!media.current) throw new Error('Screen input is unavailable.')
      target.current = selected
      sourceLabel.current = track.label
      media.current.srcObject = stream
      await media.current.play()
      if (revision.current === current) {
        activeSince.current = performance.now()
        setState(next)
        setLabel(track.label)
      }
    } catch (failure) {
      if (revision.current === current) {
        stop()
        setError(failure instanceof Error ? failure.message : 'Screen selection failed.')
      }
    } finally {
      if (revision.current === current) setWorking(false)
    }
  }

  function ask(event: FormEvent) {
    event.preventDefault()
    if (!input.trim()) return
    const submitted = input.trim()
    setInput('')
    void question(submitted)
  }

  async function inspectWindow(list: boolean) {
    if (!target.current || working) return
    const current = revision.current
    setWorking(true)
    setError('')
    setInspection(null)
    try {
      const body = { session_id: identity, target_id: target.current, approved: true }
      if (list) {
        const items = await ownerRequest<Candidate[]>(root + '/windows', owner, undefined, { body })
        if (revision.current === current) {
          setWindows(items)
          setWindowId('')
          if (!items.length) setInspection({ elements: [], detail: 'No selectable application windows were available.' })
        }
      } else {
        const result = await ownerRequest<Inspection>(root + '/inspect', owner, undefined,
          { body: { ...body, window_id: windowId } })
        if (revision.current === current) setInspection(result)
      }
    } catch (failure) {
      if (revision.current === current) setError(failure instanceof Error ? failure.message : 'Window inspection failed.')
    } finally {
      if (revision.current === current) setWorking(false)
    }
  }

  const latest = state.frame_utc && backend?.frame_utc === state.frame_utc && !backend.fresh ? [] : state.lines
  return <section className="live-card vision-card" aria-labelledby="vision-title">
    <h2 id="vision-title">TRION Vision</h2>
    <p>Inspect a selected screen source locally. Cloud vision is unavailable.</p>
    <label><input type="checkbox" checked={false} disabled /> Cloud screen transmission</label>
    <p role="status">
      {state.phase === 'active' ? 'Screen sharing active' : state.phase === 'selecting' ? 'Waiting for source selection'
        : paused ? 'Screen sharing paused' : 'Screen sharing off'}
      {working && state.phase === 'active' && ' · Processing local frame'}
    </p>
    {error && <p role="alert" className="live-error">{error}</p>}
    <video ref={media} muted playsInline hidden aria-hidden="true" />
    {state.phase === 'off' && <>
      <label>Capture scope <select value={surface} onChange={event => setSurface(event.target.value as Surface)}>
        <option value="window">Application window</option><option value="monitor">Monitor</option>
      </select></label>
      {surface === 'window' && <label>Excluded window label terms
        <input value={exclusions} maxLength={250} onChange={event => setExclusions(event.target.value)} placeholder="Comma-separated terms" />
      </label>}
      <button type="button" disabled={working || !navigator.mediaDevices?.getDisplayMedia}
        onClick={() => void authorize()}>{paused ? 'Resume with new consent' : 'Authorize screen sharing'}</button>
      {!navigator.mediaDevices?.getDisplayMedia && <p>This view does not expose a screen capture picker.</p>}
    </>}
    {state.phase === 'selecting' && <div className="live-controls">
      <button type="button" disabled={working} onClick={() => void choose()}>Choose {surface}</button>
      <button type="button" onClick={() => stop()}>Cancel selection</button>
    </div>}
    {state.phase === 'active' && <>
      <p><strong>Selected {surface}</strong> {label}</p>
      <p>{state.detail} {state.frame_utc && <time dateTime={state.frame_utc}>{new Date(state.frame_utc).toLocaleTimeString()}</time>}
        {state.width && state.height ? ' · ' + state.width + ' × ' + state.height + ' px' : ''}</p>
      <label>Frame inspection <select value={mode} onChange={event => setMode(event.target.value as typeof mode)}>
        <option value="ondemand">On demand</option><option value="continuous">Continuous local OCR</option>
      </select></label>
      {mode === 'continuous' && <label>Interval <select value={intervalSeconds} onChange={event => setIntervalSeconds(Number(event.target.value))}>
        <option value={8}>8 seconds</option><option value={15}>15 seconds</option><option value={30}>30 seconds</option>
      </select></label>}
      <div className="live-controls">
        <button type="button" disabled={working} onClick={() => void frame()}>Inspect frame</button>
        <button type="button" onClick={() => stop('pause')}>Pause sharing</button>
        <button type="button" onClick={() => stop()}>Change source</button>
        <button type="button" onClick={() => stop()}>Stop sharing</button>
      </div>
      <form className="live-controls" onSubmit={ask}>
        <input aria-label="Visual question" value={input} maxLength={500} onChange={event => setInput(event.target.value)} />
        <button disabled={!input.trim()}>Ask about screen</button>
      </form>
      <h3>Local OCR</h3>
      {latest?.length ? <ol className="vision-lines">{latest.map((words, index) => <li key={index}>
        {words.map((word, wordIndex) => <span title={'Frame pixels ' + word.x.toFixed(0) + ', ' + word.y.toFixed(0)}
          key={wordIndex}>{word.text}{' '}</span>)}
      </li>)}</ol> : <p>No fresh readable text.</p>}
      <details>
        <summary>Inspect another window with UI Automation</summary>
        <p>Choose a window explicitly. These read-only controls are separate from screen capture.</p>
        <button type="button" disabled={working} onClick={() => void inspectWindow(true)}>List visible windows</button>
        {!!windows.length && <label>Inspection target <select value={windowId} onChange={event => setWindowId(event.target.value)}>
          <option value="">Choose a window</option>
          {windows.map(item => <option value={item.id} key={item.id}>{item.title} · {item.application}{item.foreground ? ' (active)' : ''}</option>)}
        </select></label>}
        {!!windows.length && <button type="button" disabled={working || !windowId} onClick={() => void inspectWindow(false)}>Inspect selected window</button>}
        {inspection && <p>{inspection.detail} {inspection.title}</p>}
        {inspection?.observed_utc && Date.now() - Date.parse(inspection.observed_utc) <= 12_000 &&
          <ul className="vision-lines">{inspection.elements.map(element => <li key={element.id}>
            {element.name || element.type} · {element.type} · {element.reference.enabled ? 'Enabled' : 'Disabled'}
            {' · '}x {element.reference.rectangle.x.toFixed(0)}, y {element.reference.rectangle.y.toFixed(0)}
            {element.patterns.length ? ' · ' + element.patterns.join(', ') : ''}
          </li>)}</ul>}
      </details>
    </>}
  </section>
}
