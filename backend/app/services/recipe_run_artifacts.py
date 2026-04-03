"""Recipe run OCR + embedding payloads stored in Supabase Postgres (JSONB), not on disk."""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from app.services.supabase_logger import SupabaseLogger


def chunk_text_by_tokens(text: str, max_tokens: int) -> list[tuple[str, str]]:
    """
    Split ``text`` into chunks of at most ``max_tokens`` tokens each.
    Returns ``(chunk_id_suffix, chunk_text)`` pairs; chunk_id should be prefixed with document_id by caller.
    """
    clean = (text or "").strip()
    if not clean:
        return []
    mt = max(32, min(int(max_tokens or 512), 8192))

    try:
        import tiktoken

        enc = tiktoken.get_encoding("cl100k_base")
        ids = enc.encode(clean)
        out: list[tuple[str, str]] = []
        for i in range(0, len(ids), mt):
            piece = enc.decode(ids[i : i + mt]).strip()
            if piece:
                out.append((f"c{len(out)}", piece))
        return out
    except Exception:
        approx = max(mt * 4, 100)
        out = []
        for i in range(0, len(clean), approx):
            piece = clean[i : i + approx].strip()
            if piece:
                out.append((f"c{len(out)}", piece))
        return out


def store_ocr_document_payload(
    supabase: SupabaseLogger,
    run_id: str,
    recipe_id: int,
    *,
    recipe_type: str,
    document_id: str,
    dataset_key: str,
    dataset_name: str,
    document_name: str,
    ocr_text: str,
    chunk_token_limit: int,
    chunks: list[dict[str, Any]],
    file_id: str = "",
    drive_modified_time: str = "",
    ocr_fingerprint: str = "",
) -> tuple[bool, str | None]:
    payload: dict[str, Any] = {
        "recipe_type": recipe_type,
        "recipe_id": recipe_id,
        "recipe_run_id": run_id,
        "dataset_key": dataset_key,
        "dataset_name": dataset_name,
        "document_id": document_id,
        "document_name": document_name,
        "ocr": ocr_text,
        "chunk_token_limit": chunk_token_limit,
        "chunks": chunks,
    }
    if file_id:
        payload["file_id"] = file_id
    if drive_modified_time:
        payload["drive_modified_time"] = drive_modified_time
    if ocr_fingerprint:
        payload["ocr_fingerprint"] = ocr_fingerprint
    return supabase.upsert_recipe_run_artifact(
        run_id, recipe_id, document_id, "ocr", payload
    )


def store_embeddings_document_payload(
    supabase: SupabaseLogger,
    run_id: str,
    recipe_id: int,
    *,
    recipe_type: str,
    document_id: str,
    document_name: str,
    embedding_model: str,
    chunks: list[dict[str, Any]],
) -> tuple[bool, str | None]:
    payload: dict[str, Any] = {
        "recipe_type": recipe_type,
        "recipe_id": recipe_id,
        "recipe_run_id": run_id,
        "document_id": document_id,
        "document_name": document_name,
        "embedding_model": embedding_model,
        "chunks": chunks,
    }
    return supabase.upsert_recipe_run_artifact(
        run_id, recipe_id, document_id, "embeddings", payload
    )


def list_ocr_payloads(
    supabase: SupabaseLogger, run_id: str
) -> tuple[list[dict[str, Any]], str | None]:
    return supabase.list_recipe_run_artifact_payloads(run_id, "ocr")


def list_embeddings_payloads(
    supabase: SupabaseLogger, run_id: str
) -> tuple[list[dict[str, Any]], str | None]:
    return supabase.list_recipe_run_artifact_payloads(run_id, "embeddings")
