"""Qdrant vector store helpers — auto-manages collections."""
from __future__ import annotations

from typing import Any

import httpx

from app.core.config import settings


class QdrantService:
    """
    Lightweight Qdrant REST client.

    Architecture
    ────────────
    • ONE Qdrant cluster per platform, configured via QDRANT_URL + QDRANT_API_KEY in .env
    • ONE collection per user-defined "Index Name" → simple, un-named vectors
    • Collections are auto-created when they don't exist (with the correct vector size
      derived from the first embedding batch)
    • "Overwrite" mode deletes then recreates the collection before upserting

    Users never touch the cluster URL or API key — they only set an Index Name per recipe.
    """

    # ── Known embedding dimensions ────────────────────────────────────────────
    # Used when creating a new collection; falls back to first-vector length if unknown.
    EMBEDDING_DIMS: dict[str, int] = {
        # Google Vertex AI / Gemini
        "text-embedding-004": 768,
        "text-embedding-005": 768,
        "gemini-embedding-001": 768,
        "gemini-embedding-2-preview": 768,
        "textembedding-gecko@003": 768,
        "textembedding-gecko@002": 768,
        # OpenAI
        "text-embedding-3-small": 1536,
        "text-embedding-3-large": 3072,
        "text-embedding-ada-002": 1536,
        # CLIP
        "clip-ViT-B-32": 512,
        "sentence-transformers/clip-ViT-B-32": 512,
        # Jina AI
        "jina-embeddings-v2-base-en": 768,
        "jina-embeddings-v3": 1024,
        # Common Ollama models
        "mxbai-embed-large": 1024,
        "nomic-embed-text": 768,
        "all-minilm": 384,
    }

    @staticmethod
    def _base_and_key(
        endpoint: str | None = None,
        api_key: str | None = None,
    ) -> tuple[str, str | None]:
        base = (endpoint or settings.QDRANT_URL or "").rstrip("/")
        key  = api_key or settings.QDRANT_API_KEY
        return base, key

    @staticmethod
    def _headers(key: str | None) -> dict[str, str]:
        h = {"Content-Type": "application/json"}
        if key:
            h["api-key"] = key
        return h

    # ── Collection management ─────────────────────────────────────────────────

    @staticmethod
    def collection_exists(
        collection_name: str,
        endpoint: str | None = None,
        api_key: str | None = None,
    ) -> tuple[bool, str | None]:
        """Return (True, None) if collection exists, (False, None) if not, (False, err) on error."""
        base, key = QdrantService._base_and_key(endpoint, api_key)
        if not base:
            return False, "Qdrant endpoint is not configured."
        url = f"{base}/collections/{collection_name}"
        try:
            with httpx.Client(timeout=20.0) as c:
                r = c.get(url, headers=QdrantService._headers(key))
                if r.status_code == 200:
                    return True, None
                if r.status_code == 404:
                    return False, None
                return False, f"HTTP {r.status_code}: {r.text}"
        except Exception as exc:
            return False, str(exc)

    @staticmethod
    def create_collection(
        collection_name: str,
        vector_size: int,
        distance: str = "Cosine",
        endpoint: str | None = None,
        api_key: str | None = None,
    ) -> tuple[bool, str | None]:
        """Create a new collection with simple (un-named) dense vectors."""
        base, key = QdrantService._base_and_key(endpoint, api_key)
        if not base:
            return False, "Qdrant endpoint is not configured."
        url = f"{base}/collections/{collection_name}"
        body = {
            "vectors": {
                "size": vector_size,
                "distance": distance,
            }
        }
        try:
            with httpx.Client(timeout=30.0) as c:
                r = c.put(url, headers=QdrantService._headers(key), json=body)
                if r.status_code in (200, 201):
                    return True, None
                return False, f"HTTP {r.status_code}: {r.text}"
        except Exception as exc:
            return False, str(exc)

    @staticmethod
    def get_collection_vector_size(
        collection_name: str,
        endpoint: str | None = None,
        api_key: str | None = None,
    ) -> tuple[int | None, str | None]:
        """Return the dense vector size for a collection, or (None, err)."""
        base, key = QdrantService._base_and_key(endpoint, api_key)
        if not base:
            return None, "Qdrant endpoint is not configured."
        url = f"{base}/collections/{collection_name}"
        try:
            with httpx.Client(timeout=20.0) as c:
                r = c.get(url, headers=QdrantService._headers(key))
                if r.status_code == 404:
                    return None, None
                if r.status_code != 200:
                    return None, f"HTTP {r.status_code}: {r.text}"
                data = r.json()
            params = (data.get("result") or {}).get("config", {}).get("params", {})
            vectors = params.get("vectors")
            if vectors is None:
                return None, "Collection has no vectors config"
            if isinstance(vectors, dict) and "size" in vectors:
                return int(vectors["size"]), None
            if isinstance(vectors, dict):
                for spec in vectors.values():
                    if isinstance(spec, dict) and "size" in spec:
                        return int(spec["size"]), None
            return None, "Could not parse vector size from collection config"
        except Exception as exc:
            return None, str(exc)

    @staticmethod
    def delete_collection(
        collection_name: str,
        endpoint: str | None = None,
        api_key: str | None = None,
    ) -> tuple[bool, str | None]:
        """Delete a collection (used when 'overwrite' is enabled)."""
        base, key = QdrantService._base_and_key(endpoint, api_key)
        if not base:
            return False, "Qdrant endpoint is not configured."
        url = f"{base}/collections/{collection_name}"
        try:
            with httpx.Client(timeout=30.0) as c:
                r = c.delete(url, headers=QdrantService._headers(key))
                if r.status_code in (200, 404):   # 404 = already gone, fine
                    return True, None
                return False, f"HTTP {r.status_code}: {r.text}"
        except Exception as exc:
            return False, str(exc)

    @staticmethod
    def ensure_collection(
        collection_name: str,
        vector_size: int,
        distance: str = "Cosine",
        overwrite: bool = False,
        endpoint: str | None = None,
        api_key: str | None = None,
    ) -> tuple[bool, str | None]:
        """
        Guarantee the collection exists with the right vector size.

        • overwrite=True  → delete (if exists) then recreate fresh
        • overwrite=False → create only if it doesn't exist; reuse if it does
        """
        if overwrite:
            ok, err = QdrantService.delete_collection(collection_name, endpoint, api_key)
            if not ok:
                return False, f"Failed to clear collection before overwrite: {err}"

        exists, err = QdrantService.collection_exists(collection_name, endpoint, api_key)
        if err:
            return False, err
        if exists:
            existing_sz, sz_err = QdrantService.get_collection_vector_size(
                collection_name, endpoint, api_key
            )
            if sz_err:
                return False, sz_err
            if existing_sz is not None and existing_sz != vector_size:
                return False, (
                    f"Collection '{collection_name}' already exists with vector size {existing_sz}, "
                    f"but this run uses {vector_size} dimensions. Turn ON 'Overwrite index on re-run' "
                    f"on the Knowledge Base tile, pick an empty index name, or delete the collection in Qdrant."
                )
            return True, None   # same size (or could not read) — reuse

        return QdrantService.create_collection(
            collection_name, vector_size, distance, endpoint, api_key
        )

    @staticmethod
    def list_collections(
        endpoint: str | None = None,
        api_key: str | None = None,
    ) -> tuple[list[str], str | None]:
        """Return a list of collection names in the cluster."""
        base, key = QdrantService._base_and_key(endpoint, api_key)
        if not base:
            return [], "Qdrant endpoint is not configured."
        try:
            with httpx.Client(timeout=20.0) as c:
                r = c.get(f"{base}/collections", headers=QdrantService._headers(key))
                if r.status_code != 200:
                    return [], f"HTTP {r.status_code}: {r.text}"
                data = r.json()
                return [col["name"] for col in data.get("result", {}).get("collections", [])], None
        except Exception as exc:
            return [], str(exc)

    @staticmethod
    def search_points(
        collection_name: str,
        query_vector: list[float],
        limit: int = 5,
        endpoint: str | None = None,
        api_key: str | None = None,
        vector_name: str | None = None,
    ) -> tuple[list[dict[str, Any]], str | None]:
        """Dense vector similarity search; returns scored hits with payload."""
        base, key = QdrantService._base_and_key(endpoint, api_key)
        if not base:
            return [], "Qdrant endpoint is not configured."
        if not collection_name:
            return [], "Collection name is missing."
        vec = [float(x) for x in query_vector]
        body: dict[str, Any] = {
            "limit": max(1, min(int(limit), 50)),
            "with_payload": True,
            "with_vector": False,
        }
        if vector_name:
            body["vector"] = {vector_name: vec}
        else:
            body["vector"] = vec
        url = f"{base}/collections/{collection_name}/points/search"
        try:
            with httpx.Client(timeout=45.0) as c:
                r = c.post(url, headers=QdrantService._headers(key), json=body)
                if r.status_code >= 300:
                    hint = ""
                    if r.status_code == 404:
                        hint = f" — Collection '{collection_name}' not found"
                    elif r.status_code == 400:
                        hint = " — Vector size may not match collection (re-run recipe with correct embedding model or overwrite index)"
                    return [], f"HTTP {r.status_code}{hint}: {r.text}"
                data = r.json()
        except Exception as exc:
            return [], str(exc)
        raw = data.get("result") or []
        out: list[dict[str, Any]] = []
        for hit in raw:
            if not isinstance(hit, dict):
                continue
            out.append(QdrantService._hit_from_payload(hit.get("id"), hit.get("score"), hit.get("payload")))
        return out, None

    @staticmethod
    def _hit_from_payload(
        point_id: Any,
        score: Any,
        payload_raw: Any,
    ) -> dict[str, Any]:
        payload = payload_raw if isinstance(payload_raw, dict) else {}
        return {
            "id": point_id,
            "score": score,
            "document_name": payload.get("document_name"),
            "chunk_id": payload.get("chunk_id"),
            "chunk_text": payload.get("chunk_text"),
        }

    @staticmethod
    def ensure_payload_text_index(
        collection_name: str,
        field_name: str = "chunk_text",
        endpoint: str | None = None,
        api_key: str | None = None,
    ) -> tuple[bool, str | None]:
        """
        Create a full-text payload index on ``field_name`` if possible.

        Required for MatchText scroll used in hybrid search. Safe to call
        repeatedly; failures are non-fatal (hybrid falls back to dense-only).
        """
        base, key = QdrantService._base_and_key(endpoint, api_key)
        if not base:
            return False, "Qdrant endpoint is not configured."
        url = f"{base}/collections/{collection_name}/index"
        # "text" enables full-text MatchText on the payload field (see scroll_points_match_text).
        body = {"field_name": field_name, "field_schema": "text"}
        try:
            with httpx.Client(timeout=60.0) as c:
                r = c.put(url, headers=QdrantService._headers(key), json=body)
                if r.status_code in (200, 201):
                    return True, None
                txt = (r.text or "")[:500]
                # Already exists / conflict — treat as OK for hybrid path
                if r.status_code in (400, 409) and (
                    "already exists" in txt.lower()
                    or "already been created" in txt.lower()
                    or "duplicate" in txt.lower()
                ):
                    return True, None
                if r.status_code >= 300:
                    return False, f"HTTP {r.status_code}: {txt}"
        except Exception as exc:
            return False, str(exc)
        return True, None

    @staticmethod
    def scroll_points_match_text(
        collection_name: str,
        text_query: str,
        limit: int = 40,
        endpoint: str | None = None,
        api_key: str | None = None,
        field_name: str = "chunk_text",
    ) -> tuple[list[dict[str, Any]], str | None]:
        """Full-text match on payload field (requires text index). Returns hits without dense scores."""
        base, key = QdrantService._base_and_key(endpoint, api_key)
        if not base:
            return [], "Qdrant endpoint is not configured."
        q = (text_query or "").strip()
        if not q:
            return [], None
        lim = max(1, min(int(limit), 200))
        url = f"{base}/collections/{collection_name}/points/scroll"
        body: dict[str, Any] = {
            "filter": {"must": [{"key": field_name, "match": {"text": q}}]},
            "limit": lim,
            "with_payload": True,
            "with_vector": False,
        }
        try:
            with httpx.Client(timeout=45.0) as c:
                r = c.post(url, headers=QdrantService._headers(key), json=body)
                if r.status_code >= 300:
                    return [], f"HTTP {r.status_code}: {(r.text or '')[:400]}"
                data = r.json()
        except Exception as exc:
            return [], str(exc)
        points = (data.get("result") or {}).get("points") or []
        out: list[dict[str, Any]] = []
        for pt in points:
            if not isinstance(pt, dict):
                continue
            out.append(
                QdrantService._hit_from_payload(pt.get("id"), None, pt.get("payload"))
            )
        return out, None

    @staticmethod
    def _rrf_merge_hits(
        lists: list[list[dict[str, Any]]],
        final_limit: int,
        k: int = 60,
    ) -> list[dict[str, Any]]:
        """Reciprocal rank fusion over hit lists (uses ``id`` as key)."""
        scores: dict[Any, float] = {}
        best_row: dict[Any, dict[str, Any]] = {}
        for lst in lists:
            if not lst:
                continue
            for rank, row in enumerate(lst, start=1):
                iid = row.get("id")
                if iid is None:
                    continue
                scores[iid] = scores.get(iid, 0.0) + 1.0 / (k + rank)
                if iid not in best_row:
                    best_row[iid] = dict(row)
        ordered_ids = sorted(scores.keys(), key=lambda x: scores[x], reverse=True)
        out: list[dict[str, Any]] = []
        for iid in ordered_ids[: max(1, final_limit)]:
            row = dict(best_row.get(iid, {}))
            row["id"] = iid
            row["score"] = round(scores.get(iid, 0.0), 6)
            out.append(row)
        return out

    @staticmethod
    def search_points_hybrid(
        collection_name: str,
        query_vector: list[float],
        query_text: str,
        limit: int = 5,
        endpoint: str | None = None,
        api_key: str | None = None,
        vector_name: str | None = None,
        prefetch_multiplier: int = 4,
    ) -> tuple[list[dict[str, Any]], str | None]:
        """
        Dense vector search + full-text payload match, fused with RRF.

        If the text index cannot be created or scroll fails, returns dense-only
        results trimmed to ``limit`` (best-effort fallback).
        """
        tk = max(1, min(int(limit), 50))
        prefetch = min(50, max(tk, tk * max(2, prefetch_multiplier)))
        dense_hits, derr = QdrantService.search_points(
            collection_name,
            query_vector,
            limit=prefetch,
            endpoint=endpoint,
            api_key=api_key,
            vector_name=vector_name,
        )
        if derr:
            return [], derr

        text_hits: list[dict[str, Any]] = []
        qtxt = (query_text or "").strip()
        if qtxt:
            _, ierr = QdrantService.ensure_payload_text_index(
                collection_name, endpoint=endpoint, api_key=api_key
            )
            if not ierr:
                text_hits, terr = QdrantService.scroll_points_match_text(
                    collection_name,
                    qtxt,
                    limit=prefetch,
                    endpoint=endpoint,
                    api_key=api_key,
                )
                if terr:
                    text_hits = []

        if not text_hits:
            return dense_hits[:tk], None

        merged = QdrantService._rrf_merge_hits([dense_hits, text_hits], final_limit=tk)
        return merged, None

    # ── Point upsert ─────────────────────────────────────────────────────────

    @staticmethod
    def upsert_points(
        collection_name: str,
        points: list[dict[str, Any]],
        endpoint: str | None = None,
        api_key: str | None = None,
        vector_name: str | None = None,
    ) -> tuple[bool, str | None]:
        """
        Upsert points into a collection.

        ``vector_name`` is kept for backward compatibility with named-vector
        collections (existing user setups).  For auto-created collections
        (simple vectors) leave it as None.
        """
        base, key = QdrantService._base_and_key(endpoint, api_key)
        if not base:
            return False, "Qdrant endpoint is not configured."
        if not collection_name:
            return False, "Collection name is missing."
        if not points:
            return False, "No points to upsert."

        # Wrap into named-vector format only when requested
        formatted: list[dict[str, Any]] = []
        for p in points:
            fp = dict(p)
            if vector_name and isinstance(fp.get("vector"), list):
                fp["vector"] = {vector_name: fp["vector"]}
            formatted.append(fp)

        url = f"{base}/collections/{collection_name}/points?wait=true"
        try:
            with httpx.Client(timeout=60.0) as c:
                r = c.put(url, headers=QdrantService._headers(key), json={"points": formatted})
                if r.status_code >= 300:
                    hint = ""
                    if r.status_code == 403:
                        hint = " — Check your Qdrant API key (QDRANT_API_KEY in .env)"
                    elif r.status_code == 404:
                        hint = f" — Collection '{collection_name}' not found"
                    elif r.status_code == 400:
                        hint = (
                            " — Bad request: invalid point IDs must be UUID/int; "
                            "or vector size must match the collection (enable overwrite on KB tile if you changed models)"
                        )
                    return False, f"HTTP {r.status_code}{hint}: {r.text}"
            return True, None
        except Exception as exc:
            return False, str(exc)
