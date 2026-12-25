import { useEffect, useRef, useState } from 'react'
import { assistantRequest, assistantRoot, sessionPath, type Conversation, type ProviderStatus } from '../api/assistant'
import { memoryUpdate, useOwnerKey } from '../api/memory'

function sessionId() {
  const key = 'trion-assistant-session'
  const stored = sessionStorage.getItem(key)
  if (stored && /^[0-9a-f-]{36}$/.test(stored)) return stored
  const id = crypto.randomUUID()
  sessionStorage.setItem(key, id)
  return id
}

export function useAssistant() {
  const [id] = useState(sessionId)
  const memoryKey = useOwnerKey()
  const [conversation, setConversation] = useState<Conversation>()
  const [provider, setProvider] = useState<ProviderStatus>()
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const inFlight = useRef(false)
  const lifetime = useRef<AbortController | null>(null)
  const revision = useRef(0)
  const path = sessionPath(id)
  const active = conversation?.active_request
  const activeRef = useRef(active)
  activeRef.current = active

  useEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(5000)])
    const current = revision.current
    void assistantRequest<Conversation>(path, signal).then(result => {
      if (!controller.signal.aborted && current === revision.current) setConversation(result)
    }).catch(() => { if (!controller.signal.aborted) setError('Assistant connection unavailable. Retry with a message.') })
    void assistantRequest<ProviderStatus>(assistantRoot + '/config', signal)
      .then(result => { if (!controller.signal.aborted) setProvider(result) }).catch(() => {})
    function revalidate() {
      const current = revision.current
      if (document.hidden || activeRef.current || inFlight.current) return
      void assistantRequest<Conversation>(path, AbortSignal.any([controller.signal, AbortSignal.timeout(5000)]))
        .then(result => { if (!controller.signal.aborted && current === revision.current) setConversation(result) }).catch(() => {})
    }
    document.addEventListener('visibilitychange', revalidate)
    const onStorage = (event: StorageEvent) => { if (event.key === memoryUpdate) revalidate() }
    window.addEventListener('storage', onStorage)
    return () => {
      controller.abort()
      document.removeEventListener('visibilitychange', revalidate)
      window.removeEventListener('storage', onStorage)
    }
  }, [path, memoryKey])

  useEffect(() => {
    if (!active) return
    const controller = new AbortController()
    let timer: number
    async function poll() {
      const current = revision.current
      try {
        const snapshot = await assistantRequest<Conversation>(path,
          AbortSignal.any([controller.signal, AbortSignal.timeout(4000)]))
        if (controller.signal.aborted) return
        if (current === revision.current) {
          setConversation(snapshot)
          setError('')
        }
        if (!snapshot.active_request && current === revision.current) {
          const page = lifetime.current
          if (page) {
            void assistantRequest<ProviderStatus>(assistantRoot + '/config',
              AbortSignal.any([page.signal, AbortSignal.timeout(4000)]))
              .then(result => { if (!page.signal.aborted) setProvider(result) }).catch(() => {})
          }
          return
        }
      } catch {
        if (controller.signal.aborted) return
        setError('Activity feed disconnected. Reconnecting to the local assistant.')
      }
      timer = window.setTimeout(poll, document.hidden ? 1200 : 350)
    }
    timer = window.setTimeout(poll, 150)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [active, path])

  async function change(action: string, body: object) {
    const controller = lifetime.current
    if (!controller || controller.signal.aborted || inFlight.current) return false
    inFlight.current = true
    const current = ++revision.current
    setPending(true)
    setError('')
    try {
      const result = await assistantRequest<Conversation>(path + '/' + action,
        AbortSignal.any([controller.signal, AbortSignal.timeout(6000)]), body)
      if (!controller.signal.aborted && current === revision.current) setConversation(result)
      return true
    } catch (failure) {
      if (!controller.signal.aborted) {
        setError(failure instanceof Error ? failure.message : 'The assistant request failed.')
        // Recover the same session if a response was lost after the backend accepted the request.
        try {
          const recovered = await assistantRequest<Conversation>(path,
            AbortSignal.any([controller.signal, AbortSignal.timeout(3500)]))
          if (!controller.signal.aborted && current === revision.current) {
            setConversation(recovered)
            if (action === 'messages' && 'request_id' in body && recovered.turns.some(turn => turn.request_id === body.request_id)) {
              setError('')
              return true
            }
          }
        } catch { /* Keep the connection error visible. */ }
      }
      return false
    } finally {
      inFlight.current = false
      if (!controller.signal.aborted) setPending(false)
    }
  }

  return {
    sessionId: id, conversation, provider, error, pending, active,
    send: (message: string, allowGemini: boolean) => change('messages', {
      request_id: crypto.randomUUID(), message, allow_gemini: allowGemini,
    }),
    cancel: () => activeRef.current && change('cancel', { request_id: activeRef.current }),
    clear: () => change('clear', {}),
  }
}
