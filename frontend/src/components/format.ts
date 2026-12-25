const utc = new Intl.DateTimeFormat('en-GB', {
  dateStyle: 'medium',
  timeStyle: 'medium',
  timeZone: 'UTC',
})
export const chartTime = new Intl.DateTimeFormat('en-GB', {
  hour: '2-digit', minute: '2-digit', second: '2-digit', timeZone: 'UTC',
})

export function timestamp(value: string) {
  return utc.format(new Date(value)) + ' UTC'
}

export function percent(value: number | null) {
  return value === null ? 'Unavailable' : value.toFixed(1) + '%'
}

export function bytes(value: number | null, unit: 'MiB' | 'GiB') {
  if (value === null) return 'Unavailable'
  return (value / (unit === 'MiB' ? 2 ** 20 : 2 ** 30)).toFixed(1) + ' ' + unit
}

export function rate(value: number | null) {
  if (value === null) return 'Unavailable'
  return (value / 1024).toLocaleString('en-GB', { maximumFractionDigits: 2 }) + ' KiB/s'
}

export function freshness(value: string, stale: boolean, interval: number | undefined, now: number) {
  const age = now - Date.parse(value)
  return stale || age < 0 || (interval !== undefined && age > interval * 3_000) ? 'Stale' : 'Current'
}

const labels: Record<string, string> = {
  cpu_warmup: 'CPU warming up',
  cpu_unavailable: 'CPU unavailable',
  ram_unavailable: 'Memory unavailable',
  disk_unavailable: 'Storage unavailable',
  network_warmup: 'Network warming up',
  network_unavailable: 'Network unavailable',
  network_counter_discontinuity: 'Network counters reset',
  processes_partial: 'Partial process measurements',
  processes_unavailable: 'Process measurements unavailable',
  process_cpu_partial: 'Partial process CPU measurements',
  invalid_quality_flags: 'Invalid stored quality flags',
  unknown_quality_flag: 'Unrecognized quality flag',
}

export function qualityLabel(flag: string) {
  return labels[flag] ?? flag.replaceAll('_', ' ')
}
