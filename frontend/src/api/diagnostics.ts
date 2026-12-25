import type { ReadinessState, Reference } from './integration'

export const diagnosticsRoot = '/api/v1/diagnostics'

export const diagnosticScopes = {
  general: 'General', cpu: 'CPU', memory: 'Memory', storage: 'Storage', network: 'Network',
  processes: 'Processes', telemetry: 'Telemetry', collector: 'Collector',
}

export type Scope = keyof typeof diagnosticScopes
type Unit = 'percent' | 'bytes' | 'bytes_per_second' | 'seconds' | 'milliseconds' | 'percent_one_core'
type Freshness = 'current' | 'stale' | 'unavailable'
type Quality = 'valid' | 'partial' | 'insufficient' | 'unavailable'

export interface DiagnosticObservation {
  metric: string; value: number | null; unit: Unit; observed_utc: string | null
  freshness: Freshness; quality: Quality; flags: string[]
}

interface DiagnosticEvidence {
  id: string; label: string; endpoint: string; start_utc: string | null; end_utc: string | null; available: boolean
}

export interface DiagnosticFinding {
  id: string; category: Exclude<Scope, 'general'>; status: 'observed' | 'insufficient_evidence'
  title: string; observation: DiagnosticObservation
  threshold: { operator: 'at_least' | 'at_most' | 'greater_than'; value: number; unit: Unit; description: string } | null
  history: { start_utc: string; end_utc: string; valid_samples: number; expected_samples: number
    median: number | null; maximum: number | null; detail: string } | null
  evidence_ids: string[]; limitations: string[]
}

interface ProcessReading {
  pid: number; executable: string | null; cpu_pct_one_core: number | null; rss_bytes: number | null
}

export interface DiagnosticReport {
  id: string; created_utc: string; scope: Scope
  assessment: 'conditions_observed' | 'insufficient_evidence' | 'no_supported_pressure'
  observations: DiagnosticObservation[]; findings: DiagnosticFinding[]; evidence: DiagnosticEvidence[]
  contributors: {
    finding_id: string; explanation: string; evidence_ids: string[]
    strength: 'limited' | 'supported' | 'insufficient_evidence'
    contradictions: string[]; alternatives: string[]; missing_information: string[]; processes: ProcessReading[]
  }[]
  recommendations: {
    finding_id: string; action: string; reason: string; expected_benefit: string; limitation: string
    manual_action_required: true
  }[]
  processes: {
    observation_utc: string | null; freshness: Freshness; quality: Quality; flags: string[]
    processes: ProcessReading[]; limitation: string
  }
  model_readiness: ReadinessState
  research_sources: Record<string, Reference>
  missing_evidence: string[]; limitations: string[]
}
