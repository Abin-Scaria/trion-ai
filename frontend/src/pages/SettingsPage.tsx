import { Link } from 'react-router'
import { useOwnerKey } from '../api/memory'
import { useAssistant } from '../hooks/useAssistant'
import { DesktopSettings } from '../components/DesktopSettings'

export function SettingsPage() {
  const ownerKey = useOwnerKey()
  const { provider } = useAssistant()
  return <div className="settings-page">
    <header className="page-heading"><h1>Settings</h1><p>Local permissions and assistant controls</p></header>
    <DesktopSettings />
    <section className="panel memory-panel" aria-labelledby="settings-voice">
      <h2 id="settings-voice">Voice and Windows actions</h2>
      <p>Microphone access and action authorization are separate opt-ins on the AI Assistant page.</p>
      <Link className="memory-button" to="/assistant#desktop-voice-title">Manage microphone and Windows actions</Link>
    </section>
    <section className="panel memory-panel" aria-labelledby="settings-owner">
      <h2 id="settings-owner">System Memory and privacy</h2>
      <p>{ownerKey ? 'The owner archive is unlocked in this browser session.' : 'The owner archive is locked in this browser session.'}</p>
      <Link className="memory-button" to="/memory">Manage owner access, retention and export</Link>
    </section>
    <section className="panel memory-panel" aria-labelledby="settings-provider">
      <h2 id="settings-provider">Assistant provider</h2>
      <p>{provider ? provider.disclosure : 'Provider status unavailable.'}</p>
      {provider && <p>Web research {provider.research_available ? 'available' : 'disabled'}.</p>}
      <Link className="memory-button" to="/assistant">Open the AI Assistant</Link>
    </section>
  </div>
}
