import { lazy, Suspense, useEffect, useRef, useState, type FormEvent } from 'react'
import {
  buildForecast, forecastsPath, type ForecastHistory, type ForecastInventory, type ForecastRequest,
  type HorizonForecast, type StorageOutlook, type Unit,
} from '../api/forecasts'
import { AnalysisState, duration, formatNumber } from '../components/IntelligenceSections'
import { FreshForecastEvaluation } from '../components/FreshForecastEvaluation'
import { Status } from '../components/Status'
import { percent, timestamp } from '../components/format'
import { useReading } from '../hooks/useIntelligence'

const ForecastChart = lazy(() => import('../components/ForecastChart'))
const resourceNames = { cpu: 'CPU utilization', ram: 'RAM utilization', storage: 'System storage' }
const algorithms: Record<string, string> = {
  persistence: 'Persistence', rolling_mean: 'Rolling mean', exponential_smoothing: 'Exponential smoothing',
  lagged_linear: 'Lagged linear regression', linear_trend: 'Linear trend', robust_trend: 'Robust median slope',
}
const states = { unavailable: 'Unavailable', preliminary: 'Preliminary', validated_for_review: 'Validated for review' }
const saturation: Record<string, string> = {
  unavailable: 'Unavailable', transient_spike: 'Single observed exceedance',
  sustained_observed: 'Sustained above threshold', observed_threshold: 'Observed at or above threshold',
  preliminary_crossing: 'Candidate crosses threshold', below_threshold: 'Below threshold',
}

function measure(value: number | null, unit: Unit) {
  if (value == null) return 'Unavailable'
  return unit === 'bytes' ? formatNumber(value / 1024 ** 3) + ' GiB' : percent(value)
}

function StorageDetails({ storage }: { storage: StorageOutlook }) {
  return <div className="panel analysis-panel baseline-panel">
    <h3>Storage trend and threshold outlook</h3>
    <dl className="analysis-facts">
      <div><dt>Used / available / capacity</dt><dd>{[storage.used_bytes, storage.available_bytes, storage.capacity_bytes].map(value => measure(value, 'bytes')).join(' / ')}</dd></div>
      {[storage.short_trend, storage.long_trend].map(trend => {
        const supported = trend.window_seconds <= 86400
          ? trend.buckets >= 3 && trend.observed_span_seconds >= 7200
          : trend.buckets >= 12 && trend.observed_span_seconds >= 172800
        return <div key={trend.window_seconds}>
          <dt>{duration(trend.window_seconds)} trend window</dt>
          <dd>{supported ? trend.direction : 'Unavailable'} · {trend.buckets} buckets over {duration(trend.observed_span_seconds)}
            {supported && trend.robust_bytes_per_day !== null && ' · robust ' + measure(trend.robust_bytes_per_day, 'bytes') + '/day'}
            {supported && trend.linear_bytes_per_day !== null && ' · linear ' + measure(trend.linear_bytes_per_day, 'bytes') + '/day'}</dd>
        </div>
      })}
      {[storage.threshold, storage.exhaustion].map(crossing => <div key={crossing.threshold_pct}>
        <dt>{crossing.threshold_pct === 100 ? 'Exhaustion estimate' : crossing.threshold_pct + '% threshold'}</dt>
        <dd>{crossing.estimated_utc ? timestamp(crossing.estimated_utc) : crossing.status === 'already_reached' ? 'Already observed' : 'Unavailable'}
          {' · ' + crossing.reason}
          {crossing.scenario_early_utc && crossing.scenario_late_utc &&
            (' · scenario range ' + timestamp(crossing.scenario_early_utc) + ' to ' + timestamp(crossing.scenario_late_utc))}
        </dd>
      </div>)}
    </dl>
  </div>
}

function HorizonDetails({ forecast }: { forecast: HorizonForecast }) {
  const elapsed = forecast.target_utc && Date.parse(forecast.target_utc) <= Date.now()
  return <details className="panel analysis-panel analysis-features">
    <summary>{duration(forecast.horizon_seconds)} · {measure(forecast.forecast_value, forecast.unit)} · {elapsed ? 'Elapsed snapshot' : states[forecast.status]}</summary>
    <p className="analysis-note">{algorithms[forecast.algorithm]} · {forecast.selection_reason}
      {forecast.target_utc && ' Target ' + timestamp(forecast.target_utc) + '.'}</p>
    <dl className="analysis-facts">
      <div><dt>Observed / configured threshold</dt><dd>{measure(forecast.observed_value, forecast.unit)} / {measure(forecast.configured_threshold, forecast.unit)}</dd></div>
      <div><dt>Saturation evidence</dt><dd>{saturation[forecast.saturation]} · {forecast.supporting_trend}</dd></div>
      <div><dt>Empirical interval</dt><dd>{forecast.interval
        ? measure(forecast.interval.lower, forecast.unit) + ' to ' + measure(forecast.interval.upper, forecast.unit) +
          ' · ' + forecast.interval.calibration_forecasts + ' calibration forecasts'
        : 'Unavailable'}</dd></div>
    </dl>
    {!!forecast.limitations.length && <ul className="baseline-blockers">{forecast.limitations.map(item => <li key={item}>{item}</li>)}</ul>}
    <div className="table-scroll" role="region" tabIndex={0} aria-label="Walk-forward forecast evaluation">
      <table>
        <thead><tr><th scope="col">Fresh partition / method</th><th scope="col">Forecasts</th><th scope="col">MAE</th>
          <th scope="col">RMSE</th><th scope="col">Median absolute error</th><th scope="col">Test interval coverage</th></tr></thead>
        <tbody>{forecast.evaluation.flatMap(stage => stage.methods.map(({ algorithm, metrics }) =>
          <tr key={stage.stage + algorithm}>
            <th scope="row" className="capitalize">{stage.stage} · {algorithms[algorithm]}</th>
            <td>{metrics.forecasts}</td><td>{measure(metrics.mae, forecast.unit)}</td>
            <td>{measure(metrics.rmse, forecast.unit)}</td><td>{measure(metrics.median_absolute_error, forecast.unit)}</td>
            <td>{percent(metrics.interval_coverage_pct)}</td>
          </tr>))}</tbody>
      </table>
    </div>
  </details>
}

export function PredictionsPage() {
  const [revision, setRevision] = useState(0)
  const inventory = useReading<ForecastInventory>(forecastsPath, revision)
  const observed = useReading<ForecastHistory>(forecastsPath + '/history', revision)
  const [configuration, setConfiguration] = useState<ForecastRequest>({
    history_days: 7, utilization_bucket_seconds: 30, storage_bucket_minutes: 60, storage_threshold_pct: 90,
  })
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const controller = useRef<AbortController | null>(null)
  useEffect(() => () => controller.current?.abort(), [])
  const candidate = inventory.kind === 'ready' ? inventory.data.latest : null
  const busy = pending || (inventory.kind === 'ready' && inventory.data.build_in_progress)

  async function build(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (controller.current || busy) return
    const current = new AbortController()
    controller.current = current
    setPending(true)
    setError('')
    try {
      await buildForecast(configuration, AbortSignal.any([current.signal, AbortSignal.timeout(185_000)]))
    } catch (failure) {
      if (!current.signal.aborted) setError(failure instanceof Error ? failure.message : 'Forecast build failed.')
    } finally {
      controller.current = null
      if (!current.signal.aborted) {
        setPending(false)
        setRevision(value => value + 1)
      }
    }
  }

  const recent = observed.kind === 'ready' ? observed.data : null
  const chartHistory = candidate?.history ?? recent
  return <section className="section" aria-labelledby="predictions-title">
    <div className="section-heading">
      <h1 id="predictions-title" className="predictions-title">Predictions</h1>
      <Status tone="warn">Operational predictions and alerts disabled</Status>
    </div>
    <AnalysisState reading={inventory} subject="forecast candidates" />
    {inventory.kind === 'ready' && <>
      <form className="panel analysis-panel workload-form" onSubmit={build}>
        <label>History window
          <select value={configuration.history_days} disabled={busy}
            onChange={event => setConfiguration({ ...configuration, history_days: Number(event.target.value) })}>
            {[2, 7, 14].map(days => <option key={days} value={days}>{days} days</option>)}
          </select>
        </label>
        <label>CPU and RAM buckets
          <select value={configuration.utilization_bucket_seconds} disabled={busy}
            onChange={event => setConfiguration({ ...configuration, utilization_bucket_seconds: Number(event.target.value) as 10 | 15 | 30 | 60 })}>
            {[10, 15, 30, 60].map(seconds => <option key={seconds} value={seconds}>{seconds} s</option>)}
          </select>
        </label>
        <label>Storage threshold (%)
          <input type="number" min="50" max="99.9" step="0.1" required disabled={busy} value={configuration.storage_threshold_pct}
            onChange={event => setConfiguration({ ...configuration, storage_threshold_pct: Number(event.target.value) })} />
        </label>
        <button className="analysis-refresh" type="submit" disabled={busy}>{busy ? 'Building candidate…' : 'Build forecast candidate'}</button>
      </form>
      {busy && <p className="reading-state" role="status">Forecast evaluation runs in a separate local process.</p>}
      {error && <p className="reading-state error" role="alert">{error}</p>}
      {!candidate && <p className="reading-state empty" role="status">No forecast candidate has been built.</p>}
      {candidate && <div className="panel analysis-panel">
        <dl className="analysis-facts">
          <div><dt>Candidate version</dt><dd>{candidate.version}</dd></div>
          <div><dt>Candidate snapshot</dt><dd>{timestamp(candidate.created_at_utc)}</dd></div>
          <div><dt>Previously examined cutoff</dt><dd>{timestamp(candidate.previous_holdout_cutoff_utc)}</dd></div>
          <div><dt>Overall sampling coverage</dt><dd>{percent(candidate.dataset.coverage_pct)}</dd></div>
        </dl>
        <p className="analysis-note">Build again to evaluate newly collected history. Each chart and forecast below uses the same saved candidate snapshot.</p>
      </div>}
    </>}
    <AnalysisState reading={observed} subject="current resource history" />
    {recent && <div className="panel analysis-panel baseline-panel">
      <h2>Latest observed resources</h2>
      <dl className="analysis-facts">
        {recent.resources.map(item => <div key={item.resource}><dt>{resourceNames[item.resource]}</dt>
          <dd>{measure(item.observed_value, item.unit)}{item.observed_utc && ' · ' + timestamp(item.observed_utc)}</dd></div>)}
      </dl>
    </div>}
    <FreshForecastEvaluation refresh={revision} />
    {candidate && <StorageDetails storage={candidate.storage} />}
    {chartHistory?.resources.map(resource => {
      const forecasts = candidate?.forecasts.filter(item => item.resource === resource.resource) ?? []
      return <section className="section" key={resource.resource} aria-labelledby={'forecast-' + resource.resource}>
        <div className="section-heading"><h2 id={'forecast-' + resource.resource}>{resourceNames[resource.resource]}</h2></div>
        <div className="panel analysis-panel">
          <Suspense fallback={<p className="reading-state" role="status">Loading resource chart…</p>}>
            <ForecastChart resource={resource} forecasts={forecasts} />
          </Suspense>
          <p className="analysis-note">{resource.gap_count} segment boundaries · {resource.missing_readings} unavailable readings in the source window</p>
        </div>
        {forecasts.map(item => <HorizonDetails key={item.horizon_seconds} forecast={item} />)}
      </section>
    })}
  </section>
}
