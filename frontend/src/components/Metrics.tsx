import { ArrowDown, ArrowUp, Cpu, HardDrive, MemoryStick, Network } from 'lucide-react'
import type { ReactNode } from 'react'
import type { HostSample } from '../api/types'
import type { Telemetry } from '../hooks/useTelemetry'
import { bytes, percent, rate } from './format'
import { ReadingState, SampleDetails } from './Status'

function Metric({ name, icon, value, detail, utilization }: {
  name: string
  icon: ReactNode
  value: string
  detail: string
  utilization?: number | null
}) {
  return (
    <article className="panel metric">
      <div className="metric-label"><span className="metric-icon">{icon}</span><h3>{name}</h3></div>
      <p className={'metric-value' + (value === 'Unavailable' || value === 'Warming up' ? ' metric-text' : '')}>{value}</p>
      <p className="metric-detail">{detail}</p>
      {utilization != null && (
        <div className="metric-track" aria-hidden="true">
          <div style={{ width: Math.max(0, Math.min(100, utilization)) + '%' }} />
        </div>
      )}
    </article>
  )
}

function NetworkMetric({ sample }: { sample: HostSample }) {
  const warming = sample.quality_flags.includes('network_warmup')
  return (
    <article className="panel metric">
      <div className="metric-label"><span className="metric-icon"><Network /></span><h3>Network</h3></div>
      <dl className="network-values">
        <div><dt><ArrowDown /> Download</dt><dd>{warming ? 'Warming up' : rate(sample.network_rx_bytes_per_sec)}</dd></div>
        <div><dt><ArrowUp /> Upload</dt><dd>{warming ? 'Warming up' : rate(sample.network_tx_bytes_per_sec)}</dd></div>
      </dl>
    </article>
  )
}

export function Metrics({ telemetry }: { telemetry: Telemetry }) {
  const { latest } = telemetry
  const sample = latest.data?.sample
  const used = sample?.disk_used_bytes ?? null
  const total = sample?.disk_total_bytes ?? null
  const available = used !== null && total !== null ? total - used : null
  const diskPct = used !== null && total !== null && total > 0 ? used / total * 100 : null

  return (
    <section aria-labelledby="host-metrics" className="section">
      <div className="section-heading"><h2 id="host-metrics">Host telemetry</h2></div>
      <ReadingState reading={latest} subject="host telemetry" />
      {sample && latest.data && <>
        <div className="metrics-grid">
          <Metric name="CPU utilization" icon={<Cpu />} utilization={sample.cpu_pct}
            value={sample.quality_flags.includes('cpu_warmup') ? 'Warming up' : percent(sample.cpu_pct)}
            detail="Across all logical cores" />
          <Metric name="Memory" icon={<MemoryStick />} value={percent(sample.ram_pct)}
            utilization={sample.ram_pct}
            detail={bytes(sample.ram_used_bytes, 'GiB') + ' used / ' + bytes(sample.ram_total_bytes, 'GiB') + ' total'} />
          <Metric name="System storage" icon={<HardDrive />} value={percent(diskPct)}
            utilization={diskPct}
            detail={sample.disk_volume + ' · ' + bytes(used, 'GiB') + ' used · ' + bytes(available, 'GiB') + ' available'} />
          <NetworkMetric sample={sample} />
        </div>
        <SampleDetails time={sample.timestamp_utc} stale={latest.data.stale} telemetry={telemetry}
          flags={sample.quality_flags.filter(flag => !flag.startsWith('process'))} cached={latest.kind === 'error'} />
      </>}
    </section>
  )
}
