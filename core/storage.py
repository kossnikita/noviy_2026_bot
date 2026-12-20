from __future__ import annotations

import logging
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Optional, Protocol

from core.env import get_env

logger = logging.getLogger("core.storage")

DEFAULT_S3_PRESIGN_TTL_SECONDS = 24 * 60 * 60


class StorageError(Exception):
    """Raised when a processed media file cannot be stored or removed."""


class StorageConfigError(StorageError):
    """Raised when storage configuration is missing or invalid."""


@dataclass(frozen=True)
class StoredFile:
    name: str
    url: str
    key: str


class MediaStorage(Protocol):
    def save(
        self,
        source_path: Path | str,
        name: str,
        *,
        content_type: str,
    ) -> StoredFile: ...

    def delete(self, name: str) -> None: ...

    def url_for(self, name: str) -> str: ...


def _validate_name(name: str) -> str:
    value = str(name or "")
    if (
        not value
        or value in {".", ".."}
        or "/" in value
        or "\\" in value
        or Path(value).name != value
    ):
        raise StorageError(f"invalid storage file name: {name!r}")
    return value


class LocalStorage:
    def __init__(
        self,
        photos_dir: Path | str,
        public_base_url: Optional[str] = None,
    ):
        self.photos_dir = Path(photos_dir)
        self.public_base_url = (
            str(public_base_url).rstrip("/") if public_base_url else ""
        )

    def url_for(self, name: str) -> str:
        safe_name = _validate_name(name)
        return f"{self.public_base_url}/media/{safe_name}"

    def save(
        self,
        source_path: Path | str,
        name: str,
        *,
        content_type: str,
    ) -> StoredFile:
        _ = content_type
        safe_name = _validate_name(name)
        try:
            self.photos_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StorageError(f"cannot create photos dir: {exc}") from exc
        dst_path = self.photos_dir / safe_name
        tmp_path: Optional[Path] = None
        try:
            fd, tmp_name = tempfile.mkstemp(
                dir=str(self.photos_dir),
                prefix=f".{safe_name}.",
                suffix=".tmp",
            )
            tmp_path = Path(tmp_name)
            with os.fdopen(fd, "wb") as out:
                with open(source_path, "rb") as src:
                    shutil.copyfileobj(src, out)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp_path, dst_path)
            tmp_path = None
        except OSError as exc:
            raise StorageError(f"failed to save {safe_name}: {exc}") from exc
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    logger.exception("Failed to remove temp file %s", tmp_path)
        return StoredFile(
            name=safe_name,
            url=self.url_for(safe_name),
            key=safe_name,
        )

    def delete(self, name: str) -> None:
        safe_name = _validate_name(name)
        try:
            (self.photos_dir / safe_name).unlink(missing_ok=True)
        except OSError as exc:
            raise StorageError(f"failed to delete {safe_name}: {exc}") from exc


@dataclass(frozen=True)
class S3Config:
    endpoint_url: str
    bucket: str
    access_key_id: str
    secret_access_key: str
    region: str
    public_base_url: str
    prefix: str = ""
    presign_ttl_seconds: int = DEFAULT_S3_PRESIGN_TTL_SECONDS


def _env_value(
    name: str, default: Optional[str], environ: Mapping[str, str]
) -> Optional[str]:
    raw = environ.get(name)
    if raw is None:
        return default
    value = raw.strip()
    return value if value else default


def load_s3_config(
    environ: Optional[Mapping[str, str]] = None,
) -> S3Config:
    env = os.environ if environ is None else environ
    values = {
        "endpoint_url": _env_value("S3_ENDPOINT_URL", None, env),
        "bucket": _env_value("S3_BUCKET", None, env),
        "access_key_id": _env_value("S3_ACCESS_KEY_ID", None, env),
        "secret_access_key": _env_value("S3_SECRET_ACCESS_KEY", None, env),
        "region": _env_value("S3_REGION", None, env),
        "public_base_url": _env_value("S3_PUBLIC_BASE_URL", None, env),
        "prefix": _env_value("S3_PREFIX", "", env) or "",
        "presign_ttl_seconds": _env_value(
            "S3_PRESIGN_TTL_SECONDS",
            _env_value(
                "S3_URL_TTL_SECONDS",
                str(DEFAULT_S3_PRESIGN_TTL_SECONDS),
                env,
            ),
            env,
        ),
    }
    missing = [
        env_name
        for env_name, key in (
            ("S3_ENDPOINT_URL", "endpoint_url"),
            ("S3_BUCKET", "bucket"),
            ("S3_ACCESS_KEY_ID", "access_key_id"),
            ("S3_SECRET_ACCESS_KEY", "secret_access_key"),
            ("S3_REGION", "region"),
            ("S3_PUBLIC_BASE_URL", "public_base_url"),
        )
        if not values[key]
    ]
    if missing:
        raise StorageConfigError(
            "STORAGE_BACKEND=s3 requires: " + ", ".join(missing)
        )
    try:
        presign_ttl_seconds = int(str(values["presign_ttl_seconds"]))
    except (TypeError, ValueError) as exc:
        raise StorageConfigError(
            "S3_PRESIGN_TTL_SECONDS must be a positive integer"
        ) from exc
    if presign_ttl_seconds <= 0:
        raise StorageConfigError(
            "S3_PRESIGN_TTL_SECONDS must be a positive integer"
        )
    return S3Config(
        endpoint_url=str(values["endpoint_url"]),
        bucket=str(values["bucket"]),
        access_key_id=str(values["access_key_id"]),
        secret_access_key=str(values["secret_access_key"]),
        region=str(values["region"]),
        public_base_url=str(values["public_base_url"]),
        prefix=str(values["prefix"] or "").strip("/"),
        presign_ttl_seconds=presign_ttl_seconds,
    )


class S3Storage:
    def __init__(
        self,
        *,
        client,
        bucket: str,
        prefix: str = "",
        public_base_url: str,
        presign_ttl_seconds: int = DEFAULT_S3_PRESIGN_TTL_SECONDS,
    ) -> None:
        if not bucket:
            raise StorageConfigError("S3 bucket is required")
        if not public_base_url:
            raise StorageConfigError("S3 public base URL is required")
        if int(presign_ttl_seconds) <= 0:
            raise StorageConfigError(
                "S3 presigned URL TTL must be positive"
            )
        self._client = client
        self.bucket = bucket
        self.prefix = str(prefix or "").strip("/")
        self.public_base_url = str(public_base_url).rstrip("/")
        self.presign_ttl_seconds = int(presign_ttl_seconds)

    def _key(self, name: str) -> str:
        safe_name = _validate_name(name)
        if self.prefix:
            return f"{self.prefix}/{safe_name}"
        return safe_name

    def url_for(self, name: str) -> str:
        key = self._key(name)
        try:
            return self._client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": key},
                ExpiresIn=self.presign_ttl_seconds,
            )
        except Exception as exc:
            raise StorageError(
                f"failed to generate presigned URL for {key}: {exc}"
            ) from exc

    def save(
        self,
        source_path: Path | str,
        name: str,
        *,
        content_type: str,
    ) -> StoredFile:
        safe_name = _validate_name(name)
        key = self._key(safe_name)
        try:
            with open(source_path, "rb") as body:
                self._client.put_object(
                    Bucket=self.bucket,
                    Key=key,
                    Body=body,
                    ContentType=content_type,
                )
        except StorageError:
            raise
        except Exception as exc:
            raise StorageError(f"failed to upload {key}: {exc}") from exc
        return StoredFile(
            name=safe_name,
            url=self.url_for(safe_name),
            key=key,
        )

    def delete(self, name: str) -> None:
        key = self._key(name)
        try:
            self._client.delete_object(Bucket=self.bucket, Key=key)
        except Exception as exc:
            raise StorageError(f"failed to delete {key}: {exc}") from exc


def _create_s3_client(cfg: S3Config):
    try:
        import boto3
        from botocore.config import Config as BotoConfig
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise StorageConfigError("boto3 is not installed") from exc
    config = BotoConfig(
        signature_version="s3v4",
        s3={"addressing_style": "path"},
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
    )
    return boto3.client(
        "s3",
        endpoint_url=cfg.endpoint_url,
        aws_access_key_id=cfg.access_key_id,
        aws_secret_access_key=cfg.secret_access_key,
        region_name=cfg.region,
        config=config,
    )


def build_storage_from_env(
    photos_dir: Optional[Path | str] = None,
    *,
    environ: Optional[Mapping[str, str]] = None,
    client_factory: Optional[Callable[[S3Config], object]] = None,
    local_storage_factory: Optional[Callable[[Path], MediaStorage]] = None,
) -> MediaStorage:
    env = os.environ if environ is None else environ
    backend = (_env_value("STORAGE_BACKEND", "local", env) or "local").lower()
    if backend == "local":
        raw_dir = (
            photos_dir
            if photos_dir is not None
            else (_env_value("PHOTOS_DIR", "/app/data/img", env) or "/app/data/img")
        )
        directory = Path(raw_dir)
        base_url = _env_value("PUBLIC_BASE_URL", None, env)
        if local_storage_factory is not None:
            try:
                return local_storage_factory(
                    directory, public_base_url=base_url
                )
            except TypeError:
                return local_storage_factory(directory)
        return LocalStorage(directory, public_base_url=base_url)
    if backend == "s3":
        cfg = load_s3_config(env)
        client = (
            client_factory(cfg)
            if client_factory is not None
            else _create_s3_client(cfg)
        )
        return S3Storage(
            client=client,
            bucket=cfg.bucket,
            prefix=cfg.prefix,
            public_base_url=cfg.public_base_url,
            presign_ttl_seconds=cfg.presign_ttl_seconds,
        )
    raise StorageConfigError(
        f"unsupported STORAGE_BACKEND={backend!r}; expected 'local' or 's3'"
    )


# Keep the helper accessible from core.storage as a short alias.
build_storage = build_storage_from_env

__all__ = [
    "DEFAULT_S3_PRESIGN_TTL_SECONDS",
    "LocalStorage",
    "MediaStorage",
    "S3Config",
    "S3Storage",
    "StorageConfigError",
    "StorageError",
    "StoredFile",
    "build_storage",
    "build_storage_from_env",
    "load_s3_config",
]
