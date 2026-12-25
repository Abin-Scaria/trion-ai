import { Binary } from 'lucide-react'
import type { Telemetry } from '../hooks/useTelemetry'
import { bytes, percent } from './format'
import { ReadingState, SampleDetails } from './Status'

export function ProcessTable({ telemetry, preview = false }: { telemetry: Telemetry; preview?: boolean }) {
  const reading = telemetry.processes
  const data = reading.data
  const rows = data?.processes.slice(0, preview ? 5 : 10) ?? []
  return (
    <section className="section" aria-labelledby="top-processes">
      <div className="section-heading"><h2 id="top-processes">Top processes</h2></div>
      <ReadingState reading={reading} subject="process data" />
      {data && <>
        {rows.length === 0 ? <p className="reading-state empty" role="status">No process measurements in the latest sample.</p> :
          <div className="panel table-panel">
            <div className="table-scroll" role="region" tabIndex={0} aria-label="Process measurements">
              <table>
                <caption className="sr-only">Processes ordered by CPU and then RSS</caption>
                <thead>
                  <tr><th scope="col">Process</th><th scope="col">PID</th><th scope="col">CPU · 1 core</th><th scope="col">Memory · RSS</th></tr>
                </thead>
                <tbody>
                  {rows.map(row => <tr key={row.pid}>
                    <th scope="row"><span className="process-label"><Binary aria-hidden="true" />{row.executable ?? 'Unavailable'}</span></th>
                    <td>{row.pid}</td><td>{percent(row.cpu_pct)}</td><td>{bytes(row.rss_bytes, 'MiB')}</td>
                  </tr>)}
                </tbody>
              </table>
            </div>
            <p className="table-note">Process CPU is relative to one logical core and can exceed 100%. RSS is resident memory.{data.sample_interval_seconds && ` Process scans run every ${data.sample_interval_seconds} seconds or later.`}</p>
          </div>}
        <SampleDetails time={data.timestamp_utc} stale={data.stale} telemetry={telemetry}
          flags={data.quality_flags} cached={reading.kind === 'error'} interval={data.sample_interval_seconds} />
      </>}
    </section>
  )
}
