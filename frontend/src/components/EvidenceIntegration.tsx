import { Link } from 'react-router'
import {
  intelligenceRoot, type ComparisonEvidence, type DriftAssessment, type IntegratedSummary, type PerformanceEvidence,
  type ReadinessState,
} from '../api/integration'
import { useReading } from '../hooks/useIntelligence'
import { percent, timestamp } from './format'
import { AnalysisState, duration, formatNumber } from './IntelligenceSections'
import { Status } from './Status'

export const modelNames: Record<string, string> = {
  statistical: 'Median/MAD', isolation: 'Isolation Forest', cpu: 'CPU forecasting', ram: 'RAM forecasting', storage: 'Storage forecasting',
}
const measurements: Record<string, string> = {
  health: 'Health', latest: 'Latest telemetry', history: 'Metric history', processes: 'Top processes', quality_report: 'Data quality',
}
const metrics: Record<string, string> = {
  cpu_pct: 'CPU utilization', ram_pct: 'RAM utilization', disk_pct: 'Storage utilization',
  network_rx_bytes_per_sec: 'Download rate', network_tx_bytes_per_sec: 'Upload rate',
}
const available = (value: number | null | undefined) => value == null ? 'Unavailable' : formatNumber(value)

export function ReadinessCards({ entries }: { entries: ReadinessState['models'] }) {
  return <div className="panel analysis-panel">
    <dl className="analysis-facts">{entries.map(entry => <div key={entry.key}>
      <dt>{modelNames[entry.key]}</dt>
      <dd>{entry.candidate_version ? 'Candidate available' : 'Pipeline available'} · {entry.formally_ready
        ? 'Ready for review' : entry.preliminary_evaluation ? 'Preliminary evaluation' : 'Evaluation unavailable'} · inactive
        {!!entry.horizons.length && ' · ' + entry.horizons.map(horizon => duration(horizon.horizon_seconds) + ' (' +
          horizon.test_forecasts + ' test)').join(', ')}
      </dd>
    </div>)}</dl>
    {entries.map(entry => entry.blockers.length > 0 && <details key={entry.key} className="analysis-features">
      <summary>{modelNames[entry.key]} evidence gates</summary>
      <ul className="baseline-blockers">{entry.blockers.map(item => <li key={item}>{item}</li>)}</ul>
    </details>)}
  </div>
}

function DriftTable({ report }: { report: DriftAssessment }) {
  return <div className="panel analysis-panel">
    <p className="analysis-note">{report.training_rows.toLocaleString('en-GB')} training rows · {report.recent_rows} recent rows
      · {report.owner_labelled_recent} owner-labelled recent observations.</p>
    <p className="analysis-note">Recent window {timestamp(report.recent_from_utc)} → {timestamp(report.recent_to_utc)}
      {report.source_model && ' · training candidate ' + report.source_model}</p>
    {report.columns.length ? <div className="table-scroll" role="region" tabIndex={0} aria-label="Distribution drift evidence">
      <table>
        <thead><tr><th scope="col">Feature / unit</th><th scope="col">Valid rows (train/recent)</th><th scope="col">Blocks</th>
          <th scope="col">Train / recent median</th><th scope="col">Train / recent IQR</th>
          <th scope="col">Wasserstein / KS</th><th scope="col">Review band</th></tr></thead>
        <tbody>{report.columns.map(column => <tr key={column.feature}>
          <th scope="row">{metrics[column.feature] ?? column.feature} · {column.unit}</th>
          <td>{column.training_valid} / {column.recent_valid}</td><td>{column.training_blocks} / {column.recent_blocks}</td>
          <td>{available(column.training_median)} / {available(column.recent_median)}</td>
          <td>{available(column.training_iqr)} / {available(column.recent_iqr)}</td>
          <td>{available(column.wasserstein)} / {available(column.ks_distance)}</td>
          <td>{column.status === 'distribution_shift' ? <Status tone="warn">Distribution shift</Status>
            : column.status === 'insufficient_blocks' ? 'Insufficient blocks' : 'Below review band'}</td>
        </tr>)}</tbody>
      </table>
    </div> : <p className="reading-state empty">Comparable training or recent data is unavailable.</p>}
    {report.limitations.map(item => <p className="analysis-note" key={item}>{item}</p>)}
  </div>
}

function Comparison({ comparison }: { comparison: ComparisonEvidence }) {
  return <div className="panel analysis-panel">
    <p className="analysis-note">{comparison.fresh_rows} fresh observations
      {comparison.start_utc && comparison.end_utc && ' · ' + timestamp(comparison.start_utc) + ' → ' + timestamp(comparison.end_utc)}.</p>
    <p className="analysis-note">Absolute Median/MAD threshold {available(comparison.statistical_threshold)} · Isolation Forest score above {available(comparison.forest_threshold)}.</p>
    {comparison.baseline_version && comparison.isolation_version && <details className="analysis-features">
      <summary>Compared candidate versions</summary>
      <p className="analysis-note">Median/MAD {comparison.baseline_version} · Isolation Forest {comparison.isolation_version}</p>
    </details>}
    {comparison.cohorts.map(({ context, results, statistical_batch_ms }) => <div key={context}>
      <h3 className="capitalize">{context.replaceAll('_', ' ')} cohort</h3>
      <dl className="analysis-facts">
        <div><dt>Paired / missing inputs</dt><dd>{results.jointly_scoreable} / {results.incomplete_rows}</dd></div>
        <div><dt>Isolation Forest crossings</dt><dd>{results.forest_crossings ?? 'Unavailable'}{results.forest_crossings !== null &&
          ' · ' + percent(100 * results.forest_crossings / results.jointly_scoreable)}</dd></div>
        <div><dt>Median/MAD crossings</dt><dd>{results.statistical_crossings ?? 'Unavailable'}{results.statistical_crossings !== null &&
          ' · ' + percent(100 * results.statistical_crossings / results.jointly_scoreable)}</dd></div>
        <div><dt>Both / neither</dt><dd>{results.both ?? 'Unavailable'} / {results.neither ?? 'Unavailable'}</dd></div>
        <div><dt>Forest only / statistical only</dt><dd>{results.forest_only ?? 'Unavailable'} / {results.statistical_only ?? 'Unavailable'}</dd></div>
        <div><dt>Forest median / P95 score</dt><dd>{available(results.forest_scores?.median)} / {available(results.forest_scores?.p95)}</dd></div>
        <div><dt>Statistical median / P95 max absolute score</dt><dd>{available(results.statistical_scores?.median)} / {available(results.statistical_scores?.p95)}</dd></div>
        <div><dt>Forest / statistical batch time</dt><dd>{available(results.inference_batch_ms)} / {available(statistical_batch_ms)} ms</dd></div>
      </dl>
      {results.strongest_utc && <p className="analysis-note">Strongest forest observation {timestamp(results.strongest_utc)} · {results.strongest_workload}.
        Associated measurements {results.associated_deviations.map(item => metrics[item.feature] ?? item.feature).join(', ')}.</p>}
    </div>)}
    {!comparison.evaluation.available && <p className="reading-state empty">Fresh paired scores are unavailable.</p>}
    {comparison.limitations.map(item => <p className="analysis-note" key={item}>{item}</p>)}
  </div>
}

function Performance({ report }: { report: PerformanceEvidence }) {
  const run = report.run
  const collector = run?.collector ?? report.rolling
  return <div className="panel analysis-panel">
    {run ? <p className="analysis-note">{duration(run.elapsed_seconds)} measured · {run.dashboard_rounds} rounds · {run.request_failures} API failures
      · {timestamp(run.started_utc)} → {timestamp(run.ended_utc)}.</p> : <p className="analysis-note">Rolling backend measurements. Extended loopback profile unavailable.</p>}
    <dl className="analysis-facts">
      <div><dt>Backend CPU / host capacity</dt><dd>{percent(run?.backend_cpu_pct_one_core ?? collector.backend_cpu_pct_one_core)} /
        {' '}{percent(run?.backend_cpu_pct_host ?? collector.backend_cpu_pct_host ?? null)}</dd></div>
      <div><dt>Backend resident memory</dt><dd>{available(run ? run.rss_bytes.median / 2 ** 20 :
        collector.backend_rss_bytes === null ? null : collector.backend_rss_bytes / 2 ** 20)} MiB</dd></div>
      <div><dt>Collection median / P95</dt><dd>{available(collector.collector_wall_ms?.median)} / {available(collector.collector_wall_ms?.p95)} ms</dd></div>
      <div><dt>Process scan median / P95</dt><dd>{available(collector.stage_wall_ms?.process_enumeration?.median)} /
        {' '}{available(collector.stage_wall_ms?.process_enumeration?.p95)} ms</dd></div>
      {Object.entries(run?.latency_ms ?? {}).map(([key, value]) => <div key={key}>
        <dt>{measurements[key]} API median / P95</dt><dd>{available(value.median)} / {available(value.p95)} ms · {value.count} responses</dd>
      </div>)}
      {report.anomaly_inference.map(cohort => <div key={cohort.context}><dt>Offline inference · {cohort.context}</dt>
        <dd>Forest {available(cohort.results.inference_batch_ms)} ms · Median/MAD {available(cohort.statistical_batch_ms)} ms · {cohort.results.jointly_scoreable} paired rows</dd></div>)}
    </dl>
    {run?.conditions.map(item => <p className="analysis-note" key={item}>{item}</p>)}
  </div>
}

export function EvidenceIntegration({ refresh }: { refresh: number }) {
  const source = useReading<IntegratedSummary>(intelligenceRoot + '/unified', refresh)
  const drift = useReading<DriftAssessment | null>(intelligenceRoot + '/drift', refresh)
  const comparison = useReading<ComparisonEvidence>(intelligenceRoot + '/comparison', refresh)
  const performance = useReading<PerformanceEvidence>(intelligenceRoot + '/performance', refresh)
  const summary = source.kind === 'ready' ? source.data : null
  return <>
    <section className="section" aria-labelledby="integrated-evidence">
      <div className="section-heading"><h2 id="integrated-evidence">Integrated evidence</h2></div>
      <AnalysisState reading={source} subject="integrated evidence" />
      {summary && <>
        <div className="panel analysis-panel">
          <dl className="analysis-facts">
            <div><dt>Telemetry</dt><dd>{summary.telemetry_state}
              {summary.latest && ' · ' + timestamp(summary.latest.timestamp_utc)}</dd></div>
            <div><dt>14-day samples / complete</dt><dd>{available(summary.dataset?.recorded_samples)} / {available(summary.quality?.valid_samples)}</dd></div>
            <div><dt>Overall coverage / gaps</dt><dd>{percent(summary.dataset?.coverage_pct ?? null)} / {available(summary.quality?.gap_count)}</dd></div>
            <div><dt>Recent collector runs / unclosed</dt><dd>{summary.monitoring.recorded_runs} / {summary.monitoring.unclosed_runs}</dd></div>
            <div><dt>Recent owner sessions</dt><dd>{summary.monitoring.owner_sessions_returned}</dd></div>
          </dl>
          {summary.limitations.map(item => <p className="analysis-note" key={item}>{item}</p>)}
          <p className="analysis-note">As of {timestamp(summary.as_of_utc)}.</p>
          <Link className="text-link" to="/predictions">Open fresh forecast evaluation</Link>
        </div>
        <ReadinessCards entries={summary.readiness.models} />
      </>}
    </section>
    <section className="section" aria-labelledby="drift-evidence">
      <div className="section-heading"><h2 id="drift-evidence">Distribution drift</h2></div>
      <AnalysisState reading={drift} subject="drift evidence" />
      {drift.kind === 'ready' && (drift.data ? <DriftTable report={drift.data} /> :
        <p className="reading-state empty">No offline drift assessment has been recorded.</p>)}
    </section>
    <section className="section" aria-labelledby="comparison-evidence">
      <div className="section-heading"><h2 id="comparison-evidence">Frozen-model comparison</h2></div>
      <AnalysisState reading={comparison} subject="fresh model comparison" />
      {comparison.kind === 'ready' && <Comparison comparison={comparison.data} />}
    </section>
    <section className="section" aria-labelledby="performance-evidence">
      <div className="section-heading"><h2 id="performance-evidence">Measured performance</h2></div>
      <AnalysisState reading={performance} subject="performance measurements" />
      {performance.kind === 'ready' && <Performance report={performance.data} />}
    </section>
  </>
}
