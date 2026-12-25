import argparse
import os
from pathlib import Path

import uvicorn
from pydantic import ValidationError

from backend.api import DEFAULT_DATABASE, Settings, create_app
from backend.assistant_models import AssistantSettings
from backend.diagnostic_models import DiagnosticSettings
from backend.intelligence_models import ReadinessCriteria


def configuration(argv: list[str] | None = None) -> tuple[Settings, int]:
    parser = argparse.ArgumentParser(description="Run the TRION AI local telemetry service.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    parser.add_argument("--sample-interval-seconds", type=float, default=5)
    parser.add_argument("--process-interval-seconds", type=float, default=15)
    parser.add_argument("--retention-days", type=int, default=14)
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65_535:
        parser.error("--port must be between 1 and 65535")
    try:
        criteria = ReadinessCriteria.model_validate_json(os.environ.get("TRION_READINESS_CRITERIA", "{}"))
        diagnostics = DiagnosticSettings.model_validate_json(os.environ.get("TRION_DIAGNOSTIC_THRESHOLDS", "{}"))
        assistant = AssistantSettings(
            enabled=os.environ.get("TRION_ENABLE_GEMINI", "").strip().lower() in ("1", "true"),
            model=os.environ.get("TRION_GEMINI_MODEL", "gemini-3.5-flash-lite"),
            api_key=os.environ.get("TRION_GEMINI_API_KEY"),
        )
        settings = Settings(
            database_path=args.database,
            sample_interval_seconds=args.sample_interval_seconds,
            process_interval_seconds=args.process_interval_seconds,
            retention_days=args.retention_days,
            disk_volume=os.environ.get("SystemDrive", "") + "\\",
            readiness=criteria,
            diagnostics=diagnostics,
            assistant=assistant,
        )
    except ValidationError as error:
        # Environment values can contain secrets. Show fields and validation messages only.
        parser.error("; ".join(f"{'.'.join(map(str, item['loc']))}: {item['msg']}" for item in error.errors(
            include_input=False, include_context=False, include_url=False,
        )))
    return settings, args.port


def local_server(settings: Settings, port: int) -> uvicorn.Server:
    return uvicorn.Server(uvicorn.Config(create_app(settings), host="127.0.0.1", port=port, workers=1, access_log=False))


def main() -> None:
    try:
        local_server(*configuration()).run()
    except KeyboardInterrupt:
        pass  # Uvicorn finishes lifespan shutdown before propagating the signal.


if __name__ == "__main__":
    main()
