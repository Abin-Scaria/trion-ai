import { Clock3, Database, RadioTower, RefreshCw, ShieldCheck } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { BaselineSection } from '../components/BaselineSection'
import { DiagnosticsSection } from '../components/DiagnosticsSection'
import { EvidenceIntegration } from '../components/EvidenceIntegration'
import { IsolationSection } from '../components/IsolationSection'
import {
  AnalysisState, CollectorSection, duration, FeaturesSection, FlagsSection, formatNumber,
  ReadinessSection, TimingSection,
} from '../components/IntelligenceSections'
import { percent, timestamp } from '../components/format'
import { PreparationSection } from '../components/PreparationSection'
import { WorkloadSection } from '../components/WorkloadSection'
import { useIntelligence } from '../hooks/useIntelligence'

function SummaryCard({ title, icon, value, detail }: {
  title: string; icon: ReactNode; value: string; detail: string
}) {
  return <article className="panel metric">
    <div className="metric-label"><span className="metric-icon">{icon}</span><h3>{title}</h3></div>
    <p className="metric-value">{value}</p>
    <p className="metric-detail">{detail}</p>
  </article>
}

const windows = [1, 3, 7, 14]

export function IntelligencePage() {
  const [days, setDays] = useState(14)
  const [refresh, setRefresh] = useState(0)
  const { report, collector, preparation } = useIntelligence(days, refresh)
  const data = report.kind === 'ready' ? report.data : undefined
  const dataset = data?.dataset
  return <>
    <div className="page-heading">
      <h1>Data Intelligence</h1>
      <p>Quality, sampling coverage and baseline readiness for local Windows telemetry.</p>
    </div>
    <section className="section" aria-labelledby="dataset-summary">
      <div className="section-heading">
        <h2 id="dataset-summary">Dataset summary</h2>
        <div className="analysis-actions">
          <div className="range-control" role="group" aria-label="Analysis window">
            {windows.map(window => <button type="button" key={window} aria-pressed={window === days}
              onClick={() => setDays(window)}>{window}d</button>)}
          </div>
          <button type="button" className="analysis-refresh" onClick={() => setRefresh(refresh + 1)}
            aria-disabled={report.kind === 'loading' || collector.kind === 'loading'}
            disabled={report.kind === 'loading' || collector.kind === 'loading'}>
            <RefreshCw aria-hidden="true" size={14} /> Refresh
          </button>
        </div>
      </div>
      <AnalysisState reading={report} subject="data intelligence" />
      {dataset && data && <>
        <p className="analysis-note">Report window <time dateTime={dataset.window_start_utc}>{timestamp(dataset.window_start_utc)}</time> to <time dateTime={dataset.window_end_utc}>{timestamp(dataset.window_end_utc)}</time>.</p>
        {dataset.recorded_samples === 0 &&
          <p className="reading-state empty" role="status">No recorded samples in this window.</p>}
        {dataset.truncated && <p className="reading-state empty" role="status">
          Analysis capped at the earliest {formatNumber(dataset.row_limit)} rows in this window. Select a shorter range to evaluate the full window.
        </p>}
        {dataset.recorded_samples > 0 && <>
          <div className="metrics-grid">
            <SummaryCard title="Recorded samples" icon={<Database />} value={formatNumber(dataset.recorded_samples)}
              detail={formatNumber(dataset.observed_samples) + ' usable timestamps'} />
            <SummaryCard title="Observation period" icon={<Clock3 />} value={dataset.earliest_utc ? duration(dataset.observation_seconds) : '—'}
              detail={dataset.earliest_utc ? duration(dataset.estimated_monitored_seconds) + ' estimated monitored' : 'No valid timestamps'} />
            <SummaryCard title="Valid data" icon={<ShieldCheck />} value={data.quality.valid_data_pct === null ? '—' : percent(data.quality.valid_data_pct)}
              detail={formatNumber(data.quality.valid_samples) + ' complete host samples'} />
            <SummaryCard title="Sampling coverage" icon={<RadioTower />} value={dataset.coverage_pct === null ? '—' : percent(dataset.coverage_pct)}
              detail={formatNumber(dataset.observed_samples) + ' observed / ' + formatNumber(dataset.expected_samples) + ' expected'} />
          </div>
          {dataset.earliest_utc && dataset.latest_utc && <p className="analysis-note">Recorded from {timestamp(dataset.earliest_utc)} to {timestamp(dataset.latest_utc)}. Coverage uses the span between these samples.</p>}
        </>}
      </>}
    </section>
    <DiagnosticsSection />
    <EvidenceIntegration refresh={refresh} />
    <WorkloadSection refresh={refresh} />
    <PreparationSection reading={preparation} />
    <BaselineSection refresh={refresh} />
    <IsolationSection refresh={refresh} />
    {data && <>
      <ReadinessSection readiness={data.readiness} />
      {data.dataset.recorded_samples > 0 && <>
        <FeaturesSection features={data.quality.features} />
        <TimingSection quality={data.quality} />
        <FlagsSection quality={data.quality} />
      </>}
    </>}
    <CollectorSection reading={collector} />
  </>
}
