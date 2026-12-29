from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status

from api.deps import ServicesDep
from api.schemas import PhotoCreate, PhotoOut

router = APIRouter(prefix="/photos", tags=["photos"])


@router.post("/upload", response_model=PhotoOut, status_code=status.HTTP_201_CREATED)
def upload_photo(
    services: ServicesDep,
    file: UploadFile = File(...),
    added_by: int = Form(...),
) -> PhotoOut:
    original = file.filename or "photo"
    try:
        row = services.photos.save_upload(
            original, file.file, int(added_by)
        )
    finally:
        try:
            file.file.close()
        except Exception:
            pass
    return PhotoOut.model_validate(row)


@router.post("", response_model=PhotoOut, status_code=status.HTTP_201_CREATED)
def create_photo(payload: PhotoCreate, services: ServicesDep) -> PhotoOut:
    row = services.photos.create_photo(
        name=payload.name, url=payload.url, added_by=int(payload.added_by)
    )
    return PhotoOut.model_validate(row)


@router.get("", response_model=list[PhotoOut])
def list_photos(
    services: ServicesDep,
    limit: int = 100,
    offset: int = 0,
    after_id: int | None = None,
):
    rows = services.photos.list_photos(
        limit=int(limit), offset=int(offset), after_id=after_id
    )
    return [PhotoOut.model_validate(p) for p in rows]


@router.get("/{photo_id}", response_model=PhotoOut)
def get_photo(photo_id: int, services: ServicesDep) -> PhotoOut:
    row = services.photos.get_photo(int(photo_id))
    return PhotoOut.model_validate(row)


@router.delete("/{photo_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_photo(photo_id: int, services: ServicesDep) -> None:
    removed = services.td.remove_media_by_id(
        int(photo_id), {"name": "api"}
    )
    if removed is None:
        raise HTTPException(status_code=404, detail="Photo not found")
    return None
