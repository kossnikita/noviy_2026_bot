from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from core.constants import LockKey
from core.db import Db
from core.errors import ServiceError
from core.media_processing import (
    MediaError,
    MediaPathError,
    MediaProcessor,
    MediaRejected,
    ProcessedMedia,
)
from core.models import Blacklist, Photo, User
from core.services.common import normalize_username
from core.services.td import TdService, parse_face_caption
from core.sqlutil import insert_and_return_scalar
from core.storage import (
    MediaStorage,
    S3Storage,
    build_storage_from_env,
)

logger = logging.getLogger("core.services.photos")

# ---------------------------------------------------------------------------
# Photos
# ---------------------------------------------------------------------------


def sanitize_photo_filename(name: str) -> str:
    base = Path(name or "").name.strip()
    if not base:
        base = "photo"
    cleaned = []
    for ch in base:
        if ch.isalnum() or ch in {"-", "_", "."}:
            cleaned.append(ch)
        else:
            cleaned.append("_")
    out = "".join(cleaned).strip("._")
    return out or "photo"


@dataclass
class MediaImportItem:
    file_path: str
    file_unique_id: Optional[str] = None
    media_type: str = "photo"
    chat_id: Optional[int] = None
    message_id: Optional[int] = None
    caption: Optional[str] = None
    message_date: Optional[datetime] = None
    media_group_id: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    duration: Optional[float] = None
    author_name: Optional[str] = None
    author_username: Optional[str] = None


def generate_public_id() -> str:
    return f"m_{secrets.token_hex(6)}"


@dataclass
class MediaImportResult:
    created: bool
    photo: Optional[Photo] = None
    error: Optional[str] = None
    message_id: Optional[int] = None
    file_unique_id: Optional[str] = None
    media_type: Optional[str] = None


# Convenient aliases for callers that import shorter names.
MediaItem = MediaImportItem
ImportResult = MediaImportResult


def _coerce_import_item(raw: Any) -> MediaImportItem:
    if isinstance(raw, MediaImportItem):
        return raw
    if isinstance(raw, Mapping):
        getter = raw.get
    else:
        def getter(key, default=None):
            return getattr(raw, key, default)
    return MediaImportItem(
        file_path=str(getter("file_path", "") or ""),
        file_unique_id=getter("file_unique_id", None),
        media_type=str(getter("media_type", "photo") or "photo"),
        chat_id=getter("chat_id", None),
        message_id=getter("message_id", None),
        caption=getter("caption", None),
        message_date=getter("message_date", None),
        media_group_id=getter("media_group_id", None),
        width=getter("width", None),
        height=getter("height", None),
        duration=getter("duration", None),
        author_name=getter("author_name", None),
        author_username=getter("author_username", None),
    )


def _normalize_message_date(
    value: Optional[datetime],
) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


class PhotoService:
    def __init__(
        self,
        db: Db,
        photos_dir: Optional[Path | str] = None,
        *,
        storage: Optional[MediaStorage] = None,
        processor: Optional[MediaProcessor] = None,
        local_data_dir: Optional[Path | str] = None,
        td: Optional[TdService] = None,
    ):
        self.db = db
        self._photos_dir_override = (
            Path(photos_dir) if photos_dir is not None else None
        )
        self._storage_override = storage
        self._storage_cache: Optional[MediaStorage] = None
        self._processor_override = processor
        self._processor_cache: Optional[MediaProcessor] = None
        self._local_data_dir_override = (
            Path(local_data_dir) if local_data_dir is not None else None
        )
        self._td = td if td is not None else TdService(db)

    def photos_dir(self) -> Path:
        if self._photos_dir_override is not None:
            return self._photos_dir_override
        raw = (os.environ.get("PHOTOS_DIR") or "/app/data/img").strip()
        return Path(raw)

    def local_data_dir(self) -> Path:
        if self._local_data_dir_override is not None:
            return self._local_data_dir_override
        raw = (
            os.environ.get("TELEGRAM_LOCAL_DATA_DIR")
            or "/app/data/telegram-bot-api"
        ).strip()
        return Path(raw)

    def _get_storage(self) -> MediaStorage:
        if self._storage_override is not None:
            return self._storage_override
        if self._storage_cache is None:
            self._storage_cache = build_storage_from_env(
                self._photos_dir_override
            )
        return self._storage_cache

    def media_url(self, name: str) -> str:
        return self._get_storage().url_for(name)

    def _refresh_photo_url(self, photo: Photo) -> Photo:
        if not photo.public_id:
            return photo
        try:
            storage = self._get_storage()
        except Exception:
            logger.exception(
                "Failed to resolve media storage for photo id=%s",
                getattr(photo, "id", None),
            )
            return photo
        if not isinstance(storage, S3Storage):
            return photo
        try:
            photo.url = storage.url_for(photo.name)
        except Exception:
            logger.exception(
                "Failed to refresh signed media URL id=%s",
                getattr(photo, "id", None),
            )
        return photo

    def _get_processor(self) -> MediaProcessor:
        if self._processor_override is not None:
            return self._processor_override
        if self._processor_cache is None:
            self._processor_cache = MediaProcessor()
        return self._processor_cache

    def _resolve_cache_file(self, raw_path: str) -> Path:
        if not raw_path or not str(raw_path).strip():
            raise MediaPathError("file_path is empty")
        path = Path(str(raw_path))
        if not path.is_absolute():
            raise MediaPathError(
                f"file_path must be absolute: {raw_path!r}"
            )
        try:
            resolved = path.resolve(strict=True)
        except FileNotFoundError as exc:
            raise MediaPathError(
                f"media file does not exist: {raw_path!r}"
            ) from exc
        except OSError as exc:
            raise MediaPathError(
                f"cannot resolve media path: {exc}"
            ) from exc
        base = self.local_data_dir().resolve()
        if not resolved.is_relative_to(base):
            raise MediaPathError(
                "file_path is outside TELEGRAM_LOCAL_DATA_DIR"
            )
        if not resolved.is_file():
            raise MediaPathError("file_path is not a regular file")
        return resolved

    def _find_by_unique_id(self, unique_id: str) -> Optional[Photo]:
        with self.db.session() as s:
            return s.scalar(
                select(Photo).where(Photo.file_unique_id == unique_id)
            )

    def _find_by_name(self, name: str) -> Optional[Photo]:
        with self.db.session() as s:
            return s.scalar(select(Photo).where(Photo.name == name))

    def _is_author_banned(
        self, added_by: int, author_username: Optional[str]
    ) -> bool:
        with self.db.session() as s:
            user = s.get(User, int(added_by))
            if user is not None and user.is_blacklisted:
                return True
            norm = normalize_username(author_username)
            if norm and s.get(Blacklist, norm) is not None:
                return True
            return False

    def _cleanup_stored_file(
        self,
        storage: MediaStorage,
        name: str,
        unique_id: Optional[str],
        lock_key: str,
    ) -> None:
        def _is_referenced(s: Session) -> bool:
            if unique_id:
                stmt = select(Photo.id).where(
                    or_(
                        Photo.name == name,
                        Photo.file_unique_id == unique_id,
                    )
                )
            else:
                stmt = select(Photo.id).where(Photo.name == name)
            return s.scalar(stmt) is not None

        try:
            referenced = self.db.run_tx(
                _is_referenced, keys=(lock_key,), retries=2
            )
        except Exception:
            logger.exception(
                "Failed to check stored media reference name=%s", name
            )
            return
        if referenced:
            return
        try:
            storage.delete(name)
        except Exception:
            logger.exception("Failed to delete stored media name=%s", name)

    def import_media(
        self,
        items: Sequence[MediaImportItem | Mapping[str, Any]],
        *,
        added_by: int,
        media_group_id: Optional[str] = None,
    ) -> list[MediaImportResult]:
        results: list[MediaImportResult] = []
        for raw_item in items:
            item = _coerce_import_item(raw_item)
            results.append(
                self._import_media_item(
                    item,
                    added_by=added_by,
                    media_group_id=media_group_id,
                )
            )
        return results

    def _import_media_item(
        self,
        item: MediaImportItem,
        *,
        added_by: int,
        media_group_id: Optional[str],
    ) -> MediaImportResult:
        unique_id_raw = str(item.file_unique_id or "").strip()
        unique_id = unique_id_raw or None
        result_kwargs: dict[str, Any] = {
            "message_id": item.message_id,
            "file_unique_id": unique_id,
            "media_type": item.media_type,
        }
        resolved: Optional[Path] = None
        try:
            resolved = self._resolve_cache_file(str(item.file_path or ""))
        except Exception as exc:
            logger.warning(
                "Rejected media path message_id=%s: %s",
                item.message_id,
                exc,
            )
            return MediaImportResult(
                created=False,
                error=str(exc) or exc.__class__.__name__,
                **result_kwargs,
            )

        saved_name: Optional[str] = None
        storage: Optional[MediaStorage] = None
        lock_key = (
            f"photo:{unique_id}"
            if unique_id
            else f"photo-name:{item.media_type}:{item.chat_id}:{item.message_id}"
        )
        try:
            if self._is_author_banned(added_by, item.author_username):
                raise MediaRejected("author is blacklisted")
            if unique_id:
                existing = self._find_by_unique_id(unique_id)
                if existing is not None:
                    logger.info(
                        "Media duplicate file_unique_id=%s id=%s",
                        unique_id,
                        existing.id,
                    )
                    return MediaImportResult(
                        created=False,
                        photo=self._refresh_photo_url(existing),
                        **result_kwargs,
                    )

            with tempfile.TemporaryDirectory(
                prefix="media-import-"
            ) as tmp_dir:
                processed: ProcessedMedia = self._get_processor().process(
                    resolved,
                    item.media_type,
                    Path(tmp_dir),
                )
                extension = processed.extension or (
                    "jpg" if item.media_type == "photo" else "mp4"
                )
                public_id = generate_public_id()
                name = f"{public_id}.{extension}"

                if self._find_by_name(name) is not None:
                    raise ServiceError(409, "Photo already exists")

                storage = self._get_storage()
                stored = storage.save(
                    processed.path,
                    name,
                    content_type=processed.mime_type,
                )
                saved_name = stored.name

                face_tags, person = parse_face_caption(item.caption)
                tags = list(face_tags)
                if item.media_type == "video_note":
                    tags.append("circle")

                effective_group = item.media_group_id or media_group_id
                values = {
                    "name": stored.name,
                    "url": stored.url,
                    "added_by": int(added_by),
                    "file_unique_id": unique_id,
                    "media_type": item.media_type,
                    "mime_type": processed.mime_type,
                    "width": processed.width,
                    "height": processed.height,
                    "duration": processed.duration,
                    "source_duration": processed.source_duration,
                    "fps": processed.fps,
                    "file_size": processed.file_size,
                    "sha256": processed.sha256,
                    "media_group_id": effective_group,
                    "chat_id": item.chat_id,
                    "message_id": item.message_id,
                    "caption": item.caption,
                    "message_date": _normalize_message_date(
                        item.message_date
                    ),
                    "public_id": public_id,
                    "tags_json": json.dumps(tags, ensure_ascii=False),
                    "person": person,
                }

                def _impl(s: Session) -> tuple[Photo, bool]:
                    if unique_id:
                        existing = s.scalar(
                            select(Photo).where(
                                Photo.file_unique_id == unique_id
                            )
                        )
                        if existing is not None:
                            return existing, False
                    row_id = insert_and_return_scalar(
                        s,
                        Photo,
                        values,
                        column=Photo.id,
                        index_elements=None,
                    )
                    if row_id is None:
                        if unique_id:
                            existing = s.scalar(
                                select(Photo).where(
                                    Photo.file_unique_id == unique_id
                                )
                            )
                            if existing is not None:
                                return existing, False
                        author = s.scalar(
                            select(Photo).where(Photo.name == stored.name)
                        )
                        if author is not None:
                            raise ServiceError(409, "Photo already exists")
                        raise ServiceError(409, "Photo conflict")
                    row = s.get(Photo, row_id)
                    if row is None:
                        raise ServiceError(500, "Failed to create photo")
                    self._td.emit_media_new_in_tx(
                        s,
                        photo=row,
                        url=stored.url,
                        author_name=item.author_name,
                        author_username=item.author_username,
                        tags=tags,
                        person=person,
                        created_at=item.message_date,
                    )
                    return row, True

                row, created = self.db.run_tx(
                    _impl,
                    keys=(lock_key, LockKey.TD_EVENTS.value),
                    retries=3,
                )
                if not created:
                    if row.name != stored.name:
                        try:
                            storage.delete(stored.name)
                        except Exception:
                            logger.exception(
                                "Failed to delete duplicate stored media %s",
                                stored.name,
                            )
                    saved_name = None
                    return MediaImportResult(
                        created=False,
                        photo=self._refresh_photo_url(row),
                        **result_kwargs,
                    )

                saved_name = None
                self._td.notify_event()
                logger.info(
                    "Imported media id=%s name=%s type=%s",
                    row.id,
                    row.name,
                    row.media_type,
                )
                return MediaImportResult(
                    created=True,
                    photo=self._refresh_photo_url(row),
                    **result_kwargs,
                )
        except MediaError as exc:
            logger.warning(
                "Media import rejected message_id=%s: %s",
                item.message_id,
                exc,
            )
            error_text = str(exc) or exc.__class__.__name__
        except Exception as exc:
            logger.exception(
                "Media import failed message_id=%s", item.message_id
            )
            error_text = str(exc) or exc.__class__.__name__
        finally:
            if saved_name is not None and storage is not None:
                self._cleanup_stored_file(
                    storage, saved_name, unique_id, lock_key
                )
            try:
                resolved.unlink(missing_ok=True)
            except OSError:
                logger.exception(
                    "Failed to remove local Bot API cache file %s", resolved
                )
        return MediaImportResult(
            created=False,
            error=error_text,
            **result_kwargs,
        )

    def save_upload(
        self, filename: str, file_obj, added_by: int
    ) -> Photo:
        safe_name = sanitize_photo_filename(filename)
        photos_dir = self.photos_dir()
        try:
            photos_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            raise ServiceError(500, "Failed to create photos dir")

        dst_path = photos_dir / safe_name
        wrote_file = False
        tmp_path: Optional[Path] = None

        def _impl(s: Session) -> Photo:
            nonlocal wrote_file, tmp_path
            existing = s.scalar(select(Photo).where(Photo.name == safe_name))
            if existing is not None:
                return existing

            if not dst_path.exists():
                fd, tmp_name = tempfile.mkstemp(
                    dir=str(photos_dir),
                    prefix=f".{safe_name}.",
                    suffix=".tmp",
                )
                tmp_path = Path(tmp_name)
                try:
                    with os.fdopen(fd, "wb") as out:
                        shutil.copyfileobj(file_obj, out)
                        out.flush()
                        os.fsync(out.fileno())
                    os.replace(tmp_path, dst_path)
                    tmp_path = None
                    wrote_file = True
                except Exception:
                    try:
                        if tmp_path is not None:
                            tmp_path.unlink(missing_ok=True)
                    except Exception:
                        pass
                    raise ServiceError(500, "Failed to save uploaded file")

            row_id = insert_and_return_scalar(
                s,
                Photo,
                {
                    "name": safe_name,
                    "url": f"/img/{safe_name}",
                    "added_by": int(added_by),
                },
                column=Photo.id,
                index_elements=["name"],
            )
            if row_id is None:
                existing = s.scalar(
                    select(Photo).where(Photo.name == safe_name)
                )
                if existing is not None:
                    return existing
                raise ServiceError(409, "Photo already exists")
            row = s.get(Photo, row_id)
            if row is None:
                raise ServiceError(500, "Failed to create photo")
            return row

        try:
            return self.db.run_tx(
                _impl, keys=(f"photo:{safe_name}",), retries=2
            )
        except Exception:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except Exception:
                    pass
            if wrote_file:
                # Re-check under the same name lock: never remove a file that
                # another writer has legitimately referenced in the DB.
                def _cleanup(s: Session) -> None:
                    existing = s.scalar(
                        select(Photo.id).where(Photo.name == safe_name)
                    )
                    if existing is None:
                        try:
                            dst_path.unlink(missing_ok=True)
                        except Exception:
                            pass

                try:
                    self.db.run_tx(
                        _cleanup,
                        keys=(f"photo:{safe_name}",),
                        retries=2,
                    )
                except Exception:
                    pass
            raise

    def save_upload_path(
        self, file_path: str | Path, filename: str, added_by: int
    ) -> Photo:
        with open(file_path, "rb") as f:
            return self.save_upload(filename, f, added_by)

    def create_photo(self, *, name: str, url: str, added_by: int) -> Photo:
        clean_name = (name or "").strip()
        clean_url = (url or "").strip()
        if not clean_name:
            raise ServiceError(422, "name is required")
        if not clean_url:
            raise ServiceError(422, "url is required")

        def _impl(s: Session) -> Photo:
            row_id = insert_and_return_scalar(
                s,
                Photo,
                {
                    "name": clean_name,
                    "url": clean_url,
                    "added_by": int(added_by),
                },
                column=Photo.id,
                index_elements=["name"],
            )
            if row_id is None:
                raise ServiceError(409, "Photo already exists")
            row = s.get(Photo, row_id)
            if row is None:
                raise ServiceError(500, "Failed to create photo")
            return row

        return self.db.run_tx(
            _impl, keys=(f"photo:{clean_name}",), retries=3
        )

    def list_photos(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        after_id: Optional[int] = None,
    ) -> list[Photo]:
        with self.db.session() as s:
            stmt = select(Photo)
            if after_id is not None:
                stmt = stmt.where(Photo.id > int(after_id)).order_by(Photo.id.asc())
            else:
                stmt = stmt.order_by(Photo.id.desc())
            stmt = stmt.limit(int(limit)).offset(
                int(offset) if after_id is None else 0
            )
            rows = list(s.scalars(stmt))
        return [self._refresh_photo_url(row) for row in rows]

    def get_photo(self, photo_id: int) -> Photo:
        with self.db.session() as s:
            row = s.get(Photo, int(photo_id))
            if row is None:
                raise ServiceError(404, "Photo not found")
        return self._refresh_photo_url(row)


