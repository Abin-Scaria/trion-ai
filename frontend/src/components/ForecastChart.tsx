import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { HorizonForecast, ResourceHistory } from '../api/forecasts'

const gib = 1024 ** 3
const timeFormat = new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', day: 'numeric', hour: '2-digit', minute: '2-digit' })

export default function ForecastChart({ resource, forecasts }: { resource: ResourceHistory; forecasts: HorizonForecast[] }) {
  const divisor = resource.unit === 'bytes' ? gib : 1
  const unit = resource.unit === 'bytes' ? 'GiB' : '%'
  type Datum = { stamp: number; observed?: number | null; forecast?: number; lower?: number; upper?: number }
  const rows = new Map<number, Datum>()
  for (const [index, point] of resource.points.entries()) {
    const stamp = Date.parse(point.timestamp_utc)
    const previous = resource.points[index - 1]
    if (previous && (point.segment !== previous.segment || stamp - Date.parse(previous.timestamp_utc) > resource.bucket_seconds * 1500)) {
      rows.set(stamp - 1, { stamp: stamp - 1, observed: null })
    }
    rows.set(stamp, { stamp, observed: point.value / divisor })
  }
  let hasIntervals = false
  for (const item of forecasts) {
    if (item.forecast_value == null || !item.target_utc) continue
    if (item.origin_utc) {
      const stamp = Date.parse(item.origin_utc)
      const point = rows.get(stamp)
      if (point?.observed != null) point.forecast = point.observed
    }
    const stamp = Date.parse(item.target_utc)
    hasIntervals ||= item.interval !== null
    rows.set(stamp, {
      stamp, forecast: item.forecast_value / divisor,
      lower: item.interval ? item.interval.lower / divisor : undefined,
      upper: item.interval ? item.interval.upper / divisor : undefined,
    })
  }
  const data = Array.from(rows.values()).sort((a, b) => a.stamp - b.stamp)
  if (!data.length) return <p className="reading-state empty">No completed observation buckets are available.</p>
  return <>
    <p className="analysis-note">UTC · {unit} · Solid observations · Dashed candidate horizons
      {hasIntervals && ' · Dotted empirical bounds'}</p>
    <div className="forecast-chart" role="img" aria-label={resource.resource + ' resource history and candidate forecast horizons in UTC'}>
      <ResponsiveContainer width="100%" height="100%" minWidth={0}>
        <LineChart data={data}>
          <CartesianGrid stroke="var(--border)" vertical={false} />
          <XAxis dataKey="stamp" type="number" domain={['dataMin', 'dataMax']} scale="time" minTickGap={28}
            tickFormatter={value => timeFormat.format(value)} stroke="var(--muted)" fontSize={11} />
          <YAxis domain={resource.unit === 'percent' ? [0, 100] : ['auto', 'auto']} stroke="var(--muted)" fontSize={11} width={48} />
          <Tooltip labelFormatter={value => timeFormat.format(Number(value)) + ' UTC'}
            formatter={value => [typeof value === 'number' ? value.toLocaleString('en-GB', { maximumFractionDigits: 2 }) + ' ' + unit : 'Unavailable']}
            contentStyle={{ background: 'var(--surface)', borderColor: 'var(--border)' }} />
          <Line type="linear" dataKey="observed" name="Observed" connectNulls={false} stroke="var(--brand)" strokeWidth={2}
            dot={data.length < 3} isAnimationActive={false} />
          <Line type="linear" dataKey="forecast" name="Candidate forecast" connectNulls={false} stroke="var(--brand-light, #fdba74)"
            strokeDasharray="6 4" dot={{ r: 3 }} isAnimationActive={false} />
          {hasIntervals && <>
            <Line type="linear" dataKey="lower" name="Empirical lower bound" connectNulls={false} stroke="var(--muted)"
              strokeDasharray="2 3" dot={{ r: 2 }} isAnimationActive={false} />
            <Line type="linear" dataKey="upper" name="Empirical upper bound" connectNulls={false} stroke="var(--muted)"
              strokeDasharray="2 3" dot={{ r: 2 }} isAnimationActive={false} />
          </>}
        </LineChart>
      </ResponsiveContainer>
    </div>
  </>
}
