import { Activity, ArrowUpRight, Cpu, Database, HardDrive, Send, ShieldCheck, Square, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useLocation } from 'react-router'
import type { AssistantReply, Claim, Turn } from '../api/assistant'
import { intelligenceRoot, type ReadinessState } from '../api/integration'
import { ActivityLabel, AssistantCore, VoiceBay } from '../components/AssistantCore'
import { DesktopPanel, voiceLabels } from '../components/DesktopPanel'
import { useDesktop } from '../hooks/useDesktop'
import { metricLabel, savedValue } from '../components/MemoryDetail'
import { SaveMemory } from '../components/SaveMemory'
import { useOwnerKey } from '../api/memory'
import { AssistantFeedback, EvaluationDetails } from '../components/FeedbackEditor'
import { outcomes as reportedOutcomes, ratings } from '../api/feedback'
import { bytes, freshness, percent, timestamp } from '../components/format'
import { useAssistant } from '../hooks/useAssistant'
import { useReading } from '../hooks/useIntelligence'
import type { Telemetry } from '../hooks/useTelemetry'
import './assistant.css'

const suggestions = ['Why is my laptop running slowly?', 'Which apps are using the most memory?',
  'How much storage is available?', 'Why are anomaly alerts disabled?']
const providerLabels = {
  disabled: 'Gemini disabled', missing_credentials: 'Gemini credentials missing',
  missing_dependencies: 'Gemini dependencies missing', configured: 'Gemini configured',
  unavailable: 'Gemini unavailable',
}
const groups: { field: keyof Pick<AssistantReply, 'observations' | 'contributors' | 'recommendations' | 'missing' | 'model_limits'>; label: string }[] = [
  { field: 'observations', label: 'Observed facts' }, { field: 'contributors', label: 'Possible contributors' },
  { field: 'recommendations', label: 'Manual recommendations' }, { field: 'missing', label: 'Missing evidence' },
  { field: 'model_limits', label: 'Model limitations' },
]

function ReplyContent({ reply }: { reply: AssistantReply }) {
  const memoryKey = useOwnerKey()
  const citation = (claim: Claim) => claim.evidence_ids.map(id => reply.evidence.findIndex(item => item.id === id) + 1)
    .filter(index => index > 0).map(index => '[' + index + ']').join(' ')
  return <div className="hud-reply">
    <span className="hud-label">{reply.provider === 'gemini' ? 'Gemini tool orchestration' : 'Local deterministic assistant'}</span>
    <p>{reply.summary}</p>
    {groups.map(({ field, label }) => reply[field].length > 0 && <details key={field}
      open={reply.detail === 'detailed' || (reply.detail !== 'concise' && field === 'observations') || undefined}>
      <summary>{label}</summary>
      <ul>{reply[field].map((claim, index) => <li key={index}>{claim.text}
        {citation(claim) && <span className="hud-citation"> {citation(claim)}</span>}</li>)}</ul>
    </details>)}
    {!!reply.evidence.length && <details>
      <summary>Evidence references</summary>
      <ol>{reply.evidence.map(item => <li key={item.id}>
        {item.available ? <a href={item.endpoint} target="_blank" rel="noreferrer">{item.label}
          <ArrowUpRight size={12} aria-hidden="true" /></a> : item.label + ' · unavailable'}
        {item.captured_utc && <small>{timestamp(item.captured_utc)}</small>}
      </li>)}</ol>
    </details>}
    {memoryKey && reply.historical?.map(item => <article className="hud-historical" key={item.id}>
      <span className="hud-label">Historical system memory</span>
      <Link to={'/memory?record=' + item.id}>{item.title}</Link>
      <p>{timestamp(item.captured_utc)} · {item.relevance.join(' · ')}</p>
      {item.comparisons.length > 0 && <ul>{item.comparisons.map(comparison => <li key={comparison.metric}>
        {metricLabel(comparison.metric)} · Historical {savedValue(comparison.historical)} · Current {savedValue(comparison.current)}
      </li>)}</ul>}
      {item.owner_outcomes.map(outcome => <p key={outcome}><strong>Owner-reported</strong> · {outcome}</p>)}
    </article>)}
    {reply.recommendations_adapted && <p>Order adjusted using relevant owner feedback.</p>}
    {memoryKey && reply.feedback_history?.map(item => <article className="hud-historical" key={item.id}>
      <span className="hud-label">Historical owner feedback</span>
      <Link to={'/memory?feedback=' + item.id}>{ratings[item.rating]}</Link>
      {item.recommendation_action && <p>{item.recommendation_action}</p>}
      <p>{item.scope} · {timestamp(item.created_utc)}{item.attempted ? ' · Owner outcome ' + reportedOutcomes[item.outcome] : ''}</p>
    </article>)}
    {memoryKey && reply.feedback_evaluation && <EvaluationDetails result={reply.feedback_evaluation} />}
    {reply.save_report_id && reply.save_scope && <>
      <SaveMemory reportId={reply.save_report_id} scope={reply.save_scope} />
      <AssistantFeedback reportId={reply.save_report_id} proposed={reply.feedback_proposal} />
    </>}
  </div>
}

function ConversationTurn({ turn }: { turn: Turn }) {
  return <article className="hud-turn">
    <p className="hud-message"><span className="hud-label">You</span>{turn.user_message}</p>
    {turn.events.filter(event => event.state === 'provider_unavailable').map(event =>
      <p className="hud-notice" key={event.at_utc}>{event.detail}</p>)}
    {turn.reply && <ReplyContent reply={turn.reply} />}
    {turn.error && <p className="hud-error" role="alert">{turn.error}</p>}
    {turn.events.at(-1)?.state === 'cancelled' && <p className="hud-notice">Request cancelled.</p>}
  </article>
}

function ResourceStrip({ telemetry }: { telemetry: Telemetry }) {
  const sample = telemetry.latest.data?.sample
  const age = sample ? freshness(sample.timestamp_utc, telemetry.latest.data?.stale === true,
    telemetry.health.data?.sample_interval_seconds, telemetry.now) : 'Unavailable'
  const status = telemetry.latest.kind === 'error' && age === 'Current' ? 'Last received' : age
  const total = sample?.disk_total_bytes
  const used = sample?.disk_used_bytes
  const available = total != null && used != null && total > 0 && used >= 0 && used <= total ? total - used : null
  const stats = [
    { icon: Cpu, label: 'CPU load', value: percent(sample?.cpu_pct ?? null), fill: sample?.cpu_pct },
    { icon: Database, label: 'RAM load', value: percent(sample?.ram_pct ?? null), fill: sample?.ram_pct },
    { icon: HardDrive, label: 'Storage free', value: bytes(available, 'GiB'), fill: available != null && total ? available / total * 100 : null },
  ]
  return <div className="hud-resources" aria-label="Live system metrics">
    {stats.map(({ icon: Icon, label, value, fill }) => <article key={label} className="hud-metric">
      <span><Icon size={14} aria-hidden="true" /> {label}</span>
      <strong>{value}</strong>
      <div className="hud-meter" aria-hidden="true">
        {fill != null && <i style={{ width: Math.max(0, Math.min(fill, 100)) + '%' }} />}
      </div>
      <small>{fill == null ? 'Unavailable' : status}</small>
    </article>)}
  </div>
}

export function AssistantPage({ telemetry }: { telemetry: Telemetry }) {
  const { hash } = useLocation()
  useEffect(() => {
    if (hash === '#desktop-voice-title') requestAnimationFrame(() => {
      document.getElementById('desktop-voice-title')?.focus()
    })
  }, [hash])
  const agent = useAssistant()
  const desktop = useDesktop(agent.sessionId)
  const readiness = useReading<ReadinessState>(intelligenceRoot + '/readiness', agent.conversation?.turns.length ?? 0)
  const [draft, setDraft] = useState('')
  const [allowGemini, setAllowGemini] = useState(false)
  const turns = agent.conversation?.turns ?? []
  const latest = turns.at(-1)
  const event = latest?.events.at(-1)
  const state = agent.error ? 'error' : agent.pending && !agent.active ? 'processing' : event?.state ?? 'standby'
  const voice = desktop.status
  const core = voice?.action.pending?.state === 'awaiting_confirmation' ? 'awaiting_confirmation'
    : voice?.action.pending?.state === 'executing' ? 'executing'
      : voice?.enabled && voice.phase !== 'standby' ? voice.phase : state
  const tools = turns.flatMap(turn => turn.events).filter(item => item.tool && item.outcome !== 'running').slice(-5).reverse()
  const lastTool = tools.find(item => item.outcome === 'completed')
  const thread = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const isReady = agent.provider?.gemini === 'configured' || agent.provider?.gemini === 'unavailable'
  const busy = agent.pending || Boolean(agent.active)

  useEffect(() => {
    if (thread.current) thread.current.scrollTop = thread.current.scrollHeight
  }, [latest?.request_id, latest?.reply, latest?.error])

  async function send(event: FormEvent) {
    event.preventDefault()
    if (!draft.trim() || busy) return
    const message = draft.trim()
    if (await agent.send(message, allowGemini && isReady)) {
      setDraft('')
      input.current?.focus()
    }
  }

  return <div className="assistant-hud">
    <header className="hud-heading">
      <div>
        <p className="hud-kicker"><span /> TRION AI / OBSIDIAN HUD</p>
        <h1>AI Core</h1>
        <p>Local diagnostics and owner-controlled Windows actions</p>
      </div>
      <a className="hud-voice-link" href="#desktop-voice-title">Voice and actions <ArrowUpRight size={14} aria-hidden="true" /></a>
      <Link className="hud-voice-link" to="/live">TRION Live <ArrowUpRight size={14} aria-hidden="true" /></Link>
    </header>

    <div className="hud-grid">
      <section className="hud-panel hud-core-panel" aria-labelledby="hud-core-title">
        <header className="hud-panel-heading">
          <h2 id="hud-core-title"><Activity size={18} aria-hidden="true" /> Core status</h2>
          <ActivityLabel state={core} />
        </header>
        <div className="hud-stage">
          <span className="hud-stage-label" aria-hidden="true">TRION / LOCAL CORE</span>
          <AssistantCore state={core} />
        </div>
        <VoiceBay active={voice?.mic_active && voice.phase === 'listening'} level={voice?.level}
          label={desktop.error && !voice ? 'Voice status unavailable' : voice?.enabled ? voiceLabels[voice.phase] : 'Voice disabled'} />
        <ResourceStrip telemetry={telemetry} />
        <div className="hud-readiness">
          <ShieldCheck size={16} aria-hidden="true" />
          {readiness.kind === 'ready' ? readiness.data.models.some(item => item.operational_active) ?
            'Operational models available' : 'Operational models inactive' :
            readiness.kind === 'loading' ? 'Checking model readiness' : 'Model readiness unavailable'}
          <Link to="/intelligence" aria-label="Open model readiness details"><ArrowUpRight size={16} /></Link>
        </div>
      </section>

      <section className="hud-panel hud-console" aria-labelledby="hud-console-title">
        <header className="hud-panel-heading">
          <h2 id="hud-console-title">Conversation</h2>
          <button className="hud-icon-button" type="button" title="Clear conversation" aria-label="Clear conversation"
            disabled={busy || turns.length === 0} onClick={() => void agent.clear()}><Trash2 size={16} /></button>
        </header>
        <div className="hud-provider">
          <span className="hud-provider-mode"><i />{allowGemini && isReady ? 'Gemini requested' : 'Local mode'}</span>
          <span>{agent.provider ? providerLabels[agent.provider.gemini] : 'Provider status unavailable'}</span>
        </div>
        <div className="hud-thread" role="region" aria-label="Conversation messages" tabIndex={0} ref={thread}>
          {turns.length ? turns.map(turn => <ConversationTurn key={turn.request_id} turn={turn} />) :
            <div className="hud-intro">
              <h3>What would you like to check?</h3>
              <p>Ask about resource use, recent activity, or a diagnostic report.</p>
              <div className="hud-suggestions">{suggestions.map(question => <button type="button" key={question}
                disabled={busy} onClick={() => { setDraft(question); input.current?.focus() }}>
                {question}<ArrowUpRight size={13} aria-hidden="true" />
              </button>)}</div>
            </div>}
        </div>
        <div className="hud-compose">
          {agent.error && <p className="hud-error" role="alert">{agent.error}</p>}
          {busy && <p className="hud-notice" aria-live="polite">{event?.detail ?? 'Sending request to the local backend.'}</p>}
          <form onSubmit={event => void send(event)}>
            <label htmlFor="assistant-prompt">Diagnostic message</label>
            <div className="hud-input">
              <textarea id="assistant-prompt" ref={input} rows={2} maxLength={600} value={draft}
                onChange={event => setDraft(event.target.value)} placeholder="Ask about your system…"
                onKeyDown={event => {
                  if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault()
                    event.currentTarget.form?.requestSubmit()
                  }
                }} />
              {agent.active ? <button className="hud-send" type="button" aria-label="Cancel request" title="Cancel request"
                onClick={() => void agent.cancel()} disabled={agent.pending}><Square size={18} /></button> :
                <button className="hud-send" type="submit" aria-label="Send message" title="Send message"
                  disabled={busy || !draft.trim()}><Send size={18} /></button>}
            </div>
          </form>
          <details className="hud-provider-details">
            <summary>External provider options</summary>
            <label><input type="checkbox" disabled={!isReady || busy} checked={allowGemini}
              onChange={event => setAllowGemini(event.target.checked)} /> Allow Gemini for requests in this view</label>
            {agent.provider && <p>{agent.provider.disclosure}</p>}
          </details>
        </div>
      </section>
    </div>

    <section className="hud-panel hud-tool-panel" aria-labelledby="hud-tools-title">
      <header className="hud-panel-heading">
        <h2 id="hud-tools-title"><ShieldCheck size={17} aria-hidden="true" /> Recent tool activity</h2>
        {lastTool && <span>Latest completed · {lastTool.tool?.replaceAll('_', ' ')}</span>}
      </header>
      {tools.length ? <ul>{tools.map((item, index) => <li key={item.at_utc + index}>
        <code>{item.tool}</code><span>{item.outcome}</span>
        <time dateTime={item.at_utc}>{timestamp(item.at_utc)}</time>
        {item.duration_ms !== null && <span>{item.duration_ms.toFixed(1)} ms</span>}
      </li>)}</ul> : <p>Tool executions appear here after a supported diagnostic request.</p>}
    </section>
    <DesktopPanel desktop={desktop} />
  </div>
}
