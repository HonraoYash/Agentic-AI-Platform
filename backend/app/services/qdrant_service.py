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
        vector_name: str | None = None,
    ) -> tuple[bool, str | None]:
        """
        Upsert points into a Qdrant collection.

        When ``vector_name`` is provided the raw vector list is wrapped into
        a named-vector dict so Qdrant can route it to the correct index:
            {"vector": {"my-vector-name": [0.1, 0.2, ...]}}

        If ``vector_name`` is None or empty the vector is sent as a plain list
        (works only for single-vector, un-named collections).
        """
        base = (endpoint or settings.QDRANT_URL or "").rstrip("/")
        key = api_key or settings.QDRANT_API_KEY
        if not base:
            return False, "Qdrant endpoint is missing."
        if not collection_name:
            return False, "Qdrant collection name is missing."

        # Wrap plain vectors into named-vector format when requested
        formatted: list[dict[str, Any]] = []
        for p in points:
            fp = dict(p)
            if vector_name and isinstance(fp.get("vector"), list):
                fp["vector"] = {vector_name: fp["vector"]}
            formatted.append(fp)

        headers = {"Content-Type": "application/json"}
        if key:
            headers["api-key"] = key
        url = f"{base}/collections/{collection_name}/points?wait=true"
        try:
            with httpx.Client(timeout=45.0) as client:
                response = client.put(url, headers=headers, json={"points": formatted})
                if response.status_code >= 300:
                    return False, response.text
            return True, None
        except Exception as exc:
            return False, str(exc)
