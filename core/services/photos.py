from __future__ import annotations

import logging
import os
import shutil
import tempfile
from pathlib import Path
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.db import Db
from core.errors import ServiceError
from core.models import Photo
from core.sqlutil import insert_and_return_scalar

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


class PhotoService:
    def __init__(self, db: Db, photos_dir: Optional[Path | str] = None):
        self.db = db
        self._photos_dir_override = (
            Path(photos_dir) if photos_dir is not None else None
        )

    def photos_dir(self) -> Path:
        if self._photos_dir_override is not None:
            return self._photos_dir_override
        raw = (os.environ.get("PHOTOS_DIR") or "/app/data/img").strip()
        return Path(raw)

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
            return s.get(Photo, row_id)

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
            return s.get(Photo, row_id)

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
            return list(s.scalars(stmt))

    def get_photo(self, photo_id: int) -> Photo:
        with self.db.session() as s:
            row = s.get(Photo, int(photo_id))
            if row is None:
                raise ServiceError(404, "Photo not found")
            return row


