"""Private object storage adapters (local filesystem and S3-compatible)."""

from abc import ABC, abstractmethod
from pathlib import Path

from app.core.config import Settings, get_settings
from app.core.errors import AppError


class StorageAdapter(ABC):
    """Abstract private media storage backend."""

    @abstractmethod
    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        """Store object bytes at key."""

    @abstractmethod
    def get_bytes(self, key: str) -> bytes:
        """Retrieve object bytes for key."""

    @abstractmethod
    def delete(self, key: str) -> None:
        """Delete object if it exists."""

    @abstractmethod
    def exists(self, key: str) -> bool:
        """Return True if object exists."""

    @abstractmethod
    def health_check(self) -> bool:
        """Verify storage backend is writable."""


class LocalStorageAdapter(StorageAdapter):
    """Private filesystem object storage outside public static web roots."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir.resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_safe(self, key: str) -> Path:
        clean = key.lstrip("/")
        target = (self.base_dir / clean).resolve()
        if not target.is_relative_to(self.base_dir):
            raise AppError(400, "INVALID_STORAGE_KEY", "Invalid storage reference.")
        return target

    def put_bytes(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> None:
        target = self._resolve_safe(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def get_bytes(self, key: str) -> bytes:
        target = self._resolve_safe(key)
        if not target.is_file():
            raise AppError(404, "MEDIA_NOT_FOUND", "Media object not found.")
        return target.read_bytes()

    def delete(self, key: str) -> None:
        target = self._resolve_safe(key)
        if target.is_file():
            target.unlink()

    def exists(self, key: str) -> bool:
        return self._resolve_safe(key).is_file()

    def health_check(self) -> bool:
        probe = self.base_dir / ".healthcheck"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True


class S3StorageAdapter(StorageAdapter):
    """Private S3 / MinIO compatible storage adapter."""

    def __init__(self, settings: Settings) -> None:
        import boto3  # Lazy import so local dev doesn't require boto3 unless S3 is enabled

        self.bucket = settings.object_bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url or None,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key_id,
            aws_secret_access_key=settings.s3_secret_access_key,
        )

    def put_bytes(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> None:
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )

    def get_bytes(self, key: str) -> bytes:
        try:
            resp = self.client.get_object(Bucket=self.bucket, Key=key)
            return resp["Body"].read()
        except Exception as exc:
            raise AppError(404, "MEDIA_NOT_FOUND", "Media object not found.") from exc

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False

    def health_check(self) -> bool:
        self.client.head_bucket(Bucket=self.bucket)
        return True


def get_storage_adapter(settings: Settings | None = None) -> StorageAdapter:
    """Return configured storage adapter."""
    cfg = settings or get_settings()
    if cfg.storage_backend == "s3":
        return S3StorageAdapter(cfg)
    return LocalStorageAdapter(cfg.resolved_local_storage_dir)
