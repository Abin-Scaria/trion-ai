import { useEffect, useState, type FormEvent } from 'react'
import { nativeRequest, nativeView, type DesktopPreferences } from '../api/native'
import { useNativeState } from './NativeExperience'

export function DesktopSettings() {
  const current = useNativeState()
  const [preferences, set] = useState<DesktopPreferences>()
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const persisted = current ? JSON.stringify(current.settings) : ''
  useEffect(() => {
    if (persisted) set(JSON.parse(persisted) as DesktopPreferences)
  }, [persisted])
  function change<K extends keyof DesktopPreferences>(key: K, value: DesktopPreferences[K]) {
    set(previous => previous && { ...previous, [key]: value })
    setNotice('')
  }
  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!preferences || busy) return
    setBusy(true); setNotice(''); setError('')
    try {
      const result = await nativeRequest('save', preferences)
      set(result.settings)
      setNotice('Desktop preferences saved.')
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Unable to save desktop preferences.')
    } finally { setBusy(false) }
  }
  return <section className="panel memory-panel" aria-labelledby="settings-native">
    <h2 id="settings-native">Desktop Experience</h2>
    {!nativeView ? <p>Windows startup, shortcut, tray and greeting controls are available when TRION runs in its native window.</p> :
      !preferences || !current ? <p role="status">Reading local desktop preferences…</p> : <>
        <p>Desktop {current.version} · Backend {current.backend} · Service {current.service}</p>
        <p>Windows Startup shortcut {current.startup.replaceAll('_', ' ')}. Windows may still disable startup in its own settings.</p>
        <p>Global shortcut {current.shortcutActive ? 'registered' : 'inactive'}.</p>
        {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
        <form className="memory-form native-preferences" onSubmit={event => void submit(event)}>
          <label>After Windows sign-in<select value={preferences.startupMode} onChange={e =>
            change('startupMode', e.target.value as DesktopPreferences['startupMode'])}>
            <option value="disabled">Disabled</option><option value="window">Open the AI Core window</option>
            <option value="tray">Start minimized to the system tray</option>
          </select></label>
          <label>Startup delay in seconds<input type="number" min={0} max={120} required value={preferences.delay}
            onChange={e => change('delay', Number(e.target.value))} /></label>
          <label>Preferred name<input maxLength={40} value={preferences.name} onChange={e => change('name', e.target.value)} /></label>
          <label>Global shortcut<input maxLength={26} value={preferences.shortcut} placeholder="Ctrl+Alt+T"
            aria-describedby="shortcut-help" onChange={e => change('shortcut', e.target.value)} /></label>
          <p id="shortcut-help">Use Ctrl, Alt or Shift with a letter, number or F1–F11. Leave blank to disable it.</p>
          <label>Greeting volume<input type="number" min={0} max={100} required value={preferences.volume}
            onChange={e => change('volume', Number(e.target.value))} /></label>
          {([['animation', 'Show startup animation'], ['greeting', 'Enable spoken greeting'],
            ['assessment', 'Show startup diagnostic assessment'], ['minimizeToTray', 'Minimize or close to the tray'],
            ['muted', 'Mute spoken responses']] as const).map(([name, label]) =>
            <label key={name} className="memory-check"><input type="checkbox" checked={preferences[name]}
                onChange={e => change(name, e.target.checked)} />{label}</label>)}
          <button type="submit" className="memory-button memory-primary" disabled={busy}>Apply desktop settings</button>
        </form>
      </>}
  </section>
}
