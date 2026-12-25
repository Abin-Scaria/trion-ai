import type {
  AnalysisReading, CollectorPerformance, Distribution, FeatureQuality, IntelligenceReport,
} from '../api/intelligence'
import { bytes, percent, qualityLabel, timestamp } from './format'
import { Status } from './Status'

const number = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 2 })
export const formatNumber = (value: number) => number.format(value)

export function duration(seconds: number) {
  if (seconds >= 3600) return formatNumber(seconds / 3600) + ' h'
  if (seconds >= 60) return formatNumber(seconds / 60) + ' min'
  return formatNumber(seconds) + ' s'
}

export function AnalysisState({ reading, subject }: { reading: AnalysisReading<unknown>; subject: string }) {
  if (reading.kind === 'ready') return null
  const messages = {
    loading: 'Loading ' + subject + '…',
    unavailable: 'The running backend does not provide ' + subject + '.',
    busy: 'A report is being calculated. Try Refresh in a moment.',
    error: 'Could not load ' + subject + '. Check the local backend and try Refresh.',
  }
  return <p className={'reading-state ' + (reading.kind === 'unavailable' ? 'empty' : reading.kind)} role="status">
    {messages[reading.kind]}
  </p>
}

const readinessLabels = {
  insufficient_data: 'Insufficient data',
  collecting_data: 'Collecting data',
  preliminary_analysis: 'Preliminary analysis available',
  ready_for_baseline: 'Ready for baseline evaluation',
}

export function ReadinessSection({ readiness }: { readiness: IntelligenceReport['readiness'] }) {
  return <section className="section" aria-labelledby="ml-readiness">
    <div className="section-heading">
      <h2 id="ml-readiness">ML readiness</h2>
      <Status tone={readiness.state === 'ready_for_baseline' ? 'good' : 'warn'}>{readinessLabels[readiness.state]}</Status>
    </div>
    <div className="panel analysis-panel">
      <ul className="analysis-checks">
        {readiness.checks.map(check => <li key={check.label}>
          <strong>{check.label}</strong>
          <span>{check.detail}</span>
          <Status tone={check.met ? 'good' : 'warn'}>{check.met ? 'Met' : 'Pending'}</Status>
        </li>)}
      </ul>
      <p className="analysis-note">Workload groups are inferred from CPU use at or below {readiness.criteria.idle_cpu_max_pct}% and at or above {readiness.criteria.active_cpu_min_pct}%. Readiness describes the dataset’s suitability for evaluation.</p>
    </div>
  </section>
}

export function TimingSection({ quality }: { quality: IntelligenceReport['quality'] }) {
  const intervals = quality.intervals
  const longest = quality.largest_gaps[0]?.elapsed_seconds
  return <section className="section" aria-labelledby="sampling-quality">
    <div className="section-heading"><h2 id="sampling-quality">Sampling interruptions</h2></div>
    <div className="panel analysis-panel">
      <p className="analysis-note">{formatNumber(quality.gap_count)} gaps above {duration(quality.gap_threshold_seconds)} at a configured interval of {duration(quality.configured_interval_seconds)}. Sample timestamps alone cannot identify the cause.</p>
      {intervals && <p className="analysis-note">Observed interval median {duration(intervals.median)} · P95 {duration(intervals.p95)} · longest {duration(intervals.maximum)}.</p>}
      {longest !== undefined && <ol className="analysis-gap-list" aria-label="Largest gaps by duration">
        {quality.largest_gaps.map(gap => <li key={gap.start_utc}>
          <div><span>{timestamp(gap.start_utc)} → {timestamp(gap.end_utc)}</span><strong>{duration(gap.elapsed_seconds)}</strong></div>
          <div className="metric-track" aria-hidden="true"><div style={{ width: 100 * gap.elapsed_seconds / longest + '%' }} /></div>
        </li>)}
      </ol>}
    </div>
  </section>
}

export function FlagsSection({ quality }: { quality: IntelligenceReport['quality'] }) {
  const flags = Object.entries(quality.quality_flags)
  return <section className="section" aria-labelledby="data-flags">
    <div className="section-heading"><h2 id="data-flags">Data quality flags</h2></div>
    <div className="panel analysis-panel">
      <dl className="analysis-facts">
        <div><dt>Valid / incomplete / invalid samples</dt><dd>{formatNumber(quality.valid_samples)} / {formatNumber(quality.incomplete_samples)} / {formatNumber(quality.invalid_samples)}</dd></div>
        <div><dt>Duplicate timestamps</dt><dd>{formatNumber(quality.duplicate_timestamps)}</dd></div>
        <div><dt>Invalid timestamps</dt><dd>{formatNumber(quality.invalid_timestamps)}</dd></div>
        <div><dt>Chronological acquisition</dt><dd>{quality.chronological === null ? 'Unavailable' : quality.chronological ? 'Verified' : formatNumber(quality.acquisition_order_reversals) + ' order reversals'}</dd></div>
        <div><dt>Samples with partial process measurements</dt><dd>{formatNumber(quality.partial_process_samples)}</dd></div>
        {flags.map(([flag, count]) => <div key={flag}><dt>{qualityLabel(flag)}</dt><dd>{formatNumber(count)}</dd></div>)}
      </dl>
      <p className="analysis-note">Process flags describe the host sample’s collection quality. The backend retains process rows for the latest snapshot.</p>
    </div>
  </section>
}

function displayedUnit(unit: FeatureQuality['unit']) {
  return { percent: '%', bytes: 'GiB', bytes_per_second: 'KiB/s' }[unit]
}

const statistics: { key: keyof Omit<Distribution, 'count'>; title: string }[] = [
  { key: 'minimum', title: 'Min' }, { key: 'p05', title: 'P05' }, { key: 'p25', title: 'P25' },
  { key: 'median', title: 'Median' }, { key: 'p75', title: 'P75' }, { key: 'p95', title: 'P95' },
  { key: 'maximum', title: 'Max' }, { key: 'mean', title: 'Mean' }, { key: 'sample_stddev', title: 'Std. dev.' },
  { key: 'mad', title: 'MAD' }, { key: 'iqr', title: 'IQR' },
]

export function FeaturesSection({ features }: { features: FeatureQuality[] }) {
  return <section className="section" aria-labelledby="feature-quality">
    <div className="section-heading"><h2 id="feature-quality">Feature quality and statistics</h2></div>
    <div className="panel table-panel">
      <div className="table-scroll" tabIndex={0} role="region" aria-label="Feature statistics">
        <table className="analysis-statistics">
          <caption className="sr-only">Measurement counts and statistics from valid observations</caption>
          <thead><tr>
            <th scope="col">Feature</th><th scope="col">Unit</th><th scope="col">Valid</th><th scope="col">Missing</th>
            <th scope="col">Invalid</th><th scope="col">Excluded</th>
            {statistics.map(item => <th key={item.key} scope="col">{item.title}</th>)}
          </tr></thead>
          <tbody>{features.map(feature => {
            const total = feature.valid + feature.missing + feature.invalid + feature.excluded
            const scale = { percent: 1, bytes: 2 ** 30, bytes_per_second: 1024 }[feature.unit]
            return <tr key={feature.key}>
              <th scope="row">{feature.label}
                {total > 0 && <div className="metric-track" aria-hidden="true">
                  <div style={{ width: 100 * feature.valid / total + '%' }} />
                </div>}
              </th>
              <td>{displayedUnit(feature.unit)}</td>
              {[feature.valid, feature.missing, feature.invalid, feature.excluded].map((value, index) =>
                <td key={index}>{formatNumber(value)}</td>)}
              {statistics.map(({ key }) => {
                const value = feature.stats?.[key]
                return <td key={key}>{value == null ? '—' : formatNumber(value / scale)}</td>
              })}
            </tr>
          })}</tbody>
        </table>
      </div>
      <p className="table-note">The bars show valid measurements as a share of unique timestamped samples. Excluded readings had quality flags. Statistics use valid readings only. MAD is median absolute deviation and IQR is interquartile range.</p>
    </div>
  </section>
}

const stageLabels: Record<string, string> = {
  host_cpu: 'Host CPU', memory: 'Memory', disk: 'System disk',
  network: 'Network', process_enumeration: 'Process enumeration',
  sqlite_write: 'SQLite write', intelligence_api: 'Data Intelligence API',
  feature_preparation: 'Feature preparation API',
}

export function CollectorSection({ reading }: { reading: AnalysisReading<CollectorPerformance> }) {
  const report = reading.kind === 'ready' ? reading.data : undefined
  const timing = report?.collector_wall_ms
  const stability = report?.intervals_seconds
  return <section className="section" aria-labelledby="collector-overhead">
    <div className="section-heading"><h2 id="collector-overhead">Collector overhead</h2></div>
    <AnalysisState reading={reading} subject="collector measurements" />
    {report?.successful_samples === 0 && <p className="reading-state empty" role="status">No collector measurements since startup.</p>}
    {report && report.successful_samples > 0 && <div className="panel analysis-panel">
      <p className="analysis-note">{report.successful_samples} successful samples · {report.observed_seconds === null ? 'Single observation' : duration(report.observed_seconds) + ' measured'}{report.end_utc && ' · latest ' + timestamp(report.end_utc)}</p>
      <dl className="analysis-facts">
        <div><dt>Collector wall time (median / P95 / max)</dt><dd>{timing ? [timing.median, timing.p95, timing.maximum].map(formatNumber).join(' / ') + ' ms' : 'Unavailable'}</dd></div>
        <div><dt>Backend CPU average (one logical core)</dt><dd>{percent(report.backend_cpu_pct_one_core)}</dd></div>
        <div><dt>Backend CPU average (total host capacity{report.logical_cpus ? `, ${report.logical_cpus} logical CPUs` : ''})</dt><dd>{percent(report.backend_cpu_pct_host ?? null)}</dd></div>
        <div><dt>Backend resident memory (latest snapshot)</dt><dd>{bytes(report.backend_rss_bytes, 'MiB')}</dd></div>
        <div><dt>Sampling interval (median / P95 / max)</dt><dd>{stability ? [stability.median, stability.p95, stability.maximum].map(duration).join(' / ') : 'Unavailable'}</dd></div>
      </dl>
      {report.stage_wall_ms && Object.keys(report.stage_wall_ms).length > 0 && <details className="analysis-features">
        <summary>Stage timings</summary>
        <dl className="analysis-facts">
          {Object.entries(report.stage_wall_ms).map(([stage, stats]) => <div key={stage}>
            <dt>{stageLabels[stage] ?? stage} · {stats.count} observations</dt>
            <dd>{formatNumber(stats.median)} ms median · {formatNumber(stats.p95)} ms P95</dd>
          </div>)}
        </dl>
      </details>}
      <p className="analysis-note">The rolling window holds up to {report.window_limit} successful samples since backend startup. Backend CPU includes request processing.</p>
    </div>}
  </section>
}
