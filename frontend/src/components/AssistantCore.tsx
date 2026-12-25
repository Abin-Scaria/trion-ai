import { Activity, AudioLines } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { ActivityState } from '../api/assistant'
import type { VoicePhase } from '../api/desktop'

export type CoreState = ActivityState | VoicePhase

const positions = Array.from({ length: 72 }, (_, index) => index * 5)
const brackets = 'M8 35V8h27 M355 8h27v27 M382 355v27h-27 M35 382H8v-27'

export function AssistantCore({ state }: { state: CoreState }) {
  const [hidden, setHidden] = useState(document.hidden)
  useEffect(() => {
    const handler = () => setHidden(document.hidden)
    document.addEventListener('visibilitychange', handler)
    return () => document.removeEventListener('visibilitychange', handler)
  }, [])
  return <div className="assistant-core" data-state={state} data-hidden={hidden}
    role="img" aria-label="TRION AI Core ring display">
    <svg viewBox="0 0 390 390" aria-hidden="true">
    <defs>
      <radialGradient id="core-field">
        <stop stopColor="#f97316" stopOpacity=".12" />
        <stop offset=".78" stopColor="#f97316" stopOpacity=".035" />
        <stop offset="1" stopColor="#f97316" stopOpacity="0" />
      </radialGradient>
      <linearGradient id="core-heat" x1="0" y1="0" x2="1" y2="1">
        <stop stopColor="#ffb454" /><stop offset="1" stopColor="#f97316" />
      </linearGradient>
    </defs>
    <circle cx="195" cy="195" r="185" fill="url(#core-field)" />
    <path d={brackets} className="core-brackets" />
    <path d="M16 195h104m150 0h104 M195 16v104m0 150v104" className="core-crosshair" />
    <circle cx="195" cy="195" r="167" className="core-guide" />
    <circle cx="195" cy="195" r="141" className="core-guide" />
    <circle cx="195" cy="195" r="108" className="core-guide" />
    <g className="core-ticks">
      {positions.map((angle, index) => <line key={angle} x1="195" y1={index % 6 === 0 ? 23 : 29} x2="195" y2="35"
        transform={'rotate(' + angle + ' 195 195)'} className={index % 6 === 0 ? 'core-major' : undefined} />)}
    </g>
    <circle cx="195" cy="195" r="88" className="core-inner" />
    <line x1="164" x2="226" y1="251" y2="251" className="core-crosshair" />
    <path d="M146 196h23l11-16 13 37 15-50 11 29h25" fill="none" stroke="url(#core-heat)"
      strokeWidth="3.7" strokeLinecap="round" strokeLinejoin="round" className="core-heartbeat" />
    <text x="198" y="236" textAnchor="middle" className="core-mark">TRION</text>
    </svg>
    <svg className="core-orbit core-orbit-outer" fill="none" viewBox="0 0 390 390" aria-hidden="true">
      <circle cx="195" cy="195" r="151" stroke="#f97316" strokeOpacity=".67" strokeWidth="2.5"
        pathLength="360" strokeDasharray="53 12 8 19 37 14 10 27" />
      <circle cx="195" cy="195" r="145" stroke="url(#core-heat)" strokeWidth="6"
        pathLength="360" strokeDasharray="41 12 9 118" />
      <circle cx="195" cy="195" r="158" stroke="#ffb454" strokeOpacity=".55" strokeWidth="1"
        pathLength="360" strokeDasharray="15 11 7 56 20 71" />
    </svg>
    <svg className="core-orbit core-orbit-inner" fill="none" viewBox="0 0 390 390" aria-hidden="true">
      <circle cx="195" cy="195" r="124" stroke="#f97316" strokeWidth="1.4" strokeOpacity=".7"
        pathLength="360" strokeDasharray="22 8 8 10 49 23" />
      <circle cx="195" cy="195" r="115" stroke="#ffb454" strokeWidth="3" strokeOpacity=".7"
        pathLength="360" strokeDasharray="36 84" />
    </svg>
  </div>
}

export function VoiceBay({ active = false, level = 0, label }: { active?: boolean; level?: number; label: string }) {
  const [samples, setSamples] = useState<number[]>([])
  useEffect(() => {
    if (active) setSamples(previous => [...previous.slice(-27), level])
    else setSamples([])
  }, [active, level])
  const bars = active ? [...Array.from({ length: 28 - samples.length }, () => 0), ...samples]
    : Array.from({ length: 28 }, () => 0)
  return <div className="voice-bay">
    <AudioLines size={16} aria-hidden="true" />
    <span>Voice interface</span>
    <div className="voice-track" aria-hidden="true">{bars.map((level, index) =>
      <i key={index} style={{ height: 2 + Math.max(0, Math.min(level, 1)) * 18 }} />)}</div>
    <small>{label}</small>
  </div>
}

export const activityLabels: Record<CoreState, string> = {
  standby: 'Standby', processing: 'Processing request', calling_tool: 'Calling diagnostic tool',
  analyzing: 'Analyzing evidence', completed: 'Task completed', error: 'Error',
  provider_unavailable: 'Provider unavailable', cancelled: 'Cancelled',
  disabled: 'Voice disabled', wake_detected: 'Wake word detected', preparing: 'Preparing microphone',
  listening: 'Listening', transcribing: 'Transcribing', review: 'Review recognized command',
  thinking: 'Processing voice request', speaking: 'Speaking', awaiting_confirmation: 'Awaiting action confirmation',
  executing: 'Executing authorized action',
}

export function ActivityLabel({ state }: { state: CoreState }) {
  return <span className="core-status" data-state={state} role="status">
    <Activity size={15} aria-hidden="true" /> {activityLabels[state]}
  </span>
}
