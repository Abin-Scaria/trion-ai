from pydantic import AwareDatetime, BaseModel


class ProcessSample(BaseModel):
    pid: int
    executable: str | None
    cpu_pct: float | None
    rss_bytes: int | None


class HostSample(BaseModel):
    timestamp_utc: AwareDatetime
    cpu_pct: float | None
    ram_pct: float | None
    ram_used_bytes: int | None
    ram_total_bytes: int | None
    disk_volume: str
    disk_used_bytes: int | None
    disk_total_bytes: int | None
    network_rx_bytes_per_sec: float | None
    network_tx_bytes_per_sec: float | None
    quality_flags: list[str]
