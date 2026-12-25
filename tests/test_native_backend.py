import io
import json
from types import SimpleNamespace

import psutil

from scripts import native_backend


def test_native_reuse_requires_loopback_pid_checkout_database_and_health(monkeypatch, database_path):
    database = database_path.resolve()
    tmp_path = database.parent
    process = SimpleNamespace(
        cwd=lambda: str(native_backend.ROOT),
        cmdline=lambda: ["python.exe", "-m", "backend", "--database", str(database)],
    )
    listener = SimpleNamespace(pid=833, status=psutil.CONN_LISTEN, laddr=("127.0.0.1", 8000))
    monkeypatch.setattr(psutil, "net_connections", lambda kind: [listener])
    monkeypatch.setattr(psutil, "Process", lambda pid: process)
    monkeypatch.setattr(native_backend, "backend_ready", lambda port: True)

    assert native_backend.verified_listener(8000, database) is process
    assert native_backend.verified_listener(8000, tmp_path / "other.sqlite3") is None
    process.cwd = lambda: str(tmp_path)
    assert native_backend.verified_listener(8000, database) is None
    process.cwd = lambda: str(native_backend.ROOT)
    process.cmdline = lambda: ["python.exe", "-m", "unrelated", "--database", str(database)]
    assert native_backend.verified_listener(8000, database) is None
    process.cmdline = lambda: ["python.exe", "-m", "backend", "--database", str(database)]
    monkeypatch.setattr(native_backend, "backend_ready", lambda port: False)
    assert native_backend.verified_listener(8000, database) is None
    listener.laddr = ("0.0.0.0", 8000)
    assert native_backend.verified_listener(8000, database) is None


def test_native_backend_refuses_unverified_occupied_port(monkeypatch, database_path, capsys):
    monkeypatch.setattr(native_backend.sys, "stdin", io.TextIOWrapper(io.BytesIO()))
    monkeypatch.setattr(native_backend, "listening", lambda port: True)
    monkeypatch.setattr(native_backend, "verified_listener", lambda port, database: None)
    assert native_backend.manage(8000, database_path) == 2
    assert json.loads(capsys.readouterr().out)["state"] == "error"
