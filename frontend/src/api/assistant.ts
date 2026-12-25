import type { Scope } from './diagnostics'
import { ownerKey, type Detail, type HistoricalMatch } from './memory'
import type { Evaluation, FeedbackCard, Rating } from './feedback'

export type ActivityState = 'standby' | 'processing' | 'calling_tool' | 'analyzing' | 'completed'
  | 'error' | 'provider_unavailable' | 'cancelled'

export interface ActivityEvent {
  state: ActivityState; at_utc: string; detail: string; tool: string | null
  outcome: 'running' | 'completed' | 'failed' | null; duration_ms: number | null
}
export interface Claim { text: string; evidence_ids: string[] }
export interface AssistantReply {
  provider: 'local' | 'gemini'; summary: string
  observations: Claim[]; contributors: Claim[]; recommendations: Claim[]; missing: Claim[]; model_limits: Claim[]
  evidence: { id: string; label: string; endpoint: string; captured_utc: string | null; available: boolean }[]
  historical?: HistoricalMatch[]
  save_report_id?: string | null
  save_scope?: Scope | null
  detail?: Detail
  feedback_history?: FeedbackCard[]
  feedback_proposal?: Rating | null
  feedback_evaluation?: Evaluation | null
  recommendations_adapted?: boolean
}
export interface Turn {
  request_id: string; user_message: string; requested_utc: string; events: ActivityEvent[]
  reply: AssistantReply | null; error: string | null
}
export interface Conversation {
  session_id: string; active_request: string | null; turns: Turn[]
}
export interface ProviderStatus {
  gemini: 'disabled' | 'missing_credentials' | 'missing_dependencies' | 'configured' | 'unavailable'
  model: string | null; local_available: true; research_available: false; disclosure: string
}

export const assistantRoot = '/api/v1/assistant'
export const sessionPath = (id: string) => assistantRoot + '/sessions/' + id

export async function assistantRequest<T>(path: string, signal: AbortSignal, body?: object): Promise<T> {
  const key = path.startsWith(assistantRoot + '/sessions/') ? ownerKey() : ''
  const response = await fetch(path, {
    method: body ? 'POST' : 'GET',
    headers: { ...(body ? { 'content-type': 'application/json' } : {}), ...(key ? { 'X-TRION-Memory-Key': key } : {}) },
    body: body ? JSON.stringify(body) : undefined, signal, cache: 'no-store',
  })
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new Error(data?.detail?.message ?? 'The local assistant could not be reached.')
  }
  return await response.json() as T
}
