export interface DesktopPreferences {
  startupMode: 'disabled' | 'window' | 'tray'
  animation: boolean
  greeting: boolean
  assessment: boolean
  name: string
  delay: number
  shortcut: string
  minimizeToTray: boolean
  muted: boolean
  volume: number
}
export interface StartupAssessment {
  cpu: number | null; ram: number | null; availableBytes: number | null
  freshness: string; findings: string[]; limitations: string[]
}
export interface NativeState {
  version: string; settings: DesktopPreferences
  startup: 'not_registered' | 'registered' | 'different_installation' | 'unavailable'
  shortcutActive: boolean; backend: string; service: string
  boot: { steps: { label: string; state: string; detail: string }[]; complete: boolean
    degraded: boolean; assessment: StartupAssessment | null; greeting: string | null }
}

interface NativeView extends EventTarget { postMessage(message: unknown): void }
const nativeWindow = typeof window === 'undefined' ? undefined :
  window as Window & { chrome?: { webview?: NativeView } }
export const nativeView = nativeWindow?.chrome?.webview

export async function nativeRequest(op: 'get' | 'save' | 'retry' | 'live-orb' | 'live-orb-hide',
  value?: DesktopPreferences | string): Promise<NativeState> {
  const bridge = nativeView
  if (!bridge) throw new Error('Desktop controls are available in the Windows application.')
  const id = crypto.randomUUID()
  return new Promise<NativeState>((resolve, reject) => {
    function cleanup() { clearTimeout(timeout); bridge!.removeEventListener('message', receive) }
    function receive(event: Event) {
      const reply = (event as MessageEvent).data
      if (reply?.id !== id) return
      cleanup()
      if (reply.ok && reply.value) resolve(reply.value as NativeState)
      else reject(new Error(reply.error ?? 'The desktop request failed.'))
    }
    const timeout = window.setTimeout(() => { cleanup(); reject(new Error('The desktop request timed out.')) },
      op === 'save' ? 65_000 : 5_000)
    bridge.addEventListener('message', receive)
    bridge.postMessage({ id, op, ...(value ? { value } : {}) })
  })
}
