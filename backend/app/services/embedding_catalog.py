"""Backend-defined embedding models for the Recipe Builder Embedding tile."""
from __future__ import annotations

from typing import Any

# id → provider + HF/OpenAI/Ollama model id
# Note: text-embedding-004 was removed from the Generative Language v1beta API; use 005.
_LEGACY_EMBEDDING_MODEL_ID: dict[str, str] = {
    "google_text_embedding_004": "google_text_embedding_005",
}

EMBEDDING_MODELS: list[dict[str, Any]] = [
    {
        "id": "google_text_embedding_005",
        "label": "Google — text-embedding-005 (recommended)",
        "provider": "google",
        "model": "text-embedding-005",
    },
    {
        "id": "hf_clip_vit_b32",
        "label": "Hugging Face — CLIP ViT-B-32 (text)",
        "provider": "huggingface",
        "model": "sentence-transformers/clip-ViT-B-32",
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
