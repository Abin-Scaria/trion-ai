"""Start missing loopback services and stop only instances owned by this launcher."""
import argparse
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from threading import Thread
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parent.parent


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


HTTP = build_opener(ProxyHandler({}), NoRedirects())


def url(port: int, path: str = "/") -> str:
    return f"http://127.0.0.1:{port}{path}"


def read(port: int, path: str) -> bytes:
    with HTTP.open(url(port, path), timeout=1) as response:
        return response.read(512_000)


def backend_ready(port: int) -> bool:
    try:
        return (json.loads(read(port, "/openapi.json"))["info"]["title"] == "TRION AI"
                and json.loads(read(port, "/health"))["status"] == "ok")
    except (OSError, URLError, ValueError, KeyError, TypeError):
        return False


def frontend_ready(port: int, backend: int) -> bool:
    try:
        if (b"<title>TRION AI</title>" not in read(port, "/")
                or json.loads(read(port, "/api/v1/assistant/config"))["local_available"] is not True):
            return False
        before = json.loads(read(backend, "/health"))
        proxied = json.loads(read(port, "/health"))
        return proxied == before or proxied == json.loads(read(backend, "/health"))
    except (OSError, URLError, ValueError, KeyError, TypeError):
        return False


def listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=.4):
            return True
    except OSError:
        return False


def wait_for(check, seconds: float) -> bool:
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        if check():
            return True
        sleep(.25)
    return False


def managed_stop(state: Path) -> None:
    marker = state / "active.json"
    try:
        token = json.loads(marker.read_text(encoding="utf-8"))["token"]
    except FileNotFoundError:
        print("No launcher-managed service is registered for these ports. Existing processes are untouched.")
        return
    if not isinstance(token, str) or len(token) != 32 or not all(c in "0123456789abcdef" for c in token):
        raise RuntimeError("Invalid launcher state. No process was stopped.")
    signal = state / ("stop-" + token)
    signal.touch()
    if not wait_for(lambda: not marker.exists() or not signal.exists(), 30):
        raise RuntimeError("The managed service did not acknowledge shutdown. No process was force-stopped.")
    print("Launcher-managed services stopped. Reused services were left running.")


def supervise(args, state: Path) -> None:
    from backend.__main__ import configuration, local_server
    from backend.sampling import collector_lock

    with collector_lock(state / "supervisor"):
        marker = state / "active.json"
        token = args.token
        signal = state / ("stop-" + token)
        temporary = state / "active.tmp"
        temporary.write_text(json.dumps({"token": token, "database": args.database}), encoding="utf-8")
        temporary.replace(marker)
        thread = server = frontend = None
        try:
            if not backend_ready(args.backend_port):
                if listening(args.backend_port):
                    raise RuntimeError("The backend port is occupied or unhealthy.")
                cli = ["--port", str(args.backend_port)]
                if args.database:
                    cli.extend(["--database", args.database])
                server = local_server(*configuration(cli))
                thread = Thread(target=server.run, name="trion-backend")
                thread.start()
                if not wait_for(lambda: backend_ready(args.backend_port), 40):
                    raise RuntimeError("Backend did not start. A database lock or unavailable port may be responsible.")
            if not frontend_ready(args.frontend_port, args.backend_port):
                if listening(args.frontend_port):
                    raise RuntimeError("The frontend port is occupied or its TRION proxy is unhealthy.")
                node = shutil.which("node.exe")
                vite = ROOT / "frontend" / "node_modules" / "vite" / "bin" / "vite.js"
                if not node or not vite.is_file():
                    raise RuntimeError("Node.js or project-local Vite is missing. Run setup.ps1.")
                env = os.environ.copy()
                for key in ("TRION_GEMINI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
                    env.pop(key, None)
                env["TRION_BACKEND_PORT"] = str(args.backend_port)
                frontend = subprocess.Popen([node, str(vite), "--port", str(args.frontend_port)],
                                            cwd=ROOT / "frontend", env=env)
            while not signal.exists() and (thread is None or thread.is_alive()) and (
                frontend is None or frontend.poll() is None
            ):
                sleep(.25)
        finally:
            if server is not None:
                server.should_exit = True
            try:
                if frontend is not None and frontend.poll() is None:
                    frontend.terminate()  # Only the Vite child created and retained by this supervisor.
                    frontend.wait(timeout=10)
            finally:
                if thread is not None:
                    thread.join()
                marker.unlink(missing_ok=True)
                signal.unlink(missing_ok=True)


def start(args, state: Path) -> None:
    def ready() -> bool:
        return backend_ready(args.backend_port) and frontend_ready(args.frontend_port, args.backend_port)

    if args.database and (listening(args.backend_port) or listening(args.frontend_port)):
        marker = state / "active.json"
        if not marker.exists() or json.loads(marker.read_text(encoding="utf-8")).get("database") != args.database:
            raise RuntimeError("Use free loopback ports for a different database.")
    if not ready():
        state.mkdir(parents=True, exist_ok=True)
        token = secrets.token_hex(16)
        launch = [sys.executable, "-m", "scripts.trion_launcher", "supervise",
                  "--backend-port", str(args.backend_port), "--frontend-port", str(args.frontend_port),
                  "--token", token]
        if args.database:
            launch.extend(["--database", args.database])
        with (state / "launcher.log").open("ab") as log:
            worker = subprocess.Popen(launch, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log,
                                      stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        if not wait_for(lambda: ready() or worker.poll() is not None, 75) or not ready():
            if worker.poll() is None:
                (state / ("stop-" + token)).touch()
            raise RuntimeError(f"TRION services are unavailable. Inspect {state / 'launcher.log'}.")
    else:
        print("Reusing healthy TRION services.")
    address = url(args.frontend_port)
    print("TRION dashboard " + address)
    if not args.no_browser:
        os.startfile(address)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("start", "stop", "supervise"))
    parser.add_argument("--backend-port", type=int, default=8000)
    parser.add_argument("--frontend-port", type=int, choices=(5173, 4173), default=5173)
    parser.add_argument("--database")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--token", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not 1024 <= args.backend_port <= 65535 or args.backend_port == args.frontend_port:
        parser.error("Choose a separate backend port from 1024 through 65535.")
    if args.mode == "supervise" and (not args.token or len(args.token) != 32
                                     or any(c not in "0123456789abcdef" for c in args.token)):
        parser.error("The supervisor requires a launcher-generated token.")
    state = ROOT / "data" / "launcher" / f"{args.backend_port}-{args.frontend_port}"
    try:
        if args.mode == "stop":
            managed_stop(state)
        elif args.mode == "start":
            start(args, state)
        else:
            supervise(args, state)
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
