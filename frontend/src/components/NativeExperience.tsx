import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router'
import { nativeRequest, nativeView, type NativeState } from '../api/native'
import { AssistantCore } from './AssistantCore'
import { bytes, percent } from './format'
import '../pages/native.css'

const NativeContext = createContext<NativeState | undefined>(undefined)
export const useNativeState = () => useContext(NativeContext)
const checkLabels: Record<string, string> = {
  ok: 'Ready', locked: 'Owner required', pending: 'Waiting', working: 'Checking',
  error: 'Failed', unavailable: 'Unavailable',
}

export function NativeExperience({ children }: { children: ReactNode }) {
  const [native, setNative] = useState<NativeState>()
  const [dismissed, dismiss] = useState(false)
  const [error, setError] = useState('')
  const navigate = useNavigate()
  useEffect(() => {
    if (!nativeView) return
    const bridge = nativeView
    let live = true
    function receive(event: Event) {
      const message = (event as MessageEvent).data
      if (message?.type === 'trion:desktop-state') { setNative(message.value); setError('') }
      if (message?.type === 'trion:desktop-navigate' && typeof message.path === 'string') {
        dismiss(true)
        navigate(message.path)
      }
    }
    bridge.addEventListener('message', receive)
    void nativeRequest('get').then(value => { if (live) setNative(value) })
      .catch(failure => { if (live) setError(String(failure.message)) })
    return () => { live = false; bridge.removeEventListener('message', receive) }
  }, [navigate])

  const boot = native?.boot
  const summary = boot?.assessment
  const open = () => { dismiss(true); navigate('/assistant') }
  return <NativeContext.Provider value={native}>
    {nativeView && !dismissed ? <main className="native-start" aria-labelledby="native-heading">
      <div className={'native-start-core' + (native?.settings.animation === false ? ' native-still' : '')}>
        <AssistantCore state={boot?.complete ? boot.degraded ? 'error' : 'completed' : 'standby'} />
      </div>
      <div className="native-start-data">
        <h1 id="native-heading">TRION AI</h1>
        <p className="native-start-state" role="status">{!boot?.complete ? 'Initializing local intelligence' :
          boot.degraded ? 'Degraded mode' : 'Ready'}</p>
        {error && <p role="alert">{error}</p>}
        <div className="native-buttons">
          <button type="button" className="memory-button memory-primary" onClick={open}>Open AI Core</button>
          {(boot?.degraded || error) && <button type="button" className="memory-button" onClick={() => {
            setError(''); void nativeRequest('retry').catch(failure => setError(failure.message))
          }}>Retry local services</button>}
        </div>
        <ol className="native-steps" aria-label="Startup checks">{(boot?.steps ?? [
          { label: 'Starting desktop host', state: 'working', detail: 'Connecting to the native window.' },
        ]).map(step => <li key={step.label} data-state={step.state}>
          <strong>{step.label}</strong>
          <span>{checkLabels[step.state] ?? step.state}</span>
          {step.detail && <small>{step.detail}</small>}
        </li>)}</ol>
        {summary && <section className="native-summary" aria-label="Startup assessment">
          <h2>Startup assessment</h2>
          <p>{summary.freshness} telemetry · CPU {percent(summary.cpu)} · RAM {percent(summary.ram)} ·
            {' '}{bytes(summary.availableBytes, 'GiB')} system storage available</p>
          {[...summary.findings, ...summary.limitations].map((finding, index) => <p key={index}>{finding}</p>)}
        </section>}
        {boot?.greeting && <p>{boot.greeting}</p>}
      </div>
    </main> : children}
  </NativeContext.Provider>
}
