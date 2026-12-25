"""Checksummed, immutable offline evaluation records."""
import hashlib
import json
from contextlib import suppress
from pathlib import Path
from uuid import UUID

from backend.baselines import ArtifactUnavailable
from backend.evaluation_models import EvaluationReport

MAX_ARTIFACT_BYTES = 1_000_000


def checksum(report: EvaluationReport) -> str:
    return hashlib.sha256(report.model_dump_json(exclude={"artifact_checksum"}).encode("utf-8")).hexdigest()


class EvaluationStore:
    def __init__(self, database: Path) -> None:
        self.directory = database.parent / (database.stem + "-evaluation")

    def latest(self) -> EvaluationReport | None:
        try:
            with (self.directory / "latest.json").open("rb") as stream:
                version = UUID(json.loads(stream.read(256))["version"])
        except FileNotFoundError:
            return None
        except (ValueError, OSError, TypeError, KeyError) as error:
            raise ArtifactUnavailable from error
        try:
            with (self.directory / f"{version}.json").open("rb") as stream:
                raw = stream.read(MAX_ARTIFACT_BYTES + 1)
            if len(raw) > MAX_ARTIFACT_BYTES:
                raise ArtifactUnavailable
            report = EvaluationReport.model_validate_json(raw)
            if report.version != version or report.artifact_checksum != checksum(report):
                raise ArtifactUnavailable
            return report
        except (ValueError, OSError) as error:
            raise ArtifactUnavailable from error

    def write(self, report: EvaluationReport) -> EvaluationReport:
        target = self.directory / f"{report.version}.json"
        temporary = self.directory / f".{report.version}.tmp"
        pointer = temporary.with_suffix(".pointer.tmp")
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            if target.exists():
                raise FileExistsError(target)
            report = report.model_copy(update={"artifact_checksum": checksum(report)})
            payload = report.model_dump_json().encode("utf-8")
            if len(payload) > MAX_ARTIFACT_BYTES:
                raise ArtifactUnavailable
            with temporary.open("xb") as stream:
                stream.write(payload)
            with pointer.open("x", encoding="utf-8") as stream:
                stream.write(json.dumps({"version": str(report.version)}))
            temporary.rename(target)
            pointer.replace(self.directory / "latest.json")
            return report
        except OSError as error:
            raise ArtifactUnavailable from error
        finally:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)
            with suppress(OSError):
                pointer.unlink(missing_ok=True)
