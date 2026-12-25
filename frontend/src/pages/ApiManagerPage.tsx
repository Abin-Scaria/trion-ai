import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { MemoryError, ownerRequest, useOwnerKey } from '../api/memory'
import { GatewayPanel } from './GatewayPanel'
import { IntegrationsPanel } from './IntegrationsPanel'
import { ActivityCenter } from './ActivityCenter'
import './vault.css'

const prefix = '/api/v1/vault'
const tabs = ['API Vault', 'Gateway', 'Integrations', 'Activity', 'Settings'] as const
type Tab = typeof tabs[number]
type Provider = { id: string; name: string; authentication: string; endpoint: string | null; validation: string }
type Credential = {
  id: string; provider: string; alias: string; account: string | null; project: string | null
  quota_group: string | null; endpoint: string | null; priority: number; enabled: boolean
  masked: string | null; health: string; reason: string | null; checked_utc: string | null
  cooldown_utc: string | null; created_utc: string; updated_utc: string
}
type VaultSettings = { pending_deletion: number }
type Snapshot = { providers: Provider[]; records: Credential[]; settings: VaultSettings }
type Write = { method: string; body: object }

function vaultMessage(failure: unknown) {
  if (failure instanceof MemoryError && failure.message !== 'System Memory could not be reached.') return failure.message
  if (failure instanceof MemoryError && failure.status === 404) return 'The running backend does not offer the API Vault route.'
  return 'The API Vault could not be reached. Check the local backend connection.'
}
const healthLabels: Record<string, string> = {
  not_validated: 'Not validated', available: 'Catalog verified', disabled: 'Disabled',
  invalid: 'Invalid credential', expired: 'Expired', rate_limited: 'Rate limited',
  quota_unavailable: 'Quota unavailable', network_unavailable: 'Network unavailable', unknown: 'Unknown',
}
const reasons: Record<string, string> = {
  catalog_verified: 'The catalog responded. Inference permissions and quota remain unverified.',
  authentication_failed: 'The provider rejected authentication.',
  provider_confirmed_expiry: 'The provider confirmed expiry.',
  provider_rate_limit: 'The provider requested a cooldown.',
  quota_or_billing: 'The provider reported a quota or billing restriction.',
  catalog_verified_quota_unconfirmed: 'The catalog responded. The existing quota restriction remains unconfirmed.',
  permission_denied: 'The provider denied permission.',
  provider_network_failed: 'The provider could not be reached.',
  provider_server_error: 'The provider returned a server error.',
  unexpected_provider_response: 'The provider returned an unexpected response.',
}

async function load(key: string, signal: AbortSignal): Promise<Snapshot> {
  const [providers, records, settings] = await Promise.all([
    ownerRequest<Provider[]>(prefix + '/providers', key, signal),
    ownerRequest<Credential[]>(prefix + '/credentials', key, signal),
    ownerRequest<VaultSettings>(prefix + '/settings', key, signal),
  ])
  return { providers, records, settings }
}

function metadata(form: FormData, enabled: boolean) {
  const scope = (key: string) => String(form.get(key) ?? '').trim() || null
  return {
    alias: String(form.get('alias') ?? '').trim(), account: scope('account'), project: scope('project'),
    quota_group: scope('quota_group'), priority: Number(form.get('priority')), enabled,
  }
}

function MetadataFields({ record }: { record?: Credential }) {
  return <>
    <label>Credential alias<input name="alias" required maxLength={48} defaultValue={record?.alias} /></label>
    <label>Priority<input name="priority" type="number" required min={1} max={100} defaultValue={record?.priority ?? 50} /></label>
    <label>Account scope<input name="account" maxLength={48} defaultValue={record?.account ?? ''} /></label>
    <label>Project scope<input name="project" maxLength={48} defaultValue={record?.project ?? ''} /></label>
    <label>Shared quota group<input name="quota_group" maxLength={48} defaultValue={record?.quota_group ?? ''} /></label>
  </>
}

export function ApiManagerPage() {
  const key = useOwnerKey()
  const [tab, selectTab] = useState<Tab>('API Vault')
  const [provider, selectProvider] = useState('nvidia')
  const [snapshot, setSnapshot] = useState<Snapshot>()
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [revision, refresh] = useState(0)
  const [editor, setEditor] = useState<{ id: string; mode: 'edit' | 'replace' }>()
  const available = snapshot?.providers.find(item => item.id === provider)

  useEffect(() => {
    const controller = new AbortController()
    if (!key) { setSnapshot(undefined); setEditor(undefined); return }
    void load(key, controller.signal).then(data => {
      if (!controller.signal.aborted) setSnapshot(data)
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) setError(vaultMessage(failure))
    })
    return () => controller.abort()
  }, [key, revision])

  async function write(path: string, options: Write, message: string) {
    if (busy || !key) return false
    setBusy(true); setError(''); setNotice('')
    try {
      await ownerRequest(prefix + path, key, undefined, options)
      setNotice(message)
      refresh(value => value + 1)
      return true
    } catch (failure) {
      setError(vaultMessage(failure))
      return false
    } finally { setBusy(false) }
  }

  async function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const data = new FormData(form)
    const secret = form.elements.namedItem('secret') as HTMLInputElement | null
    if (secret) secret.value = ''
    const saved = await write('/credentials', { method: 'POST', body: {
      ...metadata(data, true), provider, secret: data.get('secret') || null, endpoint: data.get('endpoint') || null,
    } }, 'Credential saved.')
    if (saved) form.reset()
  }

  function validate(record: Credential, info: Provider) {
    const prompt = info.validation === 'remote'
      ? 'Send this credential to the provider’s model catalog? Provider request charges and limits may apply.'
      : 'Check the fixed local Ollama model endpoint?'
    if (window.confirm(prompt)) void write('/credentials/' + record.id + '/validate',
      { method: 'POST', body: { confirmed: true } }, 'Validation finished. See the credential status.')
  }

  return <div className="vault-page">
    <header className="page-heading"><h1>API Manager</h1></header>
    <nav className="vault-tabs" aria-label="API Manager sections">
      {tabs.map(item => <button className="memory-button" type="button" key={item} aria-current={item === tab ? 'page' : undefined}
        onClick={() => selectTab(item)}>{item}</button>)}
    </nav>
    {!key ? <section className="panel memory-panel"><h2>Vault locked</h2>
        <Link className="memory-button" to="/memory">Unlock with the owner key</Link></section> : <>
        {tab === 'Gateway' && <GatewayPanel key={key} owner={key} credentials={snapshot?.records ?? []} />}
        {tab === 'Integrations' && <IntegrationsPanel key={key} owner={key} />}
        {error && <p role="alert">{error} <button className="memory-button" type="button"
          onClick={() => { setError(''); refresh(value => value + 1) }}>Retry</button></p>}
        {notice && <p role="status">{notice}</p>}
        {!snapshot && !error && <p role="status">Loading API Vault…</p>}
        {snapshot && tab === 'API Vault' && <>
          <section className="panel memory-panel"><h2>Add API Key</h2>
            <form className="memory-form vault-form" onSubmit={event => void add(event)}>
              <label>Provider<select value={provider} onChange={event => selectProvider(event.target.value)}>
                {snapshot.providers.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select></label>
              <MetadataFields />
              {provider === 'custom' && <label>Custom HTTPS endpoint<input name="endpoint" type="url" maxLength={224} required /></label>}
              {provider !== 'ollama' && <label>API key<input name="secret" type="password" required maxLength={2048}
                autoComplete="new-password" spellCheck={false} /></label>}
              <button className="memory-button memory-primary" disabled={busy}>{provider === 'ollama' ? 'Add local Ollama' : 'Save credential'}</button>
            </form>
          </section>
          <section className="panel memory-panel"><h2>Credentials</h2>
            {!snapshot.records.length && <p>No credentials saved.</p>}
            {snapshot.records.map(record => {
              const info = snapshot.providers.find(item => item.id === record.provider)
              const base = '/credentials/' + record.id
              return <article className="vault-card" key={record.id} aria-label={record.alias}>
                <header><h3>{record.alias}</h3><span>{healthLabels[record.health] ?? 'Unknown'}</span></header>
                <p>{info?.name ?? record.provider} · {record.masked ?? 'Keyless'} · Priority {record.priority}</p>
                {record.reason && <p>{reasons[record.reason] ?? 'Provider status needs review.'}</p>}
                {record.cooldown_utc && <p>Cooldown until <time dateTime={record.cooldown_utc}>{new Date(record.cooldown_utc).toLocaleString()}</time></p>}
                {info?.validation === 'unsupported' && <p>Validation adapter unavailable.</p>}
                <div className="vault-actions">
                  <button className="memory-button" disabled={busy} onClick={() => setEditor({ id: record.id, mode: 'edit' })}>Edit</button>
                  <button className="memory-button" disabled={busy} onClick={() => {
                    if (record.enabled && !window.confirm('Disable this credential?')) return
                    const { alias, account, project, quota_group, priority } = record
                    void write(base, { method: 'PATCH', body: { alias, account, project, quota_group, priority, enabled: !record.enabled } },
                      record.enabled ? 'Credential disabled.' : 'Credential enabled.')
                  }}>{record.enabled ? 'Disable' : 'Enable'}</button>
                  {info && info.validation !== 'unsupported' && <button className="memory-button" disabled={busy || !record.enabled}
                    onClick={() => validate(record, info)}>Validate</button>}
                  {record.masked && <button className="memory-button" disabled={busy} onClick={() => setEditor({ id: record.id, mode: 'replace' })}>Replace</button>}
                  <button className="memory-button" disabled={busy} onClick={() => {
                    if (window.confirm('Permanently delete this credential?')) void write(base, { method: 'DELETE', body: { confirmed: true } }, 'Credential deleted.')
                  }}>Delete</button>
                </div>
                {editor?.id === record.id && <form key={editor.mode} className="memory-form vault-form" onSubmit={async event => {
                  event.preventDefault()
                  const form = event.currentTarget
                  const data = new FormData(form)
                  const input = form.elements.namedItem('secret') as HTMLInputElement | null
                  if (input) input.value = ''
                  if (editor.mode === 'replace' && !window.confirm('Replace the stored key for this credential?')) return
                  const changed = editor.mode === 'edit'
                    ? await write(base, { method: 'PATCH', body: metadata(data, record.enabled) }, 'Credential updated.')
                    : await write(base + '/secret', { method: 'PUT', body: { secret: data.get('secret') } }, 'Credential replaced.')
                  if (changed) setEditor(undefined)
                }}>
                  {editor.mode === 'edit' ? <MetadataFields record={record} /> :
                    <label>Replacement API key<input name="secret" type="password" required maxLength={2048} autoComplete="new-password" /></label>}
                  <div className="vault-actions"><button className="memory-button memory-primary" disabled={busy}>Save changes</button>
                    <button className="memory-button" type="button" onClick={() => setEditor(undefined)}>Cancel</button></div>
                </form>}
              </article>
            })}
          </section>
        </>}
        {tab === 'Activity' && <ActivityCenter key={key} owner={key} />}
        {snapshot && tab === 'Settings' && <section className="panel memory-panel"><h2>Credential preferences</h2>
          <p>Storage uses Windows DPAPI for the current user. Provider validation requires your confirmation.</p>
          <p>Lower priority numbers are considered first. Account, project and shared quota group are set on each credential.</p>
          {snapshot.settings.pending_deletion > 0 && <p role="alert">Windows storage cleanup is pending for {snapshot.settings.pending_deletion} old entries.</p>}
        </section>}
      </>}
  </div>
}
