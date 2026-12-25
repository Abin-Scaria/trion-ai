import { intelligenceRoot, type ForecastEvidence, type ReadinessState } from '../api/integration'
import { useReading } from '../hooks/useIntelligence'
import { percent, timestamp } from './format'
import { AnalysisState, duration, formatNumber } from './IntelligenceSections'
import { modelNames, ReadinessCards } from './EvidenceIntegration'

const methods: Record<string, string> = {
  persistence: 'Persistence', rolling_mean: 'Rolling mean', exponential_smoothing: 'Exponential smoothing',
  lagged_linear: 'Lagged linear regression', linear_trend: 'Linear storage trend', robust_trend: 'Robust storage trend',
}

function errorValue(value: number | null, unit: 'percent' | 'bytes') {
  if (value === null) return 'Unavailable'
  return unit === 'percent' ? formatNumber(value) + ' pp' : formatNumber(value / 2 ** 30) + ' GiB'
}

export function FreshForecastEvaluation({ refresh }: { refresh: number }) {
  const reading = useReading<ForecastEvidence>(intelligenceRoot + '/forecast-evaluation', refresh)
  const readiness = useReading<ReadinessState>(intelligenceRoot + '/readiness', refresh)
  const fresh = reading.kind === 'ready' ? reading.data : null
  return <section className="section" aria-labelledby="fresh-forecast-validation">
    <div className="section-heading"><h2 id="fresh-forecast-validation">Fresh forecast validation</h2></div>
    <AnalysisState reading={readiness} subject="forecast readiness" />
    {readiness.kind === 'ready' && <ReadinessCards entries={readiness.data.models.filter(item => ['cpu', 'ram', 'storage'].includes(item.key))} />}
    <AnalysisState reading={reading} subject="fresh forecast evaluation" />
    {fresh && <div className="panel analysis-panel baseline-panel">
      <p className="analysis-note">Existing parameters stay frozen. Methods use matching chronological targets, including persistence as the reference.</p>
      {fresh.start_utc && fresh.end_utc && <p className="analysis-note">
        Fresh window {timestamp(fresh.start_utc)} → {timestamp(fresh.end_utc)}
        {fresh.calibration_end_utc && ' · test starts ' + timestamp(fresh.calibration_end_utc)}.
      </p>}
      {fresh.candidate_version && <p className="analysis-note">Forecast candidate {fresh.candidate_version}.</p>}
      {!fresh.evaluation.available && <p className="reading-state empty">Fresh forecast test results are unavailable.</p>}
      {fresh.comparisons.map(item => <details className="analysis-features" key={item.resource + item.horizon_seconds}>
        <summary>{modelNames[item.resource]} · {duration(item.horizon_seconds)} · {item.test_count ? item.test_count + ' test forecasts' : 'Unavailable'}</summary>
        <p className="analysis-note">Frozen point method {methods[item.frozen_algorithm]} · {item.calibration_count} calibration forecasts
          · empirical radius {errorValue(item.empirical_radius, item.unit)}.</p>
        <div className="table-scroll" role="region" tabIndex={0} aria-label="Fresh walk-forward errors">
          <table>
            <thead><tr><th scope="col">Method</th><th scope="col">Count</th><th scope="col">MAE</th><th scope="col">RMSE</th>
              <th scope="col">Median absolute error</th><th scope="col">Empirical interval coverage</th></tr></thead>
            <tbody>{item.methods.map(method => <tr key={method.algorithm}>
              <th scope="row">{methods[method.algorithm]}</th><td>{method.metrics.forecasts}</td>
              <td>{errorValue(method.metrics.mae, item.unit)}</td><td>{errorValue(method.metrics.rmse, item.unit)}</td>
              <td>{errorValue(method.metrics.median_absolute_error, item.unit)}</td><td>{percent(method.metrics.interval_coverage_pct)}</td>
            </tr>)}</tbody>
          </table>
        </div>
      </details>)}
    </div>}
  </section>
}
