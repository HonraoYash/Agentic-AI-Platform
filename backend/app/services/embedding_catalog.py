"""Backend-defined embedding models for the Recipe Builder Embedding tile."""
from __future__ import annotations

from typing import Any

# id → provider + API model id
# Generative Language embedContent uses ids like gemini-embedding-001 (see models.list on your API key).
_LEGACY_EMBEDDING_MODEL_ID: dict[str, str] = {
    "google_text_embedding_004": "google_gemini_embedding_001",
    "google_text_embedding_005": "google_gemini_embedding_001",
}

EMBEDDING_MODELS: list[dict[str, Any]] = [
    {
        "id": "google_gemini_embedding_001",
        "label": "Google — gemini-embedding-001 (recommended)",
        "provider": "google",
        "model": "gemini-embedding-001",
        "embedding_dim": 768,
    },
    {
        "id": "hf_clip_vit_b32",
        "label": "Hugging Face — CLIP ViT-B-32 (text)",
        "provider": "huggingface",
        "model": "sentence-transformers/clip-ViT-B-32",
        "embedding_dim": 512,
    },
]


def get_model_by_id(model_id: str) -> dict[str, Any] | None:
    mid = (model_id or "").strip()
    mid = _LEGACY_EMBEDDING_MODEL_ID.get(mid, mid)
    for m in EMBEDDING_MODELS:
        if m.get("id") == mid:
            return m
    return None


def default_model_id() -> str:
    return str(EMBEDDING_MODELS[0]["id"]) if EMBEDDING_MODELS else ""
