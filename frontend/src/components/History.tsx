import { useMemo } from 'react'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { HistoryMinutes } from '../api/telemetry'
import type { HistoryReading } from '../api/types'
import type { HostSample } from '../api/types'
import type { Reading } from '../hooks/useTelemetry'
import { chartTime } from './format'
import { ReadingState, Status } from './Status'

export function chartSamples(samples: HostSample[]) {
  return samples.map(sample => ({
    time: Date.parse(sample.timestamp_utc),
    cpu: sample.cpu_pct,
    ram: sample.ram_pct,
    download: sample.network_rx_bytes_per_sec === null ? null : sample.network_rx_bytes_per_sec / 1024,
    upload: sample.network_tx_bytes_per_sec === null ? null : sample.network_tx_bytes_per_sec / 1024,
    flagged: sample.quality_flags.some(flag => !flag.startsWith('process')),
  })).sort((a, b) => a.time - b.time)
}

type Point = ReturnType<typeof chartSamples>[number]
type Series = { key: 'cpu' | 'ram' | 'download' | 'upload'; label: string; color: string }

const usageSeries: Series[] = [
  { key: 'cpu', label: 'CPU', color: 'var(--brand)' },
  { key: 'ram', label: 'RAM', color: 'var(--chart-secondary)' },
]
const networkSeries: Series[] = [
  { key: 'download', label: 'Download', color: 'var(--brand)' },
  { key: 'upload', label: 'Upload', color: 'var(--chart-secondary)' },
]
const ranges: HistoryMinutes[] = [15, 30, 60]

function HistoryChart({ title, unit, points, series }: {
  title: string
  unit: '%' | 'KiB/s'
  points: Point[]
  series: Series[]
}) {
  const hasValues = points.some(point => series.some(line => point[line.key] !== null))
  const percentage = unit === '%'
  return (
    <article className="panel chart-panel" aria-label={title}>
      <div className="chart-heading">
        <h3>{title}</h3>
        <span className="chart-unit">{unit} · UTC</span>
      </div>
      <ul className="chart-legend" aria-label="Chart series">
        {series.map(line => <li key={line.key}><span style={{ background: line.color }} />{line.label}</li>)}
      </ul>
      {!hasValues ? <p className="reading-state empty">No measured values for this chart in the selected window.</p> :
        <div className="chart-canvas">
          <ResponsiveContainer width="100%" height="100%" minWidth={0} minHeight={0}>
            <LineChart data={points} accessibilityLayer title={title + ' (' + unit + ', UTC)'}
              margin={{ top: 8, right: 14, bottom: 4, left: 0 }}>
              <CartesianGrid stroke="var(--border)" vertical={false} strokeDasharray="3 4" />
              <XAxis dataKey="time" type="number" scale="time" domain={['dataMin', 'dataMax']}
                tickFormatter={value => chartTime.format(value)} minTickGap={22}
                tickLine={false} axisLine={false} tickMargin={10} tick={{ fill: 'var(--muted)' }} />
              <YAxis type="number" width={47} domain={percentage ? [0, 100] : [0, 'auto']}
                tickLine={false} axisLine={false} tickMargin={8} tick={{ fill: 'var(--muted)' }} />
              <Tooltip labelFormatter={value => chartTime.format(Number(value)) + ' UTC'}
                formatter={(value, name) => [Number(value).toFixed(2) + (percentage ? '%' : ' KiB/s'), name]}
                contentStyle={{ background: 'var(--surface)', borderColor: 'var(--border)', borderRadius: 6 }}
                itemStyle={{ color: 'var(--text)' }}
                isAnimationActive={false} />
              {series.map(line => <Line key={line.key} dataKey={line.key} name={line.label}
                stroke={line.color} strokeWidth={2} connectNulls={false} isAnimationActive={false}
                dot={({ cx, cy, index }) => {
                  const isolated = points[index - 1]?.[line.key] == null && points[index + 1]?.[line.key] == null
                  return isolated && Number.isFinite(cx) && Number.isFinite(cy) ? (
                    <circle key={index} cx={cx} cy={cy} r={2.5} fill={line.color} />
                  ) : null
                }} />)}
            </LineChart>
          </ResponsiveContainer>
        </div>}
    </article>
  )
}

export default function History({ history, minutes, setMinutes }: {
  history: Reading<HistoryReading>
  minutes: HistoryMinutes
  setMinutes: (value: HistoryMinutes) => void
}) {
  const points = useMemo(() => chartSamples(history.data?.samples ?? []), [history.data])
  return (
    <section className="section" aria-labelledby="history-title">
      <div className="section-heading">
        <h2 id="history-title">Performance history</h2>
        <div className="range-control" role="group" aria-label="History window">
          {ranges.map(range => <button key={range} type="button" aria-pressed={minutes === range}
            onClick={() => setMinutes(range)}>{range} min</button>)}
        </div>
      </div>
      <ReadingState reading={history} subject="history" />
      {history.data && (
        points.length === 0 ? <p className="reading-state empty" role="status">No samples in the selected window.</p> :
        <>
          <div className="chart-grid">
            <HistoryChart title="CPU & memory utilization" unit="%" points={points} series={usageSeries} />
            <HistoryChart title="Network throughput" unit="KiB/s" points={points} series={networkSeries} />
          </div>
          <div className="sample-details">
            <span>{points.length.toLocaleString('en-GB')} samples</span>
            {points.some(point => point.flagged) && <Status tone="warn">Includes flagged samples</Status>}
            {history.data.truncated && <Status tone="warn">Truncated · earliest 1,000 samples in this window</Status>}
          </div>
        </>
      )}
    </section>
  )
}
