"""A local capability obtained from the owner account, never served by HTTP."""
import argparse
import hmac
import os
import re
import secrets
from pathlib import Path


def key_path(database: Path) -> Path:
    return database.with_name(database.name + ".memory.key")


def issue_key(database: Path) -> str:
    path = key_path(database)
    if not path.exists():
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "w", encoding="ascii") as key:
                key.write(secrets.token_urlsafe(32) + "\n")
    value = path.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", value):
        raise RuntimeError("The local System Memory owner key is invalid.")
    return value


def allowed(expected: str, given: str | None) -> bool:
    return bool(given and len(given) == len(expected) and given.isascii() and hmac.compare_digest(given, expected))


def main() -> None:
    parser = argparse.ArgumentParser(description="Read the running TRION instance's System Memory owner key.")
    parser.add_argument("--database", type=Path, default=Path(__file__).resolve().parent.parent / "data" / "telemetry.sqlite3")
    args = parser.parse_args()
    path = key_path(args.database)
    if not path.is_file():
        parser.error("Start the local TRION backend first.")
    print(path.read_text(encoding="ascii").strip())


if __name__ == "__main__":
    main()
