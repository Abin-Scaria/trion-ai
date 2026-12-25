import { ownerRequest } from './memory'

export type VoicePhase = 'disabled' | 'standby' | 'wake_detected' | 'preparing' | 'listening' | 'transcribing'
  | 'review' | 'thinking' | 'calling_tool' | 'speaking' | 'awaiting_confirmation' | 'executing' | 'completed' | 'error'

export interface DesktopTarget {
  id: string
  label: string
  kind: 'application' | 'website' | 'folder' | 'lock' | 'shutdown' | 'restart'
  sensitive: boolean
  available: boolean
}

export interface ActionRecord {
  id: string; target: string; label: string; kind: string
  requested_utc: string; updated_utc: string
  state: 'requested' | 'awaiting_confirmation' | 'authorized' | 'countdown' | 'executing' | 'submitted' | 'cancelled' | 'failed'
  detail: string; confirmation_expires_utc: string | null; submit_utc: string | null
}

export interface SpeechSettings {
  voice: string | null; rate: number; volume: number; speak: boolean; sensitivity: number
}

export interface DesktopStatus {
  phase: VoicePhase; enabled: boolean; mode: 'push_to_talk' | 'hands_free' | null; expires_utc: string | null
  muted: boolean; mic_active: boolean; level: number; wake_available: boolean; wake_phrase: string
  providers: { microphones: number; microphone_names: string[]; voices: {name: string; culture: string}[];
    recognizers: string[]; probe: string }
  settings: SpeechSettings; captured_text: string | null; capture_id: string | null; detail: string; result: string | null
  action: { authorized: boolean; desktop_unlocked: boolean; expires_utc: string | null; history_persistent: boolean;
    targets: DesktopTarget[]; pending: ActionRecord | null; confirmation_challenge: string | null }
}

export const desktopRequest = <T>(path: string, key: string, signal?: AbortSignal, body?: object) =>
  ownerRequest<T>('/api/v1/desktop' + path, key, signal, body ? { body } : undefined)
