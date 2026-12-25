export interface HostSample {
  timestamp_utc: string
  cpu_pct: number | null
  ram_pct: number | null
  ram_used_bytes: number | null
  ram_total_bytes: number | null
  disk_volume: string
  disk_used_bytes: number | null
  disk_total_bytes: number | null
  network_rx_bytes_per_sec: number | null
  network_tx_bytes_per_sec: number | null
  quality_flags: string[]
}

export interface HealthReading {
  status: string
  last_sample_at_utc: string | null
  sample_interval_seconds: number
}

export interface LatestReading {
  sample: HostSample
  stale: boolean
}

export interface HistoryReading {
  samples: HostSample[]
  truncated: boolean
}

export interface ProcessSample {
  pid: number
  executable: string | null
  cpu_pct: number | null
  rss_bytes: number | null
}

export interface TopProcessesReading {
  sample_interval_seconds?: number
  timestamp_utc: string
  stale: boolean
  quality_flags: string[]
  processes: ProcessSample[]
}
