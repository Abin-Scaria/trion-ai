import { RefreshCw } from 'lucide-react'
import { useState } from 'react'
import { SaveMemory } from './SaveMemory'
import {
  diagnosticScopes, diagnosticsRoot, type DiagnosticFinding, type DiagnosticObservation, type DiagnosticReport, type Scope,
} from '../api/diagnostics'
import { useReading } from '../hooks/useIntelligence'
import { AnalysisState, duration, formatNumber } from './IntelligenceSections'
import { bytes, percent, rate, timestamp } from './format'
import { Status } from './Status'

const metrics: Record<string, string> = {
  cpu: 'Host CPU', memory: 'Host RAM', memory_used: 'RAM used', storage_free: 'System volume available',
  storage_used: 'System volume used', network_rx: 'Host download', network_tx: 'Host upload',
  memory_used_increase: 'RAM usage increase', storage_used_increase: 'Volume usage increase', sample_age: 'Sample age',
  collector_duration_p95: 'Collection duration P95', collector_duration_median: 'Median collection duration',
  collector_scan_median: 'Median process scan duration', collector_interval_median: 'Median sample interval',
  process_cpu: 'Process CPU', process_rss: 'Process resident memory',
}
const assessmentText = {
  conditions_observed: 'Conditions observed',
  insufficient_evidence: 'Insufficient evidence',
  no_supported_pressure: 'No supported resource pressure observed',
}
const strengthText = { supported: 'Supported co-occurrence', limited: 'Limited evidence', insufficient_evidence: 'Insufficient evidence' }
const comparison = { at_least: '≥', at_most: '≤', greater_than: '>' }
const modelNames: Record<string, string> = {
  statistical: 'Median/MAD', isolation: 'Isolation Forest', cpu: 'CPU forecast', ram: 'RAM forecast', storage: 'Storage forecast',
}

function measurement(value: number | null, unit: DiagnosticObservation['unit']) {
  if (value === null) return 'Unavailable'
  if (unit === 'bytes') return bytes(value, value >= 2 ** 30 ? 'GiB' : 'MiB')
  if (unit === 'bytes_per_second') return rate(value)
  if (unit === 'percent') return percent(value)
  if (unit === 'percent_one_core') return percent(value) + ' of one logical core'
  if (unit === 'milliseconds') return formatNumber(value) + ' ms'
  return value < 0 ? formatNumber(value) + ' s' : duration(value)
}

function Time({ value }: { value: string | null }) {
  return value ? <time dateTime={value}>{timestamp(value)}</time> : <>Unavailable</>
}

function FindingDetails({ finding, report }: { finding: DiagnosticFinding; report: DiagnosticReport }) {
  const { observation, threshold, history } = finding
  const factors = report.contributors.filter(item => item.finding_id === finding.id)
  const sources = report.evidence.filter(item => finding.evidence_ids.includes(item.id)
    || factors.some(factor => factor.evidence_ids.includes(item.id)))
  return <details className="diagnostic-detail">
    <summary>{finding.title} <Status tone={finding.status === 'observed' ? 'warn' : 'neutral'}>
      {finding.status === 'observed' ? 'Observed' : 'Unassessed'}
    </Status></summary>
    <p><strong>{metrics[observation.metric] ?? observation.metric}</strong> · {measurement(observation.value, observation.unit)}
      {' · '}<Time value={observation.observed_utc} /> · {observation.freshness} · quality {observation.quality}</p>
    {threshold && <p>Threshold {comparison[threshold.operator]} {measurement(threshold.value, threshold.unit)}. {threshold.description}</p>}
    {history && <p>{history.valid_samples} valid / {history.expected_samples} expected samples from{' '}
      <Time value={history.start_utc} /> to <Time value={history.end_utc} />. {history.detail}</p>}
    {observation.flags.length > 0 && <p>Measurement flags · {observation.flags.join(', ')}</p>}
    {finding.limitations.map(item => <p key={item}>{item}</p>)}
    <p><strong>Supporting evidence</strong></p>
    <ul>{sources.map(item => <li key={item.id}>
      {item.available ? <a href={item.endpoint}>{item.label}</a> : <>{item.label} · unavailable</>}
      {item.end_utc && <> · <Time value={item.end_utc} /></>}
    </li>)}</ul>
    {factors.map(factor => <div key={factor.explanation}>
      <p><strong>Possible contributor · {strengthText[factor.strength]}</strong></p>
      <p>{factor.explanation}</p>
      {factor.processes.length > 0 && <ul>{factor.processes.map(process => <li key={process.pid}>
        {process.executable ?? 'Unnamed process'} (PID {process.pid}) · {measurement(process.cpu_pct_one_core, 'percent_one_core')}
        {' CPU · '}{measurement(process.rss_bytes, 'bytes')} resident memory
      </li>)}</ul>}
      {factor.contradictions.map(item => <p key={item}>Counterevidence · {item}</p>)}
      {factor.alternatives.map(item => <p key={item}>Alternative · {item}</p>)}
      {factor.missing_information.map(item => <p key={item}>Missing · {item}</p>)}
    </div>)}
  </details>
}

function Report({ report }: { report: DiagnosticReport }) {
  return <div className="panel analysis-panel">
    <SaveMemory key={report.id} reportId={report.id} scope={report.scope} />
    <p><Status tone={report.assessment === 'no_supported_pressure' ? 'neutral' : 'warn'}>{assessmentText[report.assessment]}</Status></p>
    <p className="analysis-note">Evidence captured <Time value={report.created_utc} />.</p>
    <h3>Current observations</h3>
    <dl className="diagnostic-observations">
      {report.observations.map(item => <div key={item.metric}>
        <dt>{metrics[item.metric] ?? item.metric}</dt>
        <dd>{measurement(item.value, item.unit)}</dd>
        <dd className="analysis-note">{item.freshness} · {item.quality} · <Time value={item.observed_utc} /></dd>
      </div>)}
    </dl>
    <h3>Diagnostic findings</h3>
    {report.findings.length ? report.findings.map(finding => <FindingDetails finding={finding} report={report} key={finding.id} />)
      : <p className="reading-state empty" role="status">No findings for this scope in the captured evidence.</p>}
    <h3>Manual recommendations</h3>
    {report.recommendations.length ? <ul className="diagnostic-recommendations">{report.recommendations.map(item => <li key={item.finding_id}>
      <strong>{item.action}</strong>
      <p>{item.reason} {item.expected_benefit} {item.limitation}</p>
    </li>)}</ul> : <p className="analysis-note">No recommendations supported by the captured evidence.</p>}
    <details className="diagnostic-detail">
      <summary>Evidence limitations and model readiness</summary>
      {[...report.missing_evidence, ...report.limitations].map(item => <p key={item}>{item}</p>)}
      <p><strong>Research context</strong> · Operational anomaly scoring, predictions, and alerts are disabled.</p>
      <ul>{report.model_readiness.models.map(model => <li key={model.key}>
        {modelNames[model.key] ?? model.key} · {model.formally_ready ? 'Formal evaluation ready' :
          model.preliminary_evaluation ? 'Preliminary evaluation' : model.candidate_version ? 'Candidate available' : 'Candidate unavailable'}
        {model.blockers.length > 0 && <ul>{model.blockers.map(item => <li key={item}>{item}</li>)}</ul>}
      </li>)}</ul>
    </details>
  </div>
}

export function DiagnosticsSection() {
  const [scope, setScope] = useState<Scope>('general')
  const [refresh, setRefresh] = useState(0)
  const path = scope === 'general' ? '/summary' : '/resources/' + scope
  const reading = useReading<DiagnosticReport>(diagnosticsRoot + path, refresh)
  return <section className="section" aria-labelledby="diagnostics-heading">
    <div className="section-heading">
      <h2 id="diagnostics-heading">Diagnostics</h2>
      <div className="analysis-actions">
        <label className="diagnostic-scope">Diagnostic scope
          <select value={scope} onChange={event => setScope(event.target.value as Scope)}>
            {Object.entries(diagnosticScopes).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </label>
        <button type="button" className="analysis-refresh" onClick={() => setRefresh(current => current + 1)}
          disabled={reading.kind === 'loading'}><RefreshCw size={14} aria-hidden="true" /> Refresh diagnostics</button>
      </div>
    </div>
    <AnalysisState reading={reading} subject="diagnostics" />
    {reading.kind === 'ready' && <Report report={reading.data} />}
  </section>
}
