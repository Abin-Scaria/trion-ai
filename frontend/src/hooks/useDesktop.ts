import { useEffect, useRef, useState } from 'react'
import { desktopRequest, type ActionRecord, type DesktopStatus } from '../api/desktop'
import { useOwnerKey } from '../api/memory'

export function useDesktop(session: string) {
  const key = useOwnerKey()
  const [status, setStatus] = useState<DesktopStatus>()
  const [history, setHistory] = useState<ActionRecord[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const keyRef = useRef(key)
  keyRef.current = key
  const run = useRef(false)
  const version = useRef(0)
  const path = '/status?session_id=' + encodeURIComponent(session)

  useEffect(() => {
    if (!key) { setStatus(undefined); setHistory([]); setError(''); return }
    const lifetime = new AbortController()
    let timer: number
    let nextHistory = 0
    async function poll() {
      let delay = 5000
      const before = version.current
      try {
        const data = await desktopRequest<DesktopStatus>(path, key, lifetime.signal)
        if (!lifetime.signal.aborted && before === version.current) {
          setStatus(data)
          setError('')
        }
        const active = data.enabled || data.action.authorized || data.action.pending
        delay = active && !document.hidden ? 750 : 5000
        if (data.providers.probe === 'unchecked') delay = 1000
        if (Date.now() >= nextHistory) {
          const records = await desktopRequest<ActionRecord[]>('/history', key, lifetime.signal)
          if (!lifetime.signal.aborted && before === version.current) setHistory(records)
          nextHistory = Date.now() + (active ? 3500 : 20_000)
        }
      } catch (failure) {
        if (!lifetime.signal.aborted && before === version.current) {
          setStatus(undefined)
          setError(failure instanceof Error ? failure.message : 'Desktop status unavailable.')
        }
      }
      if (!lifetime.signal.aborted) timer = window.setTimeout(poll, delay)
    }
    void poll()
    return () => { lifetime.abort(); window.clearTimeout(timer) }
  }, [key, path])

  async function post(route: string, fields: object = {}) {
    if (!key || run.current) return
    run.current = true
    version.current++
    setBusy(true)
    setError('')
    try {
      await desktopRequest(route, key, undefined, { session_id: session, ...fields })
      const [data, records] = await Promise.all([
        desktopRequest<DesktopStatus>(path, key), desktopRequest<ActionRecord[]>('/history', key),
      ])
      if (keyRef.current === key) { setStatus(data); setHistory(records) }
    } catch (failure) {
      if (keyRef.current === key) setError(failure instanceof Error ? failure.message : 'Desktop request failed.')
    } finally { run.current = false; setBusy(false) }
  }

  return { key, status: key ? status : undefined, history: key ? history : [], error, busy, post }
}
