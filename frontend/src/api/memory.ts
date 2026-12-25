import { useSyncExternalStore } from 'react'
import type { DiagnosticFinding, DiagnosticObservation, Scope } from './diagnostics'
import { nativeView } from './native'

const ownerSlot = 'trion-memory-owner'
const change = 'trion-memory-access'
export const memoryUpdate = 'trion-memory-record-change'
export const memoryRoot = '/api/v1/memory'
let nativeOwnerKey = ''
export const ownerKey = () => nativeView ? nativeOwnerKey : sessionStorage.getItem(ownerSlot) ?? ''

export function setOwnerKey(key: string) {
  if (nativeView) nativeOwnerKey = key
  else if (key) sessionStorage.setItem(ownerSlot, key)
  else sessionStorage.removeItem(ownerSlot)
  window.dispatchEvent(new Event(change))
}

function subscribe(callback: () => void) {
  window.addEventListener(change, callback)
  return () => window.removeEventListener(change, callback)
}

export function useOwnerKey() { return useSyncExternalStore(subscribe, ownerKey) }

export async function lockOwner() {
  const key = ownerKey()
  const session = sessionStorage.getItem('trion-assistant-session')
  if (key && session) {
    try {
      await ownerRequest('/api/v1/desktop/lock-session', key, undefined, { body: { session_id: session } })
    } catch (failure) {
      if (!(failure instanceof MemoryError && (failure.status === 403 || failure.status === 404))) throw failure
    }
  }
  setOwnerKey('')
}

export async function memoryRequest<T>(path: string, key: string, signal?: AbortSignal, options?: { method?: string; body: object }) {
  return ownerRequest<T>(memoryRoot + path, key, signal, options)
}

export async function ownerRequest<T>(path: string, key: string, signal?: AbortSignal, options?: { method?: string; body: object }) {
  const res = await fetch(path, {
    method: options?.method ?? (options ? 'POST' : 'GET'),
    body: options ? JSON.stringify(options.body) : undefined,
    headers: { 'X-TRION-Memory-Key': key, ...(options ? { 'content-type': 'application/json' } : {}) },
    signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(8000)]) : AbortSignal.timeout(8000),
    cache: 'no-store',
  })
  if (!res.ok) {
    const error = await res.json().catch(() => null)
    throw new MemoryError(error?.detail?.message ?? error?.error?.message ?? 'System Memory could not be reached.', res.status)
  }
  if (options && (path.startsWith(memoryRoot) || path.startsWith('/api/v1/feedback'))
      && !path.endsWith('/export') && !path.endsWith('/follow-up')) {
    // Share only an invalidation signal. Record data and the unlock key stay in this tab's requests.
    localStorage.setItem(memoryUpdate, crypto.randomUUID())
  }
  return await res.json() as T
}

export class MemoryError extends Error {
  constructor(message: string, public status: number) { super(message) }
}
export const statuses = { open: 'Open', under_review: 'Under review', resolved: 'Resolved', unresolved: 'Unresolved' }
export type IncidentStatus = keyof typeof statuses
export type Detail = 'standard' | 'concise' | 'detailed'
export interface MemorySettings { retention_days: number; response_detail: Detail }
export interface MemorySummary {
  total: number; diagnostics: number; incidents: number; open_incidents: number; resolved_incidents: number
  payload_bytes: number; record_limit: number; settings: MemorySettings; search_mode: 'fts5' | 'keyword'
}
export interface MemoryCard {
  id: string; kind: 'diagnostic' | 'incident'; category: Scope; title: string; status: IncidentStatus | null
  created_utc: string; updated_utc: string; expires_utc: string; captured_utc: string; relevance: string[]
  has_improved_outcome: boolean
}
export interface Snapshot {
  source_report_id: string; captured_utc: string; scope: Scope; assessment: string
  observed: DiagnosticObservation[]; findings: DiagnosticFinding[]
  inferred: { finding_id: string; explanation: string; strength: string; alternatives: string[];
    contradictions: string[]; missing_information: string[] }[]
  evidence: { id: string; label: string; end_utc: string | null }[]
  recommendations: { finding_id: string; action: string; reason: string; limitation: string }[]
  limitations: string[]
  readiness: { key: string; candidate_version: string | null; formally_ready: boolean; operational_active: boolean }[]
}
export const outcomeStatuses = { pending: 'Pending', improved: 'Improved', unchanged: 'Unchanged', worsened: 'Worsened', unknown: 'Unknown' }
export type OutcomeStatus = keyof typeof outcomeStatuses
export interface MemoryRecord extends MemoryCard {
  notes: string; snapshot: Snapshot; outcomes: { recommendation_id: string; attempted: boolean; status: OutcomeStatus
    notes: string; recorded_utc: string; updated_utc: string; after: Snapshot | null }[]
  evidence_availability: { evidence_id: string; state: string }[]
}
export interface HistoricalMatch {
  id: string; title: string; category: Scope; status: IncidentStatus | null; captured_utc: string
  relevance: string[]; owner_outcomes: string[]
  comparisons: { metric: string; historical: DiagnosticObservation; current: DiagnosticObservation; delta: number }[]
}
