import { modelsPath, type ModelCandidate, type ModelEvidence } from '../api/isolation'
import { useReading } from '../hooks/useIntelligence'
import { percent, timestamp } from './format'
import { AnalysisState, formatNumber } from './IntelligenceSections'

const metricNames: Record<string, string> = {
  cpu_pct: 'CPU utilization', ram_pct: 'RAM utilization', disk_pct: 'Storage utilization',
  network_rx_bytes_per_sec: 'Download rate', network_tx_bytes_per_sec: 'Upload rate',
}

function metric(name: string) {
  if (metricNames[name]) return metricNames[name]
  for (const [key, label] of Object.entries(metricNames)) {
    if (name === key + '_median_60s') return label + ' · 60 s median'
    if (name === key + '_mad_60s') return label + ' · 60 s MAD'
  }
  return name
}

function measure(value: number | null, unit: string) {
  if (value === null) return 'Unavailable'
  return unit === 'B/s' ? formatNumber(value / 1024) + ' KiB/s' : formatNumber(value) + (unit === '%' ? '%' : '')
}

function crossing(count: number | null, denominator: number) {
  return count === null ? 'Unavailable' : count + ' / ' + denominator + ' · ' + percent(100 * count / denominator)
}

const statusLabels: Record<string, string> = {
  pending_fresh_data: 'Fresh holdouts insufficient',
  preliminary_fresh_evaluation: 'Preliminary fresh evaluation',
  ready_for_evaluation_review: 'Ready for evaluation review',
}

function HistoricalAudit({ candidate }: { candidate: ModelCandidate }) {
  const audit = candidate.baseline_audit
  return <details className="panel analysis-panel analysis-features">
    <summary>Day 5 baseline investigation</summary>
    <p className="analysis-note">Previously examined partitions. {audit.replay_complete ? 'Replay matched the saved counts.' : 'Replay verification is incomplete.'} Owner-labelled observations {audit.owner_labelled_rows}.</p>
    <div className="table-scroll" role="region" tabIndex={0} aria-label="Historical download distributions">
      <table>
        <thead><tr><th scope="col">Partition</th><th scope="col">Download median</th><th scope="col">Download MAD</th>
          <th scope="col">Download P95</th><th scope="col">Missing download</th><th scope="col">Scoreable</th>
          <th scope="col">Any crossing</th><th scope="col">Multiple features</th></tr></thead>
        <tbody>{audit.partitions.map(item => {
          const rx = item.features.find(feature => feature.feature === 'network_rx_bytes_per_sec')
          return <tr key={item.split}>
            <th scope="row" className="capitalize">{item.split}</th>
            <td>{measure(rx?.distribution?.median ?? null, 'B/s')}</td><td>{measure(rx?.distribution?.mad ?? null, 'B/s')}</td>
            <td>{measure(rx?.distribution?.p95 ?? null, 'B/s')}</td><td>{rx?.missing_or_invalid ?? 'Unavailable'}</td>
            <td>{item.scoreable} / {item.rows}</td><td>{item.any_crossings}</td><td>{item.multiple_crossings}</td>
          </tr>
        })}</tbody>
      </table>
    </div>
    {Object.entries(audit.training_correlations).map(([pair, coefficient]) =>
      <p className="analysis-note" key={pair}>{pair} · training r {coefficient.toFixed(3)}</p>)}
    <p className="analysis-note">{audit.near_zero_scale_features.length ? 'Near-zero training MAD: ' +
      audit.near_zero_scale_features.map(metric).join(', ') : 'Selected training features had usable MAD.'}</p>
  </details>
}

function OfflineEvaluation({ candidate }: { candidate: ModelCandidate }) {
  return <div className="panel analysis-panel baseline-panel">
    <h3>Fresh chronological comparison</h3>
    <p className="analysis-note">Holdouts start after {timestamp(candidate.previous_holdout_cutoff_utc)}. Both methods use the same complete observations. Larger scores indicate stronger deviations within each method’s own scale.</p>
    {candidate.comparisons.map(set => <div key={set.context} className="analysis-features">
      <h4 className="capitalize">{set.context.replaceAll('_', ' ')} profile</h4>
      {[set.validation, set.test].map(item => <details className="analysis-features" key={item.split} open={item.split === 'validation'}>
        <summary className="capitalize">{item.split} · {item.jointly_scoreable} of {item.rows} rows jointly scoreable</summary>
        {item.first_utc && item.last_utc && <p className="analysis-note">{timestamp(item.first_utc)} → {timestamp(item.last_utc)}</p>}
        {!item.forest_scores || !item.statistical_scores ? <p className="analysis-note">Scores withheld pending sufficient fresh observations.</p> :
          <>
            <dl className="analysis-facts">
              <div><dt>Isolation Forest crossings</dt><dd>{crossing(item.forest_crossings, item.jointly_scoreable)}</dd></div>
              <div><dt>Median/MAD crossings</dt><dd>{crossing(item.statistical_crossings, item.jointly_scoreable)}</dd></div>
              <div><dt>Both / neither</dt><dd>{item.both} / {item.neither}</dd></div>
              <div><dt>Forest only / statistical only</dt><dd>{item.forest_only} / {item.statistical_only}</dd></div>
              <div><dt>Forest score median / P95</dt><dd>{item.forest_scores.median.toFixed(3)} / {item.forest_scores.p95.toFixed(3)}</dd></div>
              <div><dt>Statistical max |z| median / P95</dt><dd>{formatNumber(item.statistical_scores.median)} / {formatNumber(item.statistical_scores.p95)}</dd></div>
              <div><dt>Forest inference, batch average per row</dt><dd>{item.inference_per_row_us === null ? 'Unavailable' : formatNumber(item.inference_per_row_us) + ' µs'}</dd></div>
            </dl>
            {item.feature_distributions.network_rx_bytes_per_sec && <p className="analysis-note">
              Fresh download median {measure(item.feature_distributions.network_rx_bytes_per_sec.median, 'B/s')} · P95 {measure(item.feature_distributions.network_rx_bytes_per_sec.p95, 'B/s')}
            </p>}
            {item.strongest_utc && item.strongest_score !== null && <p className="analysis-note">
              Highest forest score {item.strongest_score.toFixed(3)} at {timestamp(item.strongest_utc)} · {item.strongest_workload}. Associated statistical deviations
              {item.associated_deviations.map(entry => <span key={entry.feature}> · {metric(entry.feature)} {measure(entry.observed, entry.unit)} (training median {measure(entry.median, entry.unit)})</span>)}
            </p>}
          </>}
      </details>)}
    </div>)}
    {candidate.validation_preprocessing && (() => {
      const comparison = candidate.validation_preprocessing
      return <p className="analysis-note">
        Validation transform comparison · {comparison.rows} paired rows · raw/log1p crossings {comparison.identity_crossings}/{comparison.log1p_crossings}
        {comparison.spearman !== null && ' · score rank correlation ' + comparison.spearman.toFixed(3)}. The primary log1p policy was fixed before scoring.
      </p>
    })()}
    <p className="analysis-note">These are unlabelled threshold crossings. Associated statistical deviations provide context for the observation.</p>
  </div>
}

export function IsolationResults({ candidate, refresh }: { candidate: ModelCandidate; refresh: number }) {
  const current = useReading<ModelEvidence>(modelsPath + '/' + candidate.version + '/evidence', refresh)
  const evidence = current.kind === 'ready' ? current.data : null
  return <>
    <div className="panel analysis-panel">
      <h3>{statusLabels[candidate.evaluation_status] ?? candidate.evaluation_status}</h3>
      <dl className="analysis-facts">
        <div><dt>Model version</dt><dd>{candidate.version}</dd></div>
        <div><dt>Created</dt><dd>{timestamp(candidate.created_at_utc)}</dd></div>
        <div><dt>Frozen statistical candidate</dt><dd>{candidate.baseline_version}</dd></div>
        <div><dt>Overall / documented-run coverage</dt><dd>{percent(candidate.dataset.coverage_pct)} / {percent(candidate.session_coverage.coverage_pct)}</dd></div>
        <div><dt>Estimator count / seed / contamination</dt><dd>{candidate.configuration.estimators} / {candidate.configuration.seed} / {candidate.configuration.contamination}</dd></div>
        {candidate.profiles.map(item => <div key={item.context}>
          <dt className="capitalize">{item.context.replaceAll('_', ' ')} profile</dt>
          <dd>{formatNumber(item.training_rows)} training rows · sample limit {item.effective_max_samples} · score &gt; {item.score_threshold.toFixed(3)}
            {' · ' + timestamp(item.first_utc) + ' → ' + timestamp(item.last_utc)}</dd>
        </div>)}
      </dl>
      {!!candidate.blockers.length && <ul className="baseline-blockers">{candidate.blockers.map(item => <li key={item}>{item}</li>)}</ul>}
      <details className="analysis-features">
        <summary>Selected features and transforms ({candidate.features.length})</summary>
        <dl className="analysis-facts">
          {candidate.features.map(item => <div key={item.feature}><dt>{metric(item.feature)}</dt><dd>{item.transformation} · {item.unit}</dd></div>)}
        </dl>
        <p className="analysis-note">Rows with missing or invalid selected inputs are excluded. Training selection and frozen transforms apply to every partition.</p>
      </details>
    </div>
    <HistoricalAudit candidate={candidate} />
    <OfflineEvaluation candidate={candidate} />
    <div className="panel analysis-panel baseline-panel">
      <h3>Latest telemetry evidence</h3>
      <AnalysisState reading={current} subject="candidate telemetry evidence" />
      {evidence && <>
        <p className="analysis-note">{evidence.explanation}</p>
        {evidence.observation_utc && <p className="analysis-note">
          {timestamp(evidence.observation_utc)} · {evidence.workload} · {evidence.profile} profile
          {' · ' + (evidence.row_complete ? 'Complete input row' : 'Incomplete input row')}
        </p>}
        {evidence.comparisons.length > 0 && <dl className="analysis-facts">
          {evidence.comparisons.map(item => <div key={item.feature}>
            <dt>{metric(item.feature)}</dt><dd>{measure(item.observed, item.unit)} · training P05–P95 {measure(item.p05, item.unit)} – {measure(item.p95, item.unit)}</dd>
          </div>)}
        </dl>}
      </>}
    </div>
  </>
}
