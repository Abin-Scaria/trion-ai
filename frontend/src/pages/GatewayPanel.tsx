import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { ownerRequest } from '../api/memory'

const root = '/api/v1/gateway'
const names = { nvidia: 'NVIDIA NIM', gemini: 'Google Gemini', openai: 'OpenAI', ollama: 'Ollama' }
type Provider = keyof typeof names
type TextProfile = 'coding' | 'general' | 'reasoning'
const profiles = [
  ['automatic', 'Automatic'], ['coding', 'Coding'], ['general', 'General conversation'],
  ['reasoning', 'Mathematics and reasoning'], ['vision', 'Vision · unavailable'], ['local-only', 'Local only'],
]
type Target = {
  provider: Provider; model: string | null; credential_id: string | null; account: string | null; project: string | null
  profiles: TextProfile[]
  remote_consent: boolean; paid_opt_in: boolean; day_cents: number; month_cents: number; day_requests: number; day_tokens: number
}
type Policy = {
  profile: string; local_fallback: boolean; failover: boolean; cross_provider_context: boolean; free_only: boolean
  max_concurrent: number; max_context_tokens: number; targets: Target[]
}
type VaultCredential = { id: string; alias: string; provider: string; enabled: boolean; account: string | null; project: string | null }
type GatewayEvent = {
  sequence: number; at_utc: string; provider: Provider | null; model: string | null; credential_alias: string | null
  input_tokens: number | null; output_tokens: number | null; total_tokens: number | null
  latency_ms: number; status: string; failover_reason: string | null
}
type Status = {
  endpoint: string; running: boolean; active: Provider[]; policy: Policy; events: GatewayEvent[]
  providers: { provider: Provider; status: string; checked_model: string | null }[]
  clients: { id: string; label: string }[]
}

function defaults(provider: Provider): Target {
  return { provider, model: null, credential_id: null, account: null, project: null,
    profiles: ['coding', 'general', 'reasoning'],
    remote_consent: false, paid_opt_in: false, day_cents: 0, month_cents: 0, day_requests: 100, day_tokens: 250000 }
}
function visible(value: string) { return value.replaceAll('_', ' ') }

export function GatewayPanel({ owner, credentials, historyOnly = false }:
  { owner: string; credentials: VaultCredential[]; historyOnly?: boolean }) {
  const [state, setState] = useState<Status>()
  const [draft, setDraft] = useState<Policy>()
  const [provider, setProvider] = useState<Provider>('ollama')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [token, setToken] = useState('')
  const [label, setLabel] = useState('')

  const refresh = useCallback(async (signal?: AbortSignal) => {
    try {
      const data = await ownerRequest<Status>(root, owner, signal)
      if (!signal?.aborted) {
        setState(data)
        setDraft(current => current ?? data.policy)
      }
    } catch (failure) {
      if (!signal?.aborted) setError(failure instanceof Error && failure.message !== 'System Memory could not be reached.'
        ? failure.message : 'Gateway unavailable on the running backend.')
    }
  }, [owner])

  useEffect(() => {
    const controller = new AbortController()
    void refresh(controller.signal)
    return () => controller.abort()
  }, [refresh])

  useEffect(() => {
    if (!state?.running) return
    const controller = new AbortController()
    const timer = window.setInterval(() => {
      if (!document.hidden) void refresh(controller.signal)
    }, 5000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [state?.running, refresh])

  async function action<T>(path: string, method: string, body: object, success: string) {
    if (busy) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const result = await ownerRequest<T>(root + path, owner, undefined, { method, body })
      setNotice(success)
      await refresh()
      return result
    } catch (failure) {
      setError(failure instanceof Error && failure.message !== 'System Memory could not be reached.'
        ? failure.message : 'Gateway unavailable on the running backend.')
    } finally { setBusy(false) }
  }

  async function copy(value: string, message: string) {
    setError('')
    try { await navigator.clipboard.writeText(value); setNotice(message) }
    catch { setError('Clipboard unavailable. Select and copy the value manually.') }
  }
  function update(fields: Partial<Policy>) {
    setDraft(current => current && { ...current, ...fields })
  }
  function updateTarget(index: number, fields: Partial<Target>) {
    if (draft) update({ targets: draft.targets.map((item, position) => position === index ? { ...item, ...fields } : item) })
  }
  function reorder(index: number, offset: number) {
    if (!draft) return
    const destination = index + offset
    const targets = draft.targets.map((item, position) => position === index ? draft.targets[destination]
      : position === destination ? draft.targets[index] : item)
    update({ targets })
  }
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!draft) return
    const enablesCloud = draft.targets.some(item => item.remote_consent &&
      !state?.policy.targets.some(saved => saved.provider === item.provider && saved.credential_id === item.credential_id
        && saved.model === item.model && saved.remote_consent && (!item.paid_opt_in || saved.paid_opt_in)))
    if ((enablesCloud || (draft.cross_provider_context && !state?.policy.cross_provider_context)) &&
      !window.confirm('Authorize eligible external routes to receive coding prompts, messages and tool schemas? Review the selected providers and costs.')) return
    await action('/policy', 'PUT', draft, 'Gateway policy saved.')
  }

  return <>
    {error && <p role="alert">{error} <button type="button" className="memory-button" onClick={() => {
      setError(''); void refresh()
    }}>Refresh gateway</button></p>}
    {notice && <p role="status">{notice}</p>}
    {!state && !error && <p role="status">Loading Gateway…</p>}
    {state && draft && <>
      {!historyOnly && <>
        <section className="panel memory-panel">
          <h2>Gateway control center</h2>
          <p role="status">{state.running ? 'Running' : 'Stopped'} · <code>{state.endpoint}</code></p>
          <p>Model <code>trion-auto</code> · Active providers {state.active.map(item => names[item]).join(', ') || 'None'}</p>
          <div className="vault-actions">
            <button className="memory-button memory-primary" disabled={busy} onClick={() => void action(
              state.running ? '/stop' : '/start', 'POST', {}, state.running ? 'Gateway stopped.' : 'Gateway started.',
            )}>{state.running ? 'Stop gateway' : 'Start gateway'}</button>
            <button className="memory-button" onClick={() => void copy(state.endpoint, 'Endpoint copied.')}>Copy endpoint</button>
            <button className="memory-button" disabled={busy} onClick={() => void action('/check-local', 'POST', {},
              'Local model catalog verified. See provider status.')}>Check local model</button>
            <button className="memory-button" onClick={() => void refresh()}>Refresh status</button>
          </div>
          <ul>{state.providers.map(item => <li key={item.provider}>{names[item.provider]} · {visible(item.status)}
            {item.checked_model && <> · <code>{item.checked_model}</code></>}</li>)}</ul>
        </section>
        <section className="panel memory-panel">
          <h2>Gateway authentication</h2>
          <form className="memory-form" onSubmit={async event => {
            event.preventDefault()
            setToken('')
            const result = await action<{ token: string }>('/clients', 'POST', { label: label.trim() }, 'Gateway client created.')
            if (result) { setToken(result.token); setLabel('') }
          }}>
            <label>Client label<input required value={label} maxLength={48} onChange={event => setLabel(event.target.value)} /></label>
            <button className="memory-button" disabled={busy}>Create client token</button>
          </form>
          {token && <div className="vault-card">
            <label>New token shown once <input value={token} readOnly autoComplete="off" /></label>
            <div className="vault-actions"><button className="memory-button" onClick={() => void copy(token, 'Client token copied.')}>Copy token</button>
              <button className="memory-button" onClick={() => setToken('')}>Hide token</button></div>
          </div>}
          {!state.clients.length && <p>No gateway clients.</p>}
          {state.clients.map(client => <div className="vault-card" key={client.id}>{client.label} <button className="memory-button"
            disabled={busy} onClick={() => {
              if (window.confirm('Revoke this gateway client and cancel its active requests?')) {
                setToken('')
                void action('/clients/' + client.id, 'DELETE', {}, 'Client revoked.')
              }
            }}>Revoke {client.label}</button></div>)}
        </section>
        <section className="panel memory-panel">
          <h2>Routing and budget</h2>
          <p>Routes run in priority order. Cloud routes require consent and a verified cost bound. Local routes use request and token limits.</p>
          <form className="memory-form" onSubmit={event => void save(event)}>
            <div className="vault-form">
              <label>Routing mode<select value={draft.profile} onChange={event => update({ profile: event.target.value })}>
                {profiles.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select></label>
              <label>Concurrent requests<input type="number" min={1} max={4} value={draft.max_concurrent}
                onChange={event => update({ max_concurrent: Number(event.target.value) })} /></label>
              <label>Context allowance<input type="number" min={512} max={131072} value={draft.max_context_tokens}
                onChange={event => update({ max_context_tokens: Number(event.target.value) })} /></label>
              <label><input type="checkbox" checked={draft.free_only} onChange={event => update({ free_only: event.target.checked })} /> Free only</label>
              <label><input type="checkbox" checked={draft.failover} onChange={event => update({ failover: event.target.checked })} /> Automatic failover</label>
              <label><input type="checkbox" checked={draft.local_fallback} onChange={event => update({ local_fallback: event.target.checked })} /> Local fallback</label>
              <label><input type="checkbox" checked={draft.cross_provider_context}
                onChange={event => update({ cross_provider_context: event.target.checked })} /> Allow eligible providers to receive conversation history</label>
            </div>
            {draft.targets.map((item, index) => <fieldset key={item.provider} className="vault-card">
              <legend>{names[item.provider]}</legend>
              <div className="vault-form">
                {(['coding', 'general', 'reasoning'] as const).map(profile => <label key={profile}>
                  <input type="checkbox" checked={item.profiles.includes(profile)}
                    disabled={item.profiles.length === 1 && item.profiles.includes(profile)}
                    onChange={event => updateTarget(index, { profiles: event.target.checked ? [...item.profiles, profile]
                      : item.profiles.filter(value => value !== profile) })} /> {profiles.find(([value]) => value === profile)?.[1]}
                </label>)}
                <label>Model ID<input value={item.model ?? ''} required={item.provider !== 'ollama'} maxLength={160}
                  placeholder={item.provider === 'ollama' ? 'Discover an installed model' : undefined}
                  onChange={event => updateTarget(index, { model: event.target.value || null })} /></label>
                {item.provider !== 'ollama' && <>
                  <label>Vault credential<select required value={item.credential_id ?? ''} onChange={event => {
                    const selected = credentials.find(credential => credential.id === event.target.value)
                    updateTarget(index, { credential_id: selected?.id ?? null, account: selected?.account ?? null, project: selected?.project ?? null })
                  }}><option value="">Select an enabled credential</option>
                    {credentials.filter(credential => credential.enabled && credential.provider === item.provider)
                      .map(credential => <option key={credential.id} value={credential.id}>{credential.alias}</option>)}
                  </select></label>
                  <label><input type="checkbox" checked={item.remote_consent}
                    onChange={event => updateTarget(index, { remote_consent: event.target.checked })} /> Allow external processing</label>
                  <label><input type="checkbox" checked={item.paid_opt_in}
                    onChange={event => updateTarget(index, { paid_opt_in: event.target.checked })} /> Allow verified paid usage</label>
                  <label>Daily USD cents<input type="number" min={0} max={100000} value={item.day_cents}
                    onChange={event => updateTarget(index, { day_cents: Number(event.target.value) })} /></label>
                  <label>Monthly USD cents<input type="number" min={0} max={1000000} value={item.month_cents}
                    onChange={event => updateTarget(index, { month_cents: Number(event.target.value) })} /></label>
                </>}
                <label>Daily requests<input type="number" min={1} max={10000} value={item.day_requests}
                  onChange={event => updateTarget(index, { day_requests: Number(event.target.value) })} /></label>
                <label>Daily admission tokens<input type="number" min={1} max={10000000} value={item.day_tokens}
                  onChange={event => updateTarget(index, { day_tokens: Number(event.target.value) })} /></label>
              </div>
              <div className="vault-actions">
                <button type="button" className="memory-button" aria-label={'Move ' + names[item.provider] + ' up'}
                  disabled={index === 0} onClick={() => reorder(index, -1)}>Move up</button>
                <button type="button" className="memory-button" aria-label={'Move ' + names[item.provider] + ' down'}
                  disabled={index === draft.targets.length - 1} onClick={() => reorder(index, 1)}>Move down</button>
                <button type="button" className="memory-button" onClick={() => update({
                  targets: draft.targets.filter(target => target.provider !== item.provider),
                })}>Remove {names[item.provider]}</button>
              </div>
            </fieldset>)}
            <div className="vault-actions">
              <label>Provider to add<select value={provider} onChange={event => setProvider(event.target.value as Provider)}>
                {(Object.keys(names) as Provider[]).map(id => <option key={id} value={id}>{names[id]}</option>)}</select></label>
              <button type="button" className="memory-button" disabled={draft.targets.some(item => item.provider === provider)}
                onClick={() => update({ targets: [...draft.targets, defaults(provider)] })}>Add route</button>
              <button className="memory-button memory-primary" disabled={busy}>Save policy</button>
            </div>
          </form>
        </section>
      </>}
      <section className="panel memory-panel">
        <h2>Gateway requests</h2>
        {historyOnly && <button className="memory-button" onClick={() => void refresh()}>Refresh gateway activity</button>}
        {!state.events.length ? <p>No gateway requests recorded.</p> : <ul>{state.events.map(event =>
          <li key={event.sequence}><time dateTime={event.at_utc}>{new Date(event.at_utc).toLocaleString()}</time> ·
            {' '}{event.provider ? names[event.provider] : 'No provider'} {event.model && <>· <code>{event.model}</code></>} · {visible(event.status)} ·
            {' '}{event.latency_ms} ms · {event.total_tokens === null ? 'Usage unknown' : event.total_tokens + ' provider-reported tokens'}
            {event.failover_reason && <> · Previous route {visible(event.failover_reason)}</>}</li>)}</ul>}
      </section>
    </>}
  </>
}
