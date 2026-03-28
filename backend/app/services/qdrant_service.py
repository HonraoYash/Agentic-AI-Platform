"""Qdrant vector upsert helpers."""
from __future__ import annotations

from typing import Any

import httpx

from app.core.config import settings


class QdrantService:
    """Lightweight Qdrant REST client for upserts."""

    @staticmethod
    def upsert_points(
        collection_name: str,
        points: list[dict[str, Any]],
        endpoint: str | None = None,
        api_key: str | None = None,
    ) -> tuple[bool, str | None]:
        base = (endpoint or settings.QDRANT_URL or "").rstrip("/")
        key = api_key or settings.QDRANT_API_KEY
        if not base:
            return False, "Qdrant endpoint is missing."
        if not collection_name:
            return False, "Qdrant collection/index name is missing."
        headers = {"Content-Type": "application/json"}
        if key:
            headers["api-key"] = key
        url = f"{base}/collections/{collection_name}/points?wait=true"
        body = {"points": points}
        try:
            with httpx.Client(timeout=45.0) as client:
                response = client.put(url, headers=headers, json=body)
                if response.status_code >= 300:
                    return False, response.text
            return True, None
        except Exception as exc:
            return False, str(exc)
