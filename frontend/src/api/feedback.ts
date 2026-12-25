import { ownerRequest } from './memory'
import type { Scope } from './diagnostics'

const root = '/api/v1/feedback'
export const feedbackRequest = <T>(path: string, key: string, signal?: AbortSignal,
  options?: { method?: string; body: object }) => ownerRequest<T>(root + path, key, signal, options)

export const ratings = {
  helpful: 'Helpful', partially_helpful: 'Partially helpful', not_helpful: 'Not helpful',
  problem_resolved: 'Problem resolved', problem_persists: 'Problem persists', not_attempted: 'Not attempted',
  outcome_uncertain: 'Outcome uncertain', incorrect_explanation: 'Incorrect diagnostic explanation',
}
export type Rating = keyof typeof ratings
export const outcomes = { pending: 'Pending', resolved: 'Resolved', persists: 'Persists', uncertain: 'Uncertain' }
export type ReportedOutcome = keyof typeof outcomes
export type Target = 'response' | 'recommendation'

export interface FeedbackCard {
  id: string; report_id: string; memory_id: string | null; recommendation_id: string | null
  scope: Scope; target: Target; rating: Rating; attempted: boolean | null; outcome: ReportedOutcome
  created_utc: string; updated_utc: string; evaluation_state: string | null
  evidence_utc: string
  recommendation_action?: string | null
}

interface WindowEvidence {
  from_utc: string; to_utc: string; samples: number; expected: number | null
  workload: string | null; continuous: boolean
}

export interface Evaluation {
  before_report_id: string; after_report_id: string; before_window: WindowEvidence | null; after_window: WindowEvidence | null
  state: 'insufficient_evidence' | 'no_clear_change' | 'observed_improvement' | 'observed_deterioration'
  changes: { metric: string; unit: string; before: number | null; after: number | null; delta: number | null
    comparable: boolean; direction: string; note: string | null }[]
  limitations: string[]
}

export interface FeedbackRecord extends FeedbackCard { notes: string; evaluation: Evaluation | null }

export interface Readiness {
  version: string; rows: number; response_rows: number; attempted_rows: number; missing_usefulness_labels: number
  labelled_attempts: number; comparable_labelled_reports: number; chronological_holdout_reports: number
  state: 'insufficient_feedback' | 'review_candidate'; limitations: string[]
}

export interface OutcomeCounts {
  scope: Scope; recommendation_id: string; attempted: number; helpful: number; partially_helpful: number; unhelpful: number
  uncertain: number; not_attempted: number; comparable: number; measured_improvements: number
  owner_resolved: number; owner_persists: number; last_feedback_utc: string
}
