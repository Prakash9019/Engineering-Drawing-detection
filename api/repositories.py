"""Versioned repository interfaces and local SQLite/Filesystem adapters.

The local adapters keep today's recruiter demo runnable. Production backends can
implement these protocols with PostgreSQL, Redis/SQS and S3-compatible storage.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class JobRepository(Protocol):
    def create(self, job_id: str, workspace: Path, input_name: str,
               idempotency_key: str | None = None, owner_id: str = "local-demo",
               tenant_id: str = "local") -> tuple[dict, bool]: ...
    def get(self, job_id: str) -> dict | None: ...
    def list(self, limit: int = 25, owner_id: str | None = None) -> list[dict]: ...
    def claim_next(self, worker_id: str, lease_seconds: int = 900) -> dict | None: ...
    def heartbeat(self, job_id: str, worker_id: str, lease_seconds: int = 900,
                  lease_token: int | None = None) -> bool: ...
    def finish(self, job_id: str, worker_id: str, status: str,
               *args: Any, lease_token: int | None = None, **fields: Any) -> None: ...
    def event(self, job_id: str, event: str, **fields: Any) -> dict: ...
    def events_after(self, job_id: str, event_id: int = 0,
                     limit: int = 250) -> list[dict]: ...


@runtime_checkable
class ArtifactStore(Protocol):
    def save(self, key: str, source: Path) -> str: ...
    def resolve(self, key: str) -> Path: ...
    def delete(self, key: str) -> None: ...


class LocalFilesystemArtifactStore:
    """Private local workspace adapter; not shared/distributed object storage."""
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        target = (self.root / key).resolve()
        if self.root not in target.parents:
            raise ValueError("Artifact key escapes configured storage root.")
        return target

    def save(self, key: str, source: Path) -> str:
        import shutil
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        return key

    def resolve(self, key: str) -> Path:
        target = self._path(key)
        if not target.is_file():
            raise FileNotFoundError(key)
        return target

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


def build_job_repository(database: Path) -> JobRepository:
    """Build local adapter explicitly; production backend selection is not faked."""
    from api.store import JobStore
    return JobStore(database)


def build_artifact_store(root: Path) -> ArtifactStore:
    return LocalFilesystemArtifactStore(root)
