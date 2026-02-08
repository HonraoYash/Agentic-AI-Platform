"""API endpoints for image upload and retrieval."""
from __future__ import annotations

import os

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse

from app.services.image_store import save_uploaded_bytes, resolve_image_path

router = APIRouter(prefix="/assets", tags=["assets"])


@router.post("/upload-image")
async def upload_image(file: UploadFile = File(...)) -> dict:
    """Upload image to backend storage and return image id + URL."""
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only image uploads are supported.",
        )
    data = await file.read()
    if not data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Empty file upload.",
        )
    saved = save_uploaded_bytes(data, file.filename)
    return {
        "image_id": saved["image_id"],
        "url": saved["url"],
        "filename": os.path.basename(saved["path"]),
    }


@router.get("/images/{image_filename}")
async def get_image(image_filename: str):
    """Serve image by filename or image id."""
    image_id = image_filename
    if "." in image_filename:
        image_id = image_filename.split(".", 1)[0]
    path = resolve_image_path(image_id)
    if not path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found.")
    return FileResponse(path)

