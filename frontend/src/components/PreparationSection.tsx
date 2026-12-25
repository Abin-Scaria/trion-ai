import type { AnalysisReading, PreparationSummary } from '../api/intelligence'
import { percent, timestamp } from './format'
import { AnalysisState, formatNumber } from './IntelligenceSections'
import { Status } from './Status'

const labels = {
  insufficient_data: 'Insufficient data',
  preliminary: 'Preliminary dataset',
  prepared: 'Dataset splits prepared',
}

export function PreparationSection({ reading }: { reading: AnalysisReading<PreparationSummary> }) {
  const ready = reading.kind === 'ready' ? reading.data : null
  const coverage = ready?.coverage
  return <section className="section" aria-labelledby="feature-preparation">
    <div className="section-heading">
      <h2 id="feature-preparation">Feature engineering</h2>
      {ready && <Status tone={ready.state === 'prepared' ? 'good' : 'warn'}>{labels[ready.state]}</Status>}
    </div>
    <AnalysisState reading={reading} subject="feature and session coverage report" />
    {ready && coverage && <>
      {ready.truncated && <p className="reading-state empty" role="status">
        This report hit its {formatNumber(ready.sample_limit)}-row or session limit. Select a shorter range for complete results.
      </p>}
      <div className="chart-grid">
        <div className="panel analysis-panel">
          <h3>Monitoring-session coverage</h3>
          <dl className="analysis-facts">
            <div><dt>Coverage during recorded runs</dt><dd>{percent(coverage.coverage_pct)}</dd></div>
            <div><dt>Observed / expected in recorded runs</dt><dd>{formatNumber(coverage.observed_samples)} / {formatNumber(coverage.expected_samples)}</dd></div>
            <div><dt>Recorded collector starts / stops</dt><dd>{coverage.recorded_starts} / {coverage.recorded_stops}</dd></div>
            <div><dt>Past runs with no recorded stop</dt><dd>{coverage.unclosed_runs}</dd></div>
            <div><dt>Samples outside documented runs</dt><dd>{formatNumber(coverage.unknown_observations)}</dd></div>
            <div><dt>Gaps inside runs / between recorded runs / unknown</dt><dd>{coverage.unexpected_gaps} / {coverage.between_closed_runs_gaps} / {coverage.unknown_gaps}</dd></div>
          </dl>
          <p className="analysis-note">This coverage uses recorded collector boundaries. Overall observation-span coverage above remains the ML readiness criterion. Gap causes remain unknown.</p>
        </div>
        <div className="panel analysis-panel">
          <h3>Chronological dataset splits</h3>
          <dl className="analysis-facts">
            {ready.splits.map(split => <div key={split.split}>
              <dt className="capitalize">{split.split}</dt><dd>{formatNumber(split.complete_rows)} complete / {formatNumber(split.rows)} rows</dd>
            </div>)}
            <div><dt>Owner-labelled rows</dt><dd>{formatNumber(ready.owner_labelled_rows)}</dd></div>
            <div><dt>Usable feature columns</dt><dd>{ready.features.filter(feature => feature.available_rows > 0).length} / {ready.features.length}</dd></div>
          </dl>
          <p className="analysis-note">Window ends {timestamp(ready.end_utc)}. Schema {ready.schema_version}. Rolling windows use {ready.windows_seconds.join(', ')} seconds of present and past samples within each split and context.</p>
        </div>
      </div>
      <details className="panel analysis-panel analysis-features">
        <summary>Show feature availability ({ready.features.length})</summary>
        <div className="table-scroll" role="region" aria-label="Feature availability" tabIndex={0}>
          <table><thead><tr><th scope="col">Feature</th><th scope="col">Unit</th><th scope="col">Available rows</th><th scope="col">Training rows</th></tr></thead>
            <tbody>{ready.features.map(feature => <tr key={feature.name}>
              <th scope="row">{feature.name}</th><td>{feature.unit}</td><td>{formatNumber(feature.available_rows)}</td>
              <td>{formatNumber(feature.training_rows)}</td></tr>)}</tbody>
          </table>
        </div>
      </details>
    </>}
  </section>
}
