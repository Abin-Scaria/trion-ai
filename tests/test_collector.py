from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import psutil

from agent.collector import WindowsCollector, executable_label

STAMP = datetime(2026, 12, 7, tzinfo=UTC)


def process(pid: int, created: float, cpu: float, name: str) -> SimpleNamespace:
    return SimpleNamespace(info={
        "pid": pid,
        "create_time": created,
        "cpu_times": SimpleNamespace(user=cpu, system=0),
        "memory_info": SimpleNamespace(rss=100 + pid),
        "name": name,
    })


def test_rates_warmup_reset_and_pid_reuse() -> None:
    telemetry = Mock()
    telemetry.cpu_percent.return_value = 12.5
    telemetry.virtual_memory.return_value = SimpleNamespace(percent=75, total=400, available=100)
    telemetry.disk_usage.return_value = SimpleNamespace(used=600, total=900)
    telemetry.net_io_counters.side_effect = [
        SimpleNamespace(bytes_recv=50, bytes_sent=100),
        SimpleNamespace(bytes_recv=150, bytes_sent=400),
        SimpleNamespace(bytes_recv=4, bytes_sent=9),
    ]
    telemetry.process_iter.side_effect = [
        [process(7, 1, 2, r"fixtures\App.exe")],
        [process(7, 1, 3, "App.exe"), process(0, 1, 100, "System Idle Process")],
        [process(7, 2, 8, "NewApp.exe")],
    ]
    elapsed = [0.0]
    collector = WindowsCollector("C:\\", telemetry=telemetry, clock=lambda: STAMP,
                                 monotonic=lambda: elapsed[0])

    first, first_processes = collector.collect()
    assert first.timestamp_utc == STAMP
    assert first.cpu_pct is None and first.network_rx_bytes_per_sec is None
    assert {"network_warmup", "cpu_warmup", "process_cpu_partial"} <= set(first.quality_flags)
    assert first_processes[0].executable == "App.exe"

    elapsed[0] = 5
    second, second_processes = collector.collect()
    assert second.quality_flags == []
    assert (second.cpu_pct, second.ram_used_bytes, second.disk_used_bytes) == (12.5, 300, 600)
    assert (second.network_rx_bytes_per_sec, second.network_tx_bytes_per_sec) == (20, 60)
    assert [entry.pid for entry in second_processes] == [7]
    assert second_processes[0].cpu_pct == 20
    telemetry.net_io_counters.assert_called_with(nowrap=False)

    elapsed[0] = 10
    third, third_processes = collector.collect()
    assert third.network_rx_bytes_per_sec is None and third.network_tx_bytes_per_sec is None
    assert "network_counter_discontinuity" in third.quality_flags
    assert third_processes[0].cpu_pct is None


def test_unavailable_sensors_and_access_denied_process() -> None:
    telemetry = Mock()
    telemetry.virtual_memory.side_effect = OSError
    telemetry.disk_usage.side_effect = OSError
    telemetry.cpu_percent.side_effect = NotImplementedError
    telemetry.net_io_counters.return_value = None
    inaccessible = SimpleNamespace(info=dict.fromkeys(
        ["name", "create_time", "cpu_times", "memory_info"]
    ) | {"pid": 1})

    def iterate():
        yield inaccessible
        yield process(2, 1, 0, "available.exe")
        raise psutil.AccessDenied(3)

    telemetry.process_iter.return_value = iterate()
    sample, processes = WindowsCollector("C:\\", telemetry=telemetry).collect()
    assert sample.cpu_pct is sample.ram_pct is sample.disk_used_bytes is None
    assert sample.network_rx_bytes_per_sec is None
    assert set(sample.quality_flags) == {
        "cpu_unavailable", "ram_unavailable", "disk_unavailable", "network_unavailable",
        "processes_partial", "process_cpu_partial",
    }
    assert [entry.pid for entry in processes] == [2]
    assert executable_label("f\nile.exe") == "f_ile.exe"
    assert executable_label(" . ") is None


def test_host_ticks_between_process_scans_do_not_relabel_process_data() -> None:
    telemetry = Mock()
    telemetry.cpu_percent.return_value = 20.0
    telemetry.virtual_memory.return_value = SimpleNamespace(percent=50, total=400, available=200)
    telemetry.disk_usage.return_value = SimpleNamespace(used=100, total=900)
    telemetry.net_io_counters.return_value = SimpleNamespace(bytes_recv=50, bytes_sent=100)
    telemetry.process_iter.side_effect = [
        [process(7, 1, 2, "App.exe")], [process(7, 1, 5, "App.exe")],
    ]
    clock = [0.0]
    collector = WindowsCollector("C:\\", telemetry=telemetry, clock=lambda: STAMP,
                                 monotonic=lambda: clock[0], process_interval_seconds=15)
    _, first = collector.collect()
    assert first[0].cpu_pct is None
    for clock[0] in (5, 10):
        sample, processes = collector.collect()
        assert sample.cpu_pct == 20 and processes is None
        assert not any(flag.startswith("process") for flag in sample.quality_flags)
    clock[0] = 15
    _, next_processes = collector.collect()
    assert next_processes[0].cpu_pct == 20
    assert telemetry.process_iter.call_count == 2
