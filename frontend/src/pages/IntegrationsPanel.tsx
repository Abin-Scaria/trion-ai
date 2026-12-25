import { useEffect, useState } from 'react'
import { ownerRequest } from '../api/memory'

const root = '/api/v1/integrations'
type Action = 'connect' | 'disconnect' | 'restore'
type Tool = {
  id: string; name: string; installed: boolean; version: string | null; supported_version: string | null
  automatic: boolean; manual: boolean; instructions: string; documentation: string | null
  configuration_found: boolean; state: string; configured: boolean; client_id: string | null
  token_created_utc: string | null; last_authenticated_utc: string | null; verified_utc: string | null
  revoked: boolean; default_model: boolean; has_backup: boolean
}
type Snapshot = { endpoint: string; model: string; gateway_running: boolean; tools: Tool[];
  events: { sequence: number; tool: string; action: string; at_utc: string }[] }
type Preview = { id: string; scope: string; changes: string[]; action: Action; expires_in_seconds: number }
type Token = { tool: string; value: string }

const labels: Record<string, string> = {
  connection_verified: 'Connection verified',
  configuration_changed_externally: 'Configuration changed externally',
  manual_setup_required: 'Manual setup required',
  gateway_unreachable: 'Gateway unreachable',
  authentication_failed: 'Authentication failed',
  model_unavailable: 'Model unavailable',
  configuration_pending_approval: 'Configuration pending approval',
}
function readable(value: string) {
  return labels[value] ?? value.charAt(0).toUpperCase() + value.slice(1).replaceAll('_', ' ')
}

export function IntegrationsPanel({ owner, historyOnly = false }: { owner: string; historyOnly?: boolean }) {
  const [snapshot, setSnapshot] = useState<Snapshot>()
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [query, setQuery] = useState('')
  const [makeDefault, setMakeDefault] = useState(false)
  const [preview, setPreview] = useState<Preview>()
  const [manual, setManual] = useState('')
  const [token, setToken] = useState<Token>()

  function message(failure: unknown) {
    return failure instanceof Error && failure.message !== 'System Memory could not be reached.'
      ? failure.message : 'Integrations unavailable on the running backend.'
  }

  useEffect(() => {
    const controller = new AbortController()
    void ownerRequest<Snapshot>(root, owner, controller.signal).then(data => setSnapshot(data)).catch((failure: unknown) => {
      if (!controller.signal.aborted) setError(message(failure))
    })
    return () => controller.abort()
  }, [owner])

  async function run<T>(path: string, body: object, update = true) {
    if (busy) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const result = await ownerRequest<T>(root + path, owner, undefined, { method: 'POST', body })
      if (update) setSnapshot(await ownerRequest<Snapshot>(root, owner))
      return result
    } catch (failure) { setError(message(failure)) }
    finally { setBusy(false) }
  }
  async function review(tool: Tool, action: Action) {
    const result = await run<Preview>('/' + tool.id + '/preview', { action, set_default: makeDefault }, false)
    if (result) setPreview(result)
  }
  async function approve(plan: Preview) {
    const result = await run<{ state: string }>('/approve/' + plan.id, { approved: true })
    setPreview(undefined)
    if (result) setNotice(readable(result.state))
  }
  async function copy(value: string, label: string) {
    try { await navigator.clipboard.writeText(value); setNotice(label + ' copied.') }
    catch { setError('Clipboard unavailable.') }
  }
  async function refresh() {
    const result = await run<Snapshot>('/refresh', {}, false)
    if (result) setSnapshot(result)
  }

  const matched = snapshot?.tools.filter(tool => tool.name.toLowerCase().includes(query.trim().toLowerCase())) ?? []
  function card(tool: Tool) {
    return <article className="vault-card" key={tool.id} aria-label={tool.name}>
      <header><h3>{tool.name}</h3><span>{readable(tool.state)}</span></header>
      <p>{tool.installed ? 'Detected' : 'Installation not detected'}{tool.version && ' · ' + tool.version}
        {tool.configuration_found && ' · Configuration found'}</p>
      {tool.supported_version && <p>Automatic setup for OpenCode {tool.supported_version}</p>}
      {tool.configured && <p>Model TRION Auto{tool.default_model && ' · Global default'} · Live inference unverified</p>}
      {tool.last_authenticated_utc && <p>Last authenticated <time dateTime={tool.last_authenticated_utc}>
        {new Date(tool.last_authenticated_utc).toLocaleString()}</time></p>}
      <div className="vault-actions">
        {tool.automatic && !tool.configured && <>
          <label><input type="checkbox" checked={makeDefault} onChange={event => setMakeDefault(event.target.checked)} />
            Set TRION Auto as global default</label>
          <button className="memory-button memory-primary" disabled={busy} onClick={() => void review(tool, 'connect')}>Connect OpenCode</button>
        </>}
        {tool.configured && <>
          <button className="memory-button" disabled={busy} onClick={async () => {
            const result = await run<{ state: string }>('/' + tool.id + '/verify', {})
            if (result) setNotice(readable(result.state))
          }}>Verify {tool.name}</button>
          <button className="memory-button" disabled={busy} onClick={() => void review(tool, 'disconnect')}>Disconnect {tool.name}</button>
          {tool.has_backup && <button className="memory-button" disabled={busy} onClick={() => void review(tool, 'restore')}>Restore configuration</button>}
        </>}
        {tool.manual && <button className="memory-button" onClick={() => { setToken(undefined); setManual(manual === tool.id ? '' : tool.id) }}
          aria-expanded={manual === tool.id}>Manual setup for {tool.name}</button>}
      </div>
      {manual === tool.id && snapshot && <>
        <p>{tool.instructions}</p>
        <p>Base URL <code>{snapshot.endpoint}</code> · Model <code>{snapshot.model}</code></p>
        {tool.documentation && <p><a target="_blank" rel="noreferrer" href={tool.documentation}>Official setup guide</a></p>}
        <div className="vault-actions">
          <button className="memory-button" onClick={() => void copy(snapshot.endpoint, 'Endpoint')}>Copy endpoint</button>
          <button className="memory-button" onClick={() => void copy(snapshot.model, 'Model ID')}>Copy model ID</button>
          {!tool.configured && <button className="memory-button" disabled={busy} onClick={async () => {
            if (!window.confirm('Create a dedicated revocable gateway token for this tool?')) return
            const result = await run<{ token: string }>('/' + tool.id + '/manual', { approved: true })
            if (result) setToken({ tool: tool.id, value: result.token })
          }}>Create client token</button>}
          {token?.tool === tool.id && <>
            <button className="memory-button memory-primary" onClick={() => void copy(token.value, 'Client token')}>Copy one-time token</button>
            <button className="memory-button" onClick={() => setToken(undefined)}>Dismiss token</button>
          </>}
        </div>
      </>}
    </article>
  }

  return <>
    {error && <p role="alert">{error} <button className="memory-button" onClick={() => void refresh()}>Refresh integrations</button></p>}
    {notice && <p role="status">{notice}</p>}
    {!snapshot && !error && <p role="status">Loading integrations…</p>}
    {snapshot && (historyOnly ? <section className="panel memory-panel">
      <h2>Integration activity</h2>
      {!snapshot.events.length ? <p>No integration events.</p> : <ul>{snapshot.events.map(item =>
        <li key={item.sequence}>{readable(item.action)} · {snapshot.tools.find(tool => tool.id === item.tool)?.name ?? item.tool} ·
          {' '}<time dateTime={item.at_utc}>{new Date(item.at_utc).toLocaleString()}</time></li>)}</ul>}
    </section> : <>
      <section className="panel memory-panel">
        <h2>Coding tool integrations</h2>
        <p>{snapshot.gateway_running ? 'Gateway running' : 'Gateway stopped'} · <code>{snapshot.endpoint}</code></p>
        <div className="vault-actions"><label>Search tools<input type="search" value={query} onChange={event => setQuery(event.target.value)} /></label>
          <button className="memory-button" disabled={busy} onClick={() => void refresh()}>Refresh detection</button></div>
      </section>
      {preview && <section className="panel memory-panel" aria-label="Configuration preview">
        <h2>Review {preview.action}</h2>
        <p>{preview.scope}</p>
        <ul>{preview.changes.map(change => <li key={change}>{change}</li>)}</ul>
        <p>This approval expires in {preview.expires_in_seconds} seconds.</p>
        <div className="vault-actions">
          <button className="memory-button memory-primary" disabled={busy} onClick={() => void approve(preview)}>Approve {preview.action}</button>
          <button className="memory-button" disabled={busy} onClick={() => setPreview(undefined)}>Cancel review</button>
        </div>
      </section>}
      <section className="panel memory-panel">
        <h2>Installed tools</h2>
        {!matched.some(tool => tool.installed) && <p>No detected tools match.</p>}
        {matched.filter(tool => tool.installed).map(card)}
      </section>
      <section className="panel memory-panel">
        <h2>Available integrations</h2>
        {!matched.some(tool => !tool.installed) && <p>No other tools match.</p>}
        {matched.filter(tool => !tool.installed).map(card)}
      </section>
    </>)}
  </>
}
