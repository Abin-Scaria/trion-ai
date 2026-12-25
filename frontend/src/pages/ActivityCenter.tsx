import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { ownerRequest } from '../api/memory'
import { nativeView } from '../api/native'
import './activity.css'

const root = '/api/v1/activity'
const categories: Record<string, string> = { gateway: 'API Gateway', vault: 'Credential Vault', integrations: 'Integrations',
  security: 'Security', system: 'System', assistant: 'AI Assistant', windows: 'Windows Actions', ml: 'Machine Learning', live: 'TRION Live', vision: 'TRION Vision', computer: 'Computer Use', automation: 'Workflows' }
const providerNames = ['nvidia', 'gemini', 'openai', 'anthropic', 'groq', 'deepseek', 'openrouter', 'ollama', 'custom']
const applications = { opencode: 'OpenCode', cline: 'Cline', continue: 'Continue', aider: 'Aider', roo: 'Roo Code',
  kilo: 'Kilo Code', cursor: 'Cursor', claude: 'Claude Code', codex: 'Codex CLI', windsurf: 'Windsurf', custom: 'Custom client' }
type Filter = { period: string; start: string; end: string; category: string; client: string; integration: string; provider: string
  status: string; severity: string; q: string; order: string }
const defaults: Filter = { period: '24h', start: '', end: '', category: '', client: '', integration: '', provider: '', status: '',
  severity: '', q: '', order: 'newest' }
type Event = { sequence: number; at_utc: string; schema_version: number; category: string; source_module?: string; event_type: string;
  status: string; severity: string; description: string; client_id: string | null; integration_id: string | null;
  provider: string | null; model: string | null; request_id: string | null; credential_id: string | null;
  duration_ms: number | null; input_tokens: number | null; output_tokens: number | null; total_tokens: number | null;
  reason: string | null; from_provider: string | null; policy: string | null; compatibility: string | null; legacy: number }
type Cursor = { at: string; sequence: number }
type Feed = { events: Event[]; cursor: Cursor | null; watermark: number; more: boolean; as_of_utc: string; history_revision: number }
type Client = { client_id: string; integration_id: string | null; requests: number; successful: number; failures: number;
  total_tokens: number | null; providers: string[]; authorized: boolean; last_authenticated_utc: string | null }
type Provider = { provider: string; model: string | null; credential_id: string | null; status: string; attempts: number;
  total_tokens: number | null; average_ms: number | null; last_success_utc: string | null; last_error_utc: string | null }
type Analytics = {
  requests: { events: number; completed: number; failed: number; cancelled: number; unknown: number }
  usage: { input_tokens: number | null; output_tokens: number | null; total_tokens: number | null; total_reports: number;
    routing_attempts: number; upstream_attempts: number; unknown_attempts: number; rate_limits: number; quota_events: number; budget_blocks: number }
  latency: { measured: number; average_ms: number | null; median_ms: number | null; p95_ms: number | null }
  provider_switches: number; active_clients: number; clients: Client[]; providers: Provider[]
  provider_totals: { provider: string; events: number; completed: number; cancelled: number; total_tokens: number | null }[]
  series: { day: string; requests: number; successful: number; total_tokens: number | null }[]
  estimated_cost_cents: number | null; pricing_available: boolean; retention_days: number; free_only: boolean; running: boolean
  health: { provider: string; status: string; checked_model: string | null }[]
  holds: { provider: string; quota_reported: boolean; cooldown_until: string | null }[]
  limits: { provider: string; paid_opt_in: boolean; daily_cents: number; monthly_cents: number }[]
}

function describe(value: string | null | undefined) { return value?.replaceAll('_', ' ') || 'Unavailable' }
function amount(value: number | null | undefined) { return value == null ? 'Unknown' : value.toLocaleString(undefined, { maximumFractionDigits: 1 }) }
function date(value: string | null | undefined) { return value ? new Date(value).toLocaleString() : 'Unavailable' }
function ms(value: number | null) { return value == null ? 'Unknown' : amount(value) + ' ms' }
function clientName(id: string | null, integration: string | null) {
  return (integration && applications[integration as keyof typeof applications]) || (id ? 'Client ' + id.slice(0, 8) : 'Unavailable')
}

function params(filters: Filter, view: string) {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(filters)) {
    if (!value || ((key === 'start' || key === 'end') && filters.period !== 'custom')) continue
    query.set(key, key === 'start' || key === 'end' ? new Date(value).toISOString() : value)
  }
  if (view !== 'all') query.set('view', view)
  return query
}

export function ActivityCenter({ owner }: { owner: string }) {
  const [draft, setDraft] = useState<Filter>(defaults)
  const [applied, setApplied] = useState<Filter>(defaults)
  const [view, setView] = useState<'all' | 'switching' | 'security'>('all')
  const [feed, setFeed] = useState<Feed>()
  const [summary, setSummary] = useState<Analytics>()
  const [page, setPage] = useState<Cursor>()
  const [detail, setDetail] = useState<Event>()
  const [selected, setSelected] = useState<number[]>([])
  const [paused, setPaused] = useState(false)
  const [busy, setBusy] = useState(false)
  const [retention, setRetention] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [exportText, setExportText] = useState('')
  const sequence = useRef(0)
  const historyRevision = useRef(0)
  const [revision, revise] = useState(0)
  const query = useMemo(() => params(applied, view).toString(), [applied, view])

  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    let lastAnalytics = 0
    async function readStats() {
      const stats = await ownerRequest<Analytics>(root + '/analytics?' + query, owner, controller.signal)
      if (!controller.signal.aborted) {
        setSummary(stats)
        setRetention(value => value || String(stats.retention_days))
        lastAnalytics = Date.now()
      }
    }
    function schedule() {
      if (!controller.signal.aborted && !paused && !page && applied.order === 'newest') {
        timer = window.setTimeout(() => void poll(), 5000)
      }
    }
    async function poll() {
      try {
        if (document.hidden) return
        const data = await ownerRequest<Feed>(root + '/events?' + query + '&after=' + sequence.current, owner, controller.signal)
        if (controller.signal.aborted) return
        if (historyRevision.current !== data.history_revision) {
          const current = await ownerRequest<Feed>(root + '/events?' + query, owner, controller.signal)
          if (controller.signal.aborted) return
          historyRevision.current = current.history_revision
          sequence.current = current.watermark
          setFeed(current)
          setSelected([])
          setDetail(undefined)
          await readStats()
          return
        }
        sequence.current = data.watermark
        setFeed(previous => {
          if (!previous) return data
          const unique = new Map([...previous.events, ...data.events].map(event => [event.sequence, event]))
          const limitList = [...unique.values()].sort((left, right) => right.at_utc.localeCompare(left.at_utc)
            || right.sequence - left.sequence)
          const events = limitList.slice(0, 100)
          const tail = events.at(-1)
          return { ...data, events, cursor: tail && (previous.cursor || limitList.length > 100) ?
            { at: tail.at_utc, sequence: tail.sequence } : null }
        })
        setError('')
        if (Date.now() - lastAnalytics >= 30000) await readStats()
      } catch { if (!controller.signal.aborted) setError('Activity disconnected. Showing the last successful update.') }
      finally { schedule() }
    }
    async function initial() {
      setError('')
      try {
        const position = page ? '&cursor_at=' + encodeURIComponent(page.at) + '&cursor_sequence=' + page.sequence : ''
        const data = await ownerRequest<Feed>(root + '/events?' + query + position, owner, controller.signal)
        if (controller.signal.aborted) return
        sequence.current = data.watermark
        historyRevision.current = data.history_revision
        setFeed(data)
        await readStats()
      } catch { if (!controller.signal.aborted) setError('Activity unavailable. Check the local backend and owner access.') }
      finally { schedule() }
    }
    void initial()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [applied.order, owner, page, paused, query, revision])

  function changeFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (draft.period === 'custom' && (!draft.start || !draft.end || new Date(draft.end) <= new Date(draft.start)
      || new Date(draft.end).getTime() - new Date(draft.start).getTime() > 31 * 86400000)) {
      setError('Choose an ordered range of at most 31 days.')
      return
    }
    setApplied(draft); setPage(undefined); setSelected([]); setDetail(undefined)
  }
  function refresh() { setPage(undefined); setSelected([]); revise(value => value + 1) }
  async function write(path: string, method: string, body: object, text: string) {
    if (busy) return
    setBusy(true); setError(''); setNotice('')
    try {
      await ownerRequest(root + path, owner, undefined, { method, body })
      setNotice(text); setDetail(undefined); refresh()
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'Activity request failed.') }
    finally { setBusy(false) }
  }
  async function exportHistory(format: 'json' | 'csv') {
    if (busy) return
    setBusy(true); setError('')
    try {
      const response = await fetch(root + '/export?' + query + '&format=' + format, {
        headers: { 'X-TRION-Memory-Key': owner }, cache: 'no-store', signal: AbortSignal.timeout(8000),
      })
      if (!response.ok) throw new Error('Could not export Activity.')
      const data = await response.blob()
      if (nativeView) setExportText(await data.text())
      else {
        const url = URL.createObjectURL(data)
        const link = document.createElement('a')
        link.href = url; link.download = 'trion-activity.' + format; link.click()
        window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      }
      setNotice(response.headers.get('X-TRION-Export-Truncated') === 'true' ? 'Export capped at 5,000 events.' :
        nativeView ? 'Copy the sanitized export below.' : 'Export prepared.')
    } catch { setError('Could not export Activity.') }
    finally { setBusy(false) }
  }

  const toggle = (sequence: number) => setSelected(values => values.includes(sequence) ?
    values.filter(value => value !== sequence) : [...values, sequence])
  const applyField = (field: keyof Filter, value: string) => setDraft({ ...draft, [field]: value })
  return <div className="activity-center">
    <section className="panel memory-panel">
      <h2>Activity Center</h2>
      <p>Owner-only history. Usage totals cover retained activity and follow the time, application and provider filters.</p>
      <form className="activity-filters" onSubmit={changeFilters}>
        <label>Time range<select value={draft.period} onChange={event => applyField('period', event.target.value)}>
          <option value="24h">Last 24 hours</option><option value="today">Today (UTC)</option><option value="7d">Last 7 days</option>
          <option value="30d">Last 30 days</option><option value="custom">Custom</option>
        </select></label>
        {draft.period === 'custom' && <><label>From<input type="datetime-local" required value={draft.start}
          onChange={event => applyField('start', event.target.value)} /></label><label>To<input type="datetime-local"
          required value={draft.end} onChange={event => applyField('end', event.target.value)} /></label></>}
        <label>Search descriptions<input type="search" maxLength={80} value={draft.q}
          onChange={event => applyField('q', event.target.value)} /></label>
        <label>Category<select value={draft.category} onChange={event => applyField('category', event.target.value)}>
          <option value="">All categories</option>{Object.entries(categories).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label>
        <label>Application<select value={draft.integration} onChange={event => applyField('integration', event.target.value)}>
          <option value="">All applications</option>{Object.entries(applications).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select></label>
        <label>Authenticated client<select value={draft.client} onChange={event => applyField('client', event.target.value)}>
          <option value="">All clients</option>{draft.client && !summary?.clients.some(item => item.client_id === draft.client)
            && <option value={draft.client}>{clientName(draft.client, null)}</option>}
          {summary?.clients.map(item => <option key={item.client_id} value={item.client_id}>{clientName(item.client_id, item.integration_id)}</option>)}
        </select></label>
        <label>Provider<select value={draft.provider} onChange={event => applyField('provider', event.target.value)}>
          <option value="">All providers</option>{providerNames.map(value => <option key={value}>{value}</option>)}
        </select></label>
        <label>Status<select value={draft.status} onChange={event => applyField('status', event.target.value)}>
          <option value="">All statuses</option>{['completed', 'failed', 'cancelled', 'blocked', 'recorded', 'provider_rate_limit',
            'provider_quota', 'budget_limit', 'unknown'].map(value => <option key={value} value={value}>{describe(value)}</option>)}
        </select></label>
        <label>Severity<select value={draft.severity} onChange={event => applyField('severity', event.target.value)}>
          <option value="">All severities</option>{['info', 'warning', 'error'].map(value => <option key={value}>{value}</option>)}
        </select></label>
        <label>Order<select value={draft.order} onChange={event => applyField('order', event.target.value)}>
          <option value="newest">Newest first</option><option value="oldest">Oldest first</option>
        </select></label>
        <div className="vault-actions"><button className="memory-button memory-primary">Apply filters</button>
          <button className="memory-button" type="button" onClick={() => {
            setDraft(defaults); setApplied(defaults); setView('all'); refresh()
          }}>Clear filters</button></div>
      </form>
    </section>
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {summary && <Usage summary={summary} />}
    <section className="panel memory-panel">
      <h2>{view === 'switching' ? 'Switching History' : view === 'security' ? 'Security' : 'Live Activity'}</h2>
      <div className="vault-actions">
        {([['all', 'Live Activity'], ['switching', 'Switching History'], ['security', 'Security']] as const).map(([key, label]) =>
          <button key={key} className="memory-button" type="button" aria-pressed={view === key} onClick={() => { setView(key); refresh() }}>{label}</button>)}
        <button className="memory-button" onClick={() => setPaused(value => !value)}>{paused ? 'Resume live updates' : 'Pause live updates'}</button>
        <button className="memory-button" onClick={refresh}>Refresh activity</button>
      </div>
      <p role="status">{page || applied.order === 'oldest' ? 'Archived page' : paused ? 'Live updates paused' : 'Live updates enabled'} ·
        {' '}Last update {date(feed?.as_of_utc)}</p>
      {!feed && !error && <p>Loading activity…</p>}
      {feed && !feed.events.length && <p>No events match these filters.</p>}
      {!!feed?.events.length && <div className="table-scroll" role="region" aria-label="Activity history" tabIndex={0}>
        <table><thead><tr>{['Select', 'Time', 'Category', 'Event', 'Status', 'Severity', 'Source'].map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
          <tbody>{feed.events.map(event => <tr key={event.sequence}>
            <td><input type="checkbox" aria-label={'Select event ' + event.sequence} checked={selected.includes(event.sequence)}
              disabled={selected.length >= 100 && !selected.includes(event.sequence)} onChange={() => toggle(event.sequence)} /></td>
            <td><time dateTime={event.at_utc}>{date(event.at_utc)}</time></td><td>{categories[event.category]}</td>
            <td><button className="memory-button" onClick={() => setDetail(event)}>{event.description}</button>
              {view === 'switching' && <p>{event.from_provider ?? 'Unknown'} → {event.provider ?? 'No alternate'} · {describe(event.reason)}</p>}</td>
            <td data-status={event.status}>{describe(event.status)}</td><td data-severity={event.severity}>{event.severity}</td>
            <td>{describe(event.source_module ?? event.category)}</td>
          </tr>)}</tbody>
        </table>
      </div>}
      {feed?.cursor && <button className="memory-button" onClick={() => {
        setPage(feed.cursor ?? undefined); setSelected([]); setDetail(undefined)
      }}>Next page</button>}
      {page && <button className="memory-button" onClick={refresh}>First page</button>}
      {detail && <section className="vault-card" aria-label="Event detail">
        <h3>{detail.description}</h3>
        <dl>{Object.entries({ 'Event ID': detail.sequence, 'Schema version': detail.schema_version, 'UTC timestamp': detail.at_utc,
          Source: describe(detail.source_module), Request: detail.request_id,
          Application: clientName(detail.client_id, detail.integration_id), Provider: detail.provider,
          'Previous provider': detail.from_provider, Model: detail.model, Credential: detail.credential_id, Reason: describe(detail.reason),
          Policy: describe(detail.policy), Compatibility: describe(detail.compatibility), Duration: ms(detail.duration_ms),
          Tokens: amount(detail.total_tokens), Provenance: detail.legacy ? 'Migrated activity' : 'Activity record',
        }).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value ?? 'Unavailable'}</dd></div>)}</dl>
        <button className="memory-button" onClick={() => setDetail(undefined)}>Close detail</button>
      </section>}
    </section>
    <section className="panel memory-panel">
      <h2>Activity Settings</h2>
      <form className="vault-actions" onSubmit={event => {
        event.preventDefault()
        if (window.confirm('Apply this retention policy and remove eligible older activity?')) {
          void write('/retention', 'PUT', { days: Number(retention), confirm: 'CHANGE RETENTION' }, 'Retention updated.')
        }
      }}><label>Retention days<input type="number" min={1} max={90} required value={retention}
        onChange={event => setRetention(event.target.value)} /></label>
        <button className="memory-button" disabled={busy}>Save retention</button></form>
      <p>History deletion preserves billing counters, quota holds and revocations.</p>
      <div className="vault-actions">
        <button className="memory-button" disabled={busy} onClick={() => void exportHistory('json')}>Export JSON</button>
        <button className="memory-button" disabled={busy} onClick={() => void exportHistory('csv')}>Export CSV</button>
        <button className="memory-button" disabled={busy || !selected.length} onClick={() => {
          if (window.confirm('Delete the selected activity events?')) void write('/delete', 'POST',
            { ids: selected, confirm: 'DELETE SELECTED' }, 'Selected activity deleted.')
        }}>Delete selected</button>
        <button className="memory-button" disabled={busy} onClick={() => {
          if (window.confirm('Clear all eligible activity history, including records outside these filters?')) {
            void write('/delete', 'POST', { confirm: 'CLEAR ACTIVITY' }, 'Activity history cleared.')
          }
        }}>Clear activity</button>
      </div>
      {exportText && <><label>Sanitized export<textarea readOnly value={exportText} rows={8} /></label>
        <button className="memory-button" onClick={() => setExportText('')}>Close export</button></>}
    </section>
  </div>
}

function Usage({ summary }: { summary: Analytics }) {
  const requests = summary.requests
  const usage = summary.usage
  const stats = [
    ['Requests', requests.events], ['Successful', requests.completed], ['Failed', requests.failed], ['Cancelled', requests.cancelled],
    ['Unknown outcomes', requests.unknown], ['Tokens reported', usage.total_tokens], ['Active clients', summary.active_clients],
    ['Provider switches', summary.provider_switches], ['Estimated cost', summary.estimated_cost_cents],
    ['Success rate', requests.events ? (100 * requests.completed / requests.events).toFixed(1) + '%' : null],
  ] as const
  const max = Math.max(1, ...summary.series.map(item => item.requests))
  return <>
    <section className="panel memory-panel"><h2>Overview</h2><dl className="activity-stats">{stats.map(([label, value]) =>
      <div key={label}><dt>{label}</dt><dd>{typeof value === 'string' ? value : amount(value)}</dd></div>)}</dl></section>
    <section className="panel memory-panel">
      <h2>Usage Analytics</h2>
      <p>{usage.upstream_attempts} upstream dispatch attempts · {usage.routing_attempts} routing attempts ·
        {' '}{usage.unknown_attempts} with unverified dispatch · {usage.total_reports} provider token reports</p>
      <p>Input tokens {amount(usage.input_tokens)} · Output tokens {amount(usage.output_tokens)} ·
        {' '}Rate limits {usage.rate_limits} · Quota events {usage.quota_events}</p>
      <p>Logical latency over {summary.latency.measured} observations · Average {ms(summary.latency.average_ms)} ·
        {' '}Median {ms(summary.latency.median_ms)} · P95 {ms(summary.latency.p95_ms)}</p>
      <h3>Usage over time (UTC)</h3>
      {!summary.series.length && <p>No gateway usage in this range.</p>}
      <ul className="activity-days">{summary.series.map(item => <li key={item.day}><time dateTime={item.day}>{item.day}</time>
        <meter value={item.requests} min={0} max={max} aria-label={item.day + ' requests'} />
        <span>{item.requests} requests · {item.successful} successful · {amount(item.total_tokens)} reported tokens</span></li>)}</ul>
      <h3>Application usage</h3>
      {!summary.clients.length && <p>No authenticated client usage in this range.</p>}
      <ul>{summary.clients.map(item => <li key={item.client_id}>
        <strong>{clientName(item.client_id, item.integration_id)}</strong> · {item.requests} requests · {item.successful} successful ·
        {' '}{item.failures} failed · {amount(item.total_tokens)} tokens · {item.providers.join(', ') || 'Provider unavailable'} ·
        {' '}{item.authorized ? 'Authorized' : 'Revoked or unavailable'} · Last authenticated {date(item.last_authenticated_utc)} · Cost unknown
      </li>)}</ul>
      <h3>Historical provider and model usage</h3>
      {!summary.providers.length && <p>No recorded upstream usage in this range.</p>}
      <ul>{summary.provider_totals.map(item => {
        const rates = item.events - item.cancelled
        return <li key={item.provider}>{item.provider} · {item.events} dispatch attempts ·
          {' '}{rates > 0 ? (100 * item.completed / rates).toFixed(1) + '% success, '
            + (100 * (rates - item.completed) / rates).toFixed(1) + '% failure among non-cancelled attempts' : 'Rates unknown'} ·
          {' '}{amount(item.total_tokens)} reported tokens</li>
      })}</ul>
      {!!summary.providers.length && <div className="table-scroll" role="region" aria-label="Historical provider usage" tabIndex={0}>
        <table><thead><tr>{['Provider', 'Model', 'Credential', 'Status', 'Attempts', 'Tokens', 'Average latency', 'Last success', 'Last error'].map(label =>
          <th key={label} scope="col">{label}</th>)}</tr></thead>
          <tbody>{summary.providers.map(item => <tr key={[item.provider, item.model, item.credential_id, item.status].join('/')}>
            <td>{item.provider}</td><td>{item.model ?? 'Unknown'}</td><td>{item.credential_id ?? 'Unavailable'}</td>
            <td>{describe(item.status)}</td><td>{item.attempts}</td><td>{amount(item.total_tokens)}</td><td>{ms(item.average_ms)}</td>
            <td>{date(item.last_success_utc)}</td><td>{date(item.last_error_utc)}</td>
          </tr>)}</tbody></table></div>}
    </section>
    <section className="panel memory-panel"><h2>Current Provider Health and Budget</h2>
      <p>Gateway {summary.running ? 'running' : 'stopped'} · {summary.free_only ? 'Free-only policy' : 'Paid routes require verified billing bounds'} ·
        {' '}{summary.pricing_available ? 'Pricing available' : 'Pricing unavailable'} · {usage.budget_blocks} budget blocks in range</p>
      <ul>{summary.health.map(item => <li key={item.provider}>{item.provider} · {describe(item.status)}
        {item.checked_model ? ' · ' + item.checked_model : ''}</li>)}</ul>
      {!summary.holds.length && <p>No provider quota restriction or cooldown recorded.</p>}
      <ul>{summary.holds.map(item => <li key={item.provider}>{item.provider} · {item.quota_reported ? 'Quota restriction reported' : 'Cooldown'}
        {item.cooldown_until && ' until ' + date(item.cooldown_until)}</li>)}</ul>
      <ul>{summary.limits.map(item => <li key={item.provider}>{item.provider} · {item.daily_cents} cents daily · {item.monthly_cents} cents monthly ·
        {' '}{item.paid_opt_in ? 'Paid opt-in set' : 'Paid opt-in disabled'}</li>)}</ul>
    </section>
  </>
}
