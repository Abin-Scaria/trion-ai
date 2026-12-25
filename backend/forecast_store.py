"""Versioned, bounded local JSON forecast artifacts."""
import hashlib
import json
from contextlib import suppress
from pathlib import Path
from uuid import UUID

from backend.baselines import ArtifactUnavailable
from backend.forecast_models import ForecastCandidate

MAX_ARTIFACT = 2_000_000


def checksum(candidate: ForecastCandidate) -> str:
    return hashlib.sha256(candidate.model_dump_json(exclude={"artifact_checksum"}).encode("utf-8")).hexdigest()


class ForecastStore:
    def __init__(self, database: Path) -> None:
        self.directory = database.parent / (database.stem + "-forecasts")

    def read(self, version: UUID) -> ForecastCandidate | None:
        try:
            with (self.directory / f"{version}.json").open("rb") as stream:
                raw = stream.read(MAX_ARTIFACT + 1)
            if len(raw) > MAX_ARTIFACT:
                raise ArtifactUnavailable
            candidate = ForecastCandidate.model_validate_json(raw)
            if candidate.version != version or checksum(candidate) != candidate.artifact_checksum:
                raise ArtifactUnavailable
            return candidate
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as error:
            raise ArtifactUnavailable from error

    def latest(self) -> ForecastCandidate | None:
        try:
            with (self.directory / "latest.json").open("rb") as stream:
                payload = stream.read(256)
            version = UUID(json.loads(payload)["version"])
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise ArtifactUnavailable from error
        candidate = self.read(version)
        if candidate is None:
            raise ArtifactUnavailable
        return candidate

    def write(self, candidate: ForecastCandidate) -> ForecastCandidate:
        artifact = self.directory / f"{candidate.version}.json"
        staging = artifact.with_suffix(".tmp")
        pointer = artifact.with_suffix(".pointer.tmp")
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            if artifact.exists():
                raise FileExistsError(artifact)
            candidate = candidate.model_copy(update={"artifact_checksum": checksum(candidate)})
            payload = candidate.model_dump_json()
            if len(payload.encode("utf-8")) > MAX_ARTIFACT:
                raise ArtifactUnavailable
            with staging.open("x", encoding="utf-8") as stream:
                stream.write(payload)
            with pointer.open("x", encoding="utf-8") as stream:
                stream.write(json.dumps({"version": str(candidate.version)}))
            staging.rename(artifact)
            pointer.replace(self.directory / "latest.json")
            return candidate
        except OSError as error:
            raise ArtifactUnavailable from error
        finally:
            for path in (staging, pointer):
                with suppress(OSError):
                    path.unlink(missing_ok=True)
