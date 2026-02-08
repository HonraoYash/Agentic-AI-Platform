"""Utility helpers for storing uploaded/generated chat images."""
from __future__ import annotations

import imghdr
import os
import uuid
from typing import Any

BASE_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "storage", "images")
)
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}


def _ensure_dir() -> None:
    os.makedirs(BASE_DIR, exist_ok=True)


def _safe_extension(ext: str | None) -> str:
    value = (ext or "").lower().strip().lstrip(".")
    if value in ALLOWED_EXTENSIONS:
        return "jpg" if value == "jpeg" else value
    return "png"


def _relative_url(image_id: str, ext: str) -> str:
    return f"/api/v1/assets/images/{image_id}.{ext}"


def save_uploaded_bytes(data: bytes, filename: str | None = None) -> dict[str, Any]:
    """Save uploaded image bytes and return metadata."""
    _ensure_dir()
    guessed_ext = _safe_extension((filename or "").split(".")[-1] if filename and "." in filename else None)
    detected = imghdr.what(None, h=data)
    if detected:
        guessed_ext = _safe_extension(detected)
    image_id = str(uuid.uuid4())
    path = os.path.join(BASE_DIR, f"{image_id}.{guessed_ext}")
    with open(path, "wb") as f:
        f.write(data)
    return {
        "image_id": image_id,
        "ext": guessed_ext,
        "path": path,
        "url": _relative_url(image_id, guessed_ext),
    }


def save_pil_image(image: Any, ext: str = "png") -> dict[str, Any]:
    """Save PIL image and return metadata."""
    _ensure_dir()
    safe_ext = _safe_extension(ext)
    image_id = str(uuid.uuid4())
    path = os.path.join(BASE_DIR, f"{image_id}.{safe_ext}")
    image.save(path)
    return {
        "image_id": image_id,
        "ext": safe_ext,
        "path": path,
        "url": _relative_url(image_id, safe_ext),
    }


def resolve_image_path(image_id: str) -> str | None:
    """Resolve image ID to file path."""
    _ensure_dir()
    for ext in ALLOWED_EXTENSIONS:
        candidate = os.path.join(BASE_DIR, f"{image_id}.{ext}")
        if os.path.exists(candidate):
            return candidate
    return None
