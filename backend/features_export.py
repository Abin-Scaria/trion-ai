"""Explicit local JSONL export for later evaluation. No preprocessing or model fitting."""
import argparse
import json
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from agent.collector import utc_now
from backend.api import DEFAULT_DATABASE
from backend.features import DEFAULT_WINDOWS, FEATURE_SCHEMA, feature_units, validate_windows
from backend.preparation import dataset_rows, read_source
from backend.storage import SQLiteRepository


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", choices=range(1, 15), type=int, default=1, metavar="1–14")
    parser.add_argument("--window", action="append", type=int)
    parser.add_argument("--sample-interval-seconds", type=float, default=5)
    args = parser.parse_args()
    try:
        windows = validate_windows(args.window or DEFAULT_WINDOWS)
        if not 1 <= args.sample_interval_seconds <= 3600:
            raise ValueError("Sample interval must be between 1 and 3600 seconds.")
    except ValueError as error:
        parser.error(str(error))
    end = utc_now()
    source = read_source(SQLiteRepository(DEFAULT_DATABASE), end - timedelta(days=args.days), end)
    if not source.observations or source.truncated:
        parser.error("Export requires recorded samples and a complete window. Select a shorter or populated range.")
    export_id = uuid4().hex
    target = DEFAULT_DATABASE.parent / f"features-{export_id}.jsonl"
    pending = target.with_suffix(".tmp")
    try:
        with pending.open("x", encoding="utf-8") as output:
            header = {"schema_version": FEATURE_SCHEMA, "windows_seconds": windows, "units": feature_units(windows),
                      "start_utc": source.start.isoformat(), "end_utc": source.end.isoformat(),
                      "sample_interval_seconds": args.sample_interval_seconds}
            output.write(json.dumps(header, allow_nan=False) + "\n")
            for row in dataset_rows(source, windows, args.sample_interval_seconds):
                values = asdict(row)
                values["timestamp_utc"] = row.timestamp_utc.isoformat()
                output.write(json.dumps(values, allow_nan=False) + "\n")
        pending.rename(target)
    finally:
        pending.unlink(missing_ok=True)
    print(f"Exported {len(source.observations):,} rows to {target.name} under data/.")


if __name__ == "__main__":
    main()
