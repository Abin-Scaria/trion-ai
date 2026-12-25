"""Authenticated persistence for locally generated experimental models."""
import hashlib
import hmac
import io
import json
import secrets
from contextlib import suppress
from importlib.metadata import version as library_version
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel

from backend.baselines import ArtifactUnavailable
from backend.ml_models import InventoryItem, ModelCandidate

MAX_METADATA = 2_000_000
MAX_ARTIFACT = 64 * 1024 * 1024
RECENT_LIMIT = 10


class Index(BaseModel):
    recent: list[InventoryItem]


def versions() -> dict[str, str]:
    return {name: library_version(name) for name in
            ("scikit-learn", "joblib", "numpy", "scipy", "threadpoolctl", "narwhals", "cloudpickle")}


def bounded_read(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        payload = stream.read(limit + 1)
    if len(payload) > limit:
        raise ArtifactUnavailable
    return payload


class ModelStore:
    def __init__(self, database: Path) -> None:
        self.directory = database.parent / (database.stem + "-isolation")
        self.key_path = database.parent / ("." + database.stem + "-isolation-key")

    def _key(self, *, create: bool = False) -> bytes:
        if create and not self.key_path.exists() and not (self.directory / "index.json").exists():
            try:
                with self.key_path.open("xb") as key:
                    key.write(secrets.token_bytes(32))
            except FileExistsError:
                pass
        value = bounded_read(self.key_path, 32)
        if len(value) != 32:
            raise ArtifactUnavailable
        return value

    def _seal(self, payload: str, *, create: bool = False) -> str:
        signature = hmac.digest(self._key(create=create), payload.encode("utf-8"), "sha256").hex()
        return json.dumps({"payload": payload, "mac": signature})

    def _open(self, raw: bytes) -> str:
        envelope = json.loads(raw)
        payload = envelope["payload"]
        supplied = envelope["mac"]
        if not isinstance(payload, str) or not isinstance(supplied, str):
            raise ArtifactUnavailable
        expected = hmac.digest(self._key(), payload.encode("utf-8"), "sha256").hex()
        if not hmac.compare_digest(expected, supplied):
            raise ArtifactUnavailable
        return payload

    def recent(self) -> list[InventoryItem]:
        try:
            raw = bounded_read(self.directory / "index.json", MAX_METADATA)
        except FileNotFoundError:
            return []
        except OSError as error:
            raise ArtifactUnavailable from error
        try:
            return Index.model_validate_json(self._open(raw)).recent[:RECENT_LIMIT]
        except (OSError, TypeError, KeyError, ValueError) as error:
            raise ArtifactUnavailable from error

    def read(self, version: UUID) -> ModelCandidate | None:
        try:
            raw = bounded_read(self.directory / f"{version}.json", MAX_METADATA)
        except FileNotFoundError:
            return None
        except OSError as error:
            raise ArtifactUnavailable from error
        try:
            candidate = ModelCandidate.model_validate_json(self._open(raw))
        except (OSError, TypeError, KeyError, ValueError) as error:
            raise ArtifactUnavailable from error
        if candidate.version != version:
            raise ArtifactUnavailable
        return candidate

    def latest(self) -> ModelCandidate | None:
        records = self.recent()
        if not records:
            return None
        candidate = self.read(records[0].version)
        if candidate is None:
            raise ArtifactUnavailable
        return candidate

    def write(self, candidate: ModelCandidate, bundle: object) -> ModelCandidate:
        import joblib

        identifier = str(candidate.version)
        binary = self.directory / f"{identifier}.joblib"
        manifest = self.directory / f"{identifier}.json"
        temporary = [path.with_name("." + path.name + ".tmp") for path in (
            binary, manifest, self.directory / f"index-{identifier}.json",
        )]
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            records = self.recent()
            if manifest.exists() or binary.exists():
                raise FileExistsError(identifier)
            joblib.dump(bundle, temporary[0], compress=3)
            checksum = hashlib.sha256(bounded_read(temporary[0], MAX_ARTIFACT)).hexdigest()
            candidate = candidate.model_copy(update={"artifact_checksum": checksum})
            temporary[1].write_text(self._seal(candidate.model_dump_json(), create=True), encoding="utf-8")
            records.insert(0, InventoryItem(
                version=candidate.version, created_at_utc=candidate.created_at_utc,
                evaluation_status=candidate.evaluation_status,
            ))
            temporary[2].write_text(self._seal(Index(recent=records[:RECENT_LIMIT]).model_dump_json()), encoding="utf-8")
            temporary[0].rename(binary)
            temporary[1].rename(manifest)
            temporary[2].replace(self.directory / "index.json")
            return candidate
        except OSError as error:
            raise ArtifactUnavailable from error
        finally:
            for path in temporary:
                with suppress(OSError):
                    path.unlink(missing_ok=True)

    def load_trusted(self, version: UUID):
        """Only authenticated manifests and checksum-matched local bytes reach Joblib."""
        import joblib

        from backend.ml_forest import ModelBundle

        candidate = self.read(version)
        if candidate is None or candidate.libraries != versions():
            raise ArtifactUnavailable
        try:
            binary = bounded_read(self.directory / f"{version}.joblib", MAX_ARTIFACT)
        except OSError as error:
            raise ArtifactUnavailable from error
        if not hmac.compare_digest(hashlib.sha256(binary).hexdigest(), candidate.artifact_checksum):
            raise ArtifactUnavailable
        bundle = joblib.load(io.BytesIO(binary))
        if (not isinstance(bundle, ModelBundle) or bundle.schema != candidate.source_schema
                or bundle.features != tuple(candidate.features)
                or bundle.forests.keys() != {item.context for item in candidate.profiles}):
            raise ArtifactUnavailable
        return bundle
