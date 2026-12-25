import { useEffect, useRef, useState, type FormEvent } from 'react'
import {
  baselinePath, buildCandidate, type BaselineArtifact, type BaselineComparison, type BaselineSummary,
} from '../api/baselines'
import { useReading } from '../hooks/useIntelligence'
import { percent, timestamp } from './format'
import { AnalysisState, duration, formatNumber } from './IntelligenceSections'
import { Status } from './Status'

const names: Record<string, string> = {
  cpu_pct: 'CPU utilization',
  ram_pct: 'RAM utilization',
  disk_pct: 'System storage utilization',
  network_rx_bytes_per_sec: 'Network download',
  network_tx_bytes_per_sec: 'Network upload',
}
const rollingNames: Record<string, string> = { median: '60 s median', mad: '60 s MAD' }

function featureName(feature: string) {
  if (names[feature]) return names[feature]
  for (const [base, name] of Object.entries(names)) {
    if (feature.startsWith(base + '_') && feature.endsWith('_60s')) {
      const stat = feature.slice(base.length + 1, -4)
      if (rollingNames[stat]) return name + ' · ' + rollingNames[stat]
    }
  }
  return feature
}

function measurement(value: number | null, unit?: string) {
  if (value === null) return 'Unavailable'
  if (unit === 'B/s') return formatNumber(value / 1024) + ' KiB/s'
  return formatNumber(value) + (unit === '%' ? '%' : '')
}

function contextLabel(context: string) {
  return context[0].toUpperCase() + context.slice(1).replaceAll('_', ' ')
}

function CandidateDetails({ candidate }: { candidate: BaselineArtifact }) {
  const general = candidate.profiles.find(profile => profile.context === 'general')
  return <div className="panel analysis-panel">
    <dl className="analysis-facts">
      <div><dt>Version</dt><dd>{candidate.version}</dd></div>
      <div><dt>Created</dt><dd>{timestamp(candidate.created_at_utc)}</dd></div>
      {general && <div><dt>Training period</dt><dd>{timestamp(general.train_start_utc)} → {timestamp(general.train_end_utc)}</dd></div>}
      <div><dt>Overall / documented-session coverage</dt><dd>{percent(candidate.dataset.coverage_pct)} / {percent(candidate.session_coverage.coverage_pct)}</dd></div>
      <div><dt>Offline deviation threshold</dt><dd>|z| ≥ {candidate.configuration.threshold}</dd></div>
      {candidate.splits.map(split => <div key={split.split}>
        <dt>{contextLabel(split.split)}</dt><dd>{formatNumber(split.complete_rows)} complete / {formatNumber(split.rows)} rows</dd>
      </div>)}
    </dl>
    <p className="analysis-note">{general?.features.length ?? 0} features selected. {candidate.profiles.length
      ? 'Available profiles: ' + candidate.profiles.map(item => contextLabel(item.context) + ' (' + formatNumber(item.training_rows) + ' rows)').join(', ')
      : 'No profile met the minimum training requirements.'}</p>
    {candidate.blockers.length > 0 && <ul className="baseline-blockers">
      {candidate.blockers.map(reason => <li key={reason}>{reason}</li>)}
    </ul>}
    {candidate.profiles.map(profile => <details className="analysis-features" key={profile.context}>
      <summary>{contextLabel(profile.context)} training statistics</summary>
      <div className="table-scroll" role="region" tabIndex={0} aria-label={contextLabel(profile.context) + ' training statistics'}>
        <table>
          <thead><tr><th scope="col">Feature</th><th scope="col">Observations</th><th scope="col">Median</th>
            <th scope="col">MAD</th><th scope="col">IQR</th><th scope="col">P05–P95</th></tr></thead>
          <tbody>{profile.features.map(feature => <tr key={feature.feature}>
            <th scope="row">{featureName(feature.feature)}</th><td>{formatNumber(feature.count)}</td>
            <td>{measurement(feature.median, feature.unit)}</td><td>{measurement(feature.mad, feature.unit)}</td>
            <td>{measurement(feature.iqr, feature.unit)}</td>
            <td>{measurement(feature.p05, feature.unit)} – {measurement(feature.p95, feature.unit)}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </details>)}
    <details className="analysis-features">
      <summary>Feature selection decisions ({candidate.decisions.length})</summary>
      <div className="table-scroll" role="region" tabIndex={0} aria-label="Baseline feature selection decisions">
        <table>
          <thead><tr><th scope="col">Feature</th><th scope="col">Decision</th><th scope="col">Training evidence</th></tr></thead>
          <tbody>{candidate.decisions.map(item => <tr key={item.feature}>
            <th scope="row">{featureName(item.feature)}</th><td>{item.selected ? 'Selected' : 'Excluded'}</td>
            <td>{item.reason}{item.correlated_with && ' ' + featureName(item.correlated_with) +
              ' (r = ' + measurement(item.correlation) + ')'}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </details>
  </div>
}

function HeldOutResults({ candidate }: { candidate: BaselineArtifact }) {
  if (candidate.evaluations.length === 0) return null
  return <div className="panel analysis-panel baseline-panel">
    <h3>Offline held-out evaluation</h3>
    <p className="analysis-note">Threshold crossings describe these held-out measurements. Scores express statistical distance from the training median.</p>
    {candidate.evaluations.map(evaluation => <div key={evaluation.context} className="analysis-features">
      <h4>{contextLabel(evaluation.context)} profile</h4>
      <dl className="analysis-facts">
        {[evaluation.validation, evaluation.test].map(partition => <div key={partition.split}>
          <dt>{contextLabel(partition.split)}</dt><dd>{partition.scored_rows} scored rows · {duration(partition.supported_seconds)}
            {partition.sufficient ? ' · ' + partition.threshold_crossings + ' crossings (' + percent(partition.crossing_pct) + ')' : ' · Insufficient held-out data'}
            {partition.row_max_abs_score && ' · median/P95 max |z| ' +
              formatNumber(partition.row_max_abs_score.median) + ' / ' + formatNumber(partition.row_max_abs_score.p95)}
          </dd>
        </div>)}
      </dl>
      {[evaluation.validation, evaluation.test].map(partition => {
        const example = partition.example
        if (!example) return null
        const item = example.deviation
        return <p key={partition.split} className="analysis-note">
          {contextLabel(partition.split)} example at {timestamp(example.timestamp_utc)} · {featureName(item.feature)}
          {' · observed ' + measurement(item.observed, item.unit) + ' · median ' + measurement(item.median, item.unit)}
          {' · z ' + measurement(item.score) + ' · ' + item.explanation}
        </p>
      })}
    </div>)}
  </div>
}

function Comparisons({ comparison }: { comparison: BaselineComparison }) {
  return <div className="panel analysis-panel baseline-panel">
    <h3>Latest feature readings against the candidate</h3>
    <p className="analysis-note">{comparison.explanation}</p>
    {comparison.observation_utc && <p className="analysis-note">{timestamp(comparison.observation_utc)}
      {comparison.workload && ' · workload ' + contextLabel(comparison.workload)}
      {comparison.profile && ' · ' + contextLabel(comparison.profile) + ' profile'}
      {comparison.profile_source === 'general' && comparison.owner_labelled && ' · general profile fallback'}
    </p>}
    {comparison.comparisons.length > 0 && <div className="table-scroll" role="region" tabIndex={0} aria-label="Latest candidate comparisons">
      <table>
        <thead><tr><th scope="col">Feature</th><th scope="col">Observed</th><th scope="col">Median</th>
          <th scope="col">Training P05–P95</th><th scope="col">Robust scale</th></tr></thead>
        <tbody>{comparison.comparisons.map(item => <tr key={item.feature}>
          <th scope="row">{featureName(item.feature)}</th><td>{measurement(item.observed, item.unit)}</td>
          <td>{measurement(item.median, item.unit)}</td>
          <td>{measurement(item.p05, item.unit)} – {measurement(item.p95, item.unit)}</td>
          <td>{measurement(item.variability, item.unit)} · {item.variability_method.toUpperCase()}</td>
        </tr>)}</tbody>
      </table>
    </div>}
  </div>
}

export function BaselineSection({ refresh }: { refresh: number }) {
  const [revision, setRevision] = useState(0)
  const summary = useReading<BaselineSummary>(baselinePath, refresh + revision)
  const comparison = useReading<BaselineComparison>(baselinePath + '/deviations', refresh + revision)
  const [days, setDays] = useState(2)
  const [threshold, setThreshold] = useState('3.5')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const request = useRef<AbortController | null>(null)
  const candidate = summary.kind === 'ready' ? summary.data.candidate : null

  useEffect(() => () => request.current?.abort(), [])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (summary.kind !== 'ready' || request.current) return
    const controller = new AbortController()
    request.current = controller
    setPending(true)
    setError('')
    try {
      await buildCandidate(days, Number(threshold), AbortSignal.any([controller.signal, AbortSignal.timeout(120_000)]))
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : 'Baseline build failed.')
    } finally {
      request.current = null
      if (!controller.signal.aborted) {
        setPending(false)
        setRevision(value => value + 1)
      }
    }
  }

  return <section className="section" aria-labelledby="personalized-baseline">
    <div className="section-heading">
      <h2 id="personalized-baseline">Personalized statistical baseline</h2>
      <Status tone="warn">Operational scoring disabled</Status>
    </div>
    <AnalysisState reading={summary} subject="personalized baseline" />
    {summary.kind === 'ready' && <>
      <form onSubmit={submit} className="panel analysis-panel workload-form">
        <label>Candidate history
          <select value={days} onChange={event => setDays(Number(event.target.value))} disabled={pending}>
            {[2, 3, 7, 14].map(value => <option key={value} value={value}>{value} days</option>)}
          </select>
        </label>
        <label>Offline deviation threshold
          <input type="number" min="2" max="10" step="0.1" required value={threshold} disabled={pending}
            onChange={event => setThreshold(event.target.value)} />
        </label>
        <button type="submit" className="analysis-refresh" disabled={pending}>{pending ? 'Building candidate…' : 'Build baseline candidate'}</button>
      </form>
      {pending && <p className="reading-state" role="status">Calculating a local statistical candidate.</p>}
      {error && <p className="reading-state error" role="alert">{error}</p>}
      {candidate ? <>
        <p className="analysis-note">{candidate.evaluation_ready ? 'Dataset gates met for evaluation review.' : 'Preliminary candidate. Evaluation readiness gates are pending.'}</p>
        <CandidateDetails candidate={candidate} />
        <HeldOutResults candidate={candidate} />
        <AnalysisState reading={comparison} subject="latest statistical comparisons" />
        {comparison.kind === 'ready' && comparison.data.version === candidate.version && <Comparisons comparison={comparison.data} />}
      </> : <p className="reading-state empty" role="status">No baseline candidate has been built.</p>}
    </>}
  </section>
}
