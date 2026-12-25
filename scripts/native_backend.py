"""Native host companion. Verify existing ownership and end owned services on pipe closure."""
import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from threading import Event, Thread

import psutil

from scripts.trion_launcher import ROOT, backend_ready, listening, wait_for


def verified_listener(port: int, database: Path) -> psutil.Process | None:
    """Refuse opaque port owners, different checkouts and different databases."""
    try:
        owners = {row.pid for row in psutil.net_connections(kind="tcp4")
                  if row.status == psutil.CONN_LISTEN and row.laddr == ("127.0.0.1", port)}
        if len(owners) != 1 or None in owners:
            return None
        process = psutil.Process(owners.pop())
        if Path(process.cwd()).resolve() != ROOT:
            return None
        args = process.cmdline()
        index = args.index("-m")
        if args[index + 1] not in {"backend", "scripts.native_backend", "scripts.trion_launcher"}:
            return None
        actual = Path(args[args.index("--database") + 1]) if "--database" in args else ROOT / "data/telemetry.sqlite3"
        if not actual.is_absolute():
            actual = ROOT / actual
        return process if actual.resolve() == database and backend_ready(port) else None
    except (psutil.Error, OSError, ValueError, IndexError):
        return None


def status(state: str, detail: str) -> None:
    print(json.dumps({"state": state, "detail": detail}), flush=True)


def manage(port: int, database: Path) -> int:
    stop = Event()

    def watch_host() -> None:
        try:
            os.read(sys.stdin.fileno(), 1)
        except (OSError, ValueError):
            pass
        finally:
            stop.set()
    if listening(port):
        process = verified_listener(port, database)
        if process is None:
            status("error", "The backend port is occupied by a service whose project and database could not be verified.")
            return 2
        Thread(target=watch_host, daemon=True).start()
        status("reused", "Reused a verified TRION backend. Exit leaves it running.")
        while not stop.wait(4):
            if not process.is_running() or not backend_ready(port):
                break
        return 0

    from backend.__main__ import configuration, local_server

    Thread(target=watch_host, daemon=True).start()
    server = local_server(*configuration(["--port", str(port), "--database", str(database)]))
    server.config.log_config = None
    logging.disable(logging.CRITICAL)
    worker = Thread(target=server.run, name="desktop-collector")
    worker.start()
    try:
        if not wait_for(lambda: stop.is_set() or not worker.is_alive() or backend_ready(port), 28) or not server.started:
            status("error", "The managed backend did not start. Verify the local database lock and Python dependencies.")
            return 2
        status("managed", "The desktop owns this backend. Exit requests a graceful shutdown.")
        while worker.is_alive() and not stop.wait(.5):
            pass
        return 0
    finally:
        server.should_exit = True
        worker.join()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("manage", "speak", "probe"))
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--database", type=Path, default=ROOT / "data/telemetry.sqlite3")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Select an unprivileged TCP port.")
    if args.mode == "probe":
        result = verified_listener(args.port, args.database.resolve())
        status("verified" if result else "unavailable", "Local ownership probe.")
    elif args.mode == "manage":
        sys.exit(manage(args.port, args.database.resolve()))
    else:
        from backend.windows_speech import SpeechSettings, WindowsSpeech

        payload = json.loads(sys.stdin.buffer.read(4096))
        text = payload["text"]
        volume = payload["volume"]
        if not isinstance(text, str) or not 1 <= len(text) <= 420 or type(volume) is not int or not 1 <= volume <= 100:
            parser.error("Invalid greeting.")
        asyncio.run(WindowsSpeech().synthesize(text, SpeechSettings(volume=volume)))


if __name__ == "__main__":
    main()
