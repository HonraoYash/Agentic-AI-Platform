"""Supabase logging helpers for recipe execution."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import httpx

from app.core.config import settings


class SupabaseLogger:
    """Simple PostgREST writer for recipe logs/data."""

    def __init__(self) -> None:
        self.url = (settings.SUPABASE_URL or "").rstrip("/")
        self.service_role_key = settings.SUPABASE_SERVICE_ROLE_KEY

    @property
    def enabled(self) -> bool:
        return bool(self.url and self.service_role_key)

    def _headers(self) -> dict[str, str]:
        if not self.service_role_key:
            return {}
        return {
            "apikey": self.service_role_key,
            "Authorization": f"Bearer {self.service_role_key}",
            "Content-Type": "application/json",
            "Prefer": "return=minimal",
        }

    def _insert(self, table_name: str, payload: dict[str, Any]) -> tuple[bool, str | None]:
        if not self.enabled:
            return False, "Supabase is not configured."
        endpoint = f"{self.url}/rest/v1/{table_name}"
        try:
            with httpx.Client(timeout=20.0) as client:
                response = client.post(endpoint, headers=self._headers(), json=payload)
                if response.status_code >= 300:
                    return False, response.text
            return True, None
        except Exception as exc:
            return False, str(exc)

    def _upsert(
        self,
        table_name: str,
        payload: dict[str, Any],
        on_conflict: str = "",
        *,
        timeout: float = 20.0,
    ) -> tuple[bool, str | None]:
        """Insert or update a row. ``on_conflict`` names the unique column(s) for conflict resolution."""
        if not self.enabled:
            return False, "Supabase is not configured."
        endpoint = f"{self.url}/rest/v1/{table_name}"
        headers = dict(self._headers())
        headers["Prefer"] = f"resolution=merge-duplicates,return=minimal"
        if on_conflict:
            endpoint += f"?on_conflict={on_conflict}"
        try:
            with httpx.Client(timeout=timeout) as client:
                response = client.post(endpoint, headers=headers, json=payload)
                if response.status_code >= 300:
                    return False, response.text
            return True, None
        except Exception as exc:
            return False, str(exc)

    def _fetch(
        self,
        table_name: str,
        filters: dict[str, str],
        *,
        order: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
        timeout: float = 20.0,
    ) -> tuple[list[dict[str, Any]], str | None]:
        """Fetch rows from a PostgREST table using eq filters."""
        if not self.enabled:
            return [], "Supabase is not configured."
        endpoint = f"{self.url}/rest/v1/{table_name}"
        params: dict[str, str] = {k: f"eq.{v}" for k, v in filters.items()}
        if order:
            params["order"] = order
        if limit is not None:
            params["limit"] = str(limit)
        if offset is not None:
            params["offset"] = str(offset)
        headers = dict(self._headers())
        headers["Prefer"] = "return=representation"
        headers["Accept"] = "application/json"
        try:
            with httpx.Client(timeout=timeout) as client:
                response = client.get(endpoint, headers=headers, params=params)
                if response.status_code >= 300:
                    return [], response.text
                return response.json(), None
        except Exception as exc:
            return [], str(exc)

    @staticmethod
    def _utc_now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def log_run(self, recipe_id: int, run_id: str, recipe_name: str, recipe_type: str) -> tuple[bool, str | None]:
        return self._insert(
            settings.SUPABASE_TABLE_RECIPE_RUNS,
            {
                "recipe_id": recipe_id,
                "run_id": run_id,
                "recipe_name": recipe_name,
                "recipe_type": recipe_type,
                "created_at": self._utc_now(),
            },
        )

    def log_stage(
        self,
        run_id: str,
        stage: str,
        status: str,
        details: dict[str, Any] | None = None,
    ) -> tuple[bool, str | None]:
        return self._insert(
            settings.SUPABASE_TABLE_STAGE_LOGS,
            {
                "run_id": run_id,
                "stage": stage,
                "status": status,
                "details": details or {},
                "created_at": self._utc_now(),
            },
        )

    def log_document_stage(
        self,
        run_id: str,
        dataset_key: str,
        document_id: str,
        document_name: str,
        stage: str,
        status: str,
        details: dict[str, Any] | None = None,
    ) -> tuple[bool, str | None]:
        return self._insert(
            settings.SUPABASE_TABLE_DOCUMENT_LOGS,
            {
                "run_id": run_id,
                "dataset_key": dataset_key,
                "document_id": document_id,
                "document_name": document_name,
                "stage": stage,
                "status": status,
                "details": details or {},
                "created_at": self._utc_now(),
            },
        )

    def store_ocr_text(
        self,
        run_id: str,
        dataset_key: str,
        document_id: str,
        document_name: str,
        text: str,
        file_id: str | None = None,
    ) -> tuple[bool, str | None]:
        """
        Persist (or refresh) OCR text for a document.

        When ``file_id`` is provided the row is upserted on ``(dataset_key, file_id)``.
        Use ``fetch_ocr_cache(dataset_key, file_id)`` before download/OCR.
        """
        payload: dict[str, Any] = {
            "run_id": run_id,
            "dataset_key": dataset_key,
            "document_id": document_id,
            "document_name": document_name,
            "text": text,
            "created_at": self._utc_now(),
        }
        if file_id:
            payload["file_id"] = file_id
            # Prefer composite key so cache is scoped per dataset (dataset_key + file_id).
            ok, err = self._upsert(
                settings.SUPABASE_TABLE_OCR_DATA,
                payload,
                on_conflict="dataset_key,file_id",
            )
            if ok:
                return True, None
            # Backward-compatible fallback: if unique index migration is missing,
            # upsert fails with 42P10/no unique constraint. Persist row at least.
            low = (err or "").lower()
            if "42p10" in low or "no unique" in low or "on_conflict" in low:
                return self._insert(settings.SUPABASE_TABLE_OCR_DATA, payload)
            return False, err
        return self._insert(settings.SUPABASE_TABLE_OCR_DATA, payload)

    def fetch_ocr_cache(self, dataset_key: str, file_id: str) -> str | None:
        """
        Return cached OCR text for this dataset + Drive file, or None.

        Lookup order:
        1) Exact (dataset_key, file_id) — correct isolation when dataset name / key changes.
        2) Fallback: file_id only (legacy rows from before composite index).
        """
        if not file_id.strip():
            return None
        tbl = settings.SUPABASE_TABLE_OCR_DATA
        if dataset_key:
            rows, _ = self._fetch(
                tbl,
                {"dataset_key": dataset_key, "file_id": file_id},
                order="created_at.desc",
                limit=1,
            )
            if rows:
                t = rows[0].get("text")
                if isinstance(t, str) and t.strip():
                    return t
        rows, _ = self._fetch(tbl, {"file_id": file_id}, order="created_at.desc", limit=1)
        if rows:
            t = rows[0].get("text")
            if isinstance(t, str) and t.strip():
                return t
        return None

    def store_metadata(
        self,
        run_id: str,
        dataset_key: str,
        document_id: str,
        document_name: str,
        metadata_json: dict[str, Any],
    ) -> tuple[bool, str | None]:
        return self._insert(
            settings.SUPABASE_TABLE_METADATA_DATA,
            {
                "run_id": run_id,
                "dataset_key": dataset_key,
                "document_id": document_id,
                "document_name": document_name,
                "metadata_json": metadata_json,
                "created_at": self._utc_now(),
            },
        )

    # ── Dataset registry ────────────────────────────────────────────────────

    def fetch_dataset_by_name(self, dataset_name: str) -> dict[str, Any] | None:
        """Return the most recent dataset record with this name, or None."""
        rows, _ = self._fetch("recipe_datasets", {"dataset_name": dataset_name})
        return rows[0] if rows else None

    def store_dataset(
        self,
        dataset_key: str,
        dataset_name: str,
        run_id: str,
        recipe_id: int,
        source_type: str,
        source_link: str,
        file_count: int,
        collection_name: str,
        vector_name: str,
    ) -> tuple[bool, str | None]:
        """
        Upsert a dataset record keyed on ``dataset_name``.
        Duplicate names update the existing row (source may have changed).
        """
        return self._upsert(
            "recipe_datasets",
            {
                "dataset_key": dataset_key,
                "dataset_name": dataset_name,
                "run_id": run_id,
                "recipe_id": recipe_id,
                "source_type": source_type,
                "source_link": source_link,
                "file_count": file_count,
                "collection_name": collection_name,
                "vector_name": vector_name,
                "updated_at": self._utc_now(),
                "created_at": self._utc_now(),
            },
            on_conflict="dataset_name",
        )

    # ── Recipe run artifacts (OCR chunks + embeddings JSON in Postgres) ───

    def upsert_recipe_run_artifact(
        self,
        run_id: str,
        recipe_id: int,
        document_id: str,
        artifact_type: str,
        payload: dict[str, Any],
    ) -> tuple[bool, str | None]:
        return self._upsert(
            settings.SUPABASE_TABLE_RECIPE_RUN_ARTIFACTS,
            {
                "run_id": run_id,
                "recipe_id": recipe_id,
                "document_id": document_id,
                "artifact_type": artifact_type,
                "payload": payload,
                "updated_at": self._utc_now(),
            },
            on_conflict="run_id,document_id,artifact_type",
            timeout=120.0,
        )

    def fetch_latest_ocr_artifact_for_file(
        self,
        recipe_id: int,
        dataset_key: str,
        file_id: str,
        chunk_token_limit: int,
        ocr_fingerprint: str,
    ) -> tuple[dict[str, Any] | None, str | None]:
        """
        Find the newest OCR artifact payload from a prior run for the same recipe,
        dataset_key, Drive file_id, chunking, and OCR settings — used to skip re-OCR.
        """
        if not self.enabled:
            return None, "Supabase is not configured."
        tbl = settings.SUPABASE_TABLE_RECIPE_RUN_ARTIFACTS
        endpoint = f"{self.url}/rest/v1/{tbl}"
        headers = dict(self._headers())
        headers["Accept"] = "application/json"
        headers["Prefer"] = "return=representation"
        ctl = str(int(chunk_token_limit))

        def _params(require_fingerprint: str | None) -> list[tuple[str, str]]:
            ps: list[tuple[str, str]] = [
                ("recipe_id", f"eq.{recipe_id}"),
                ("artifact_type", "eq.ocr"),
                ("payload->>file_id", f"eq.{file_id}"),
                ("payload->>dataset_key", f"eq.{dataset_key}"),
                ("payload->>chunk_token_limit", f"eq.{ctl}"),
            ]
            if require_fingerprint is not None:
                ps.append(("payload->>ocr_fingerprint", f"eq.{require_fingerprint}"))
            ps.extend(
                [
                    ("order", "updated_at.desc"),
                    ("limit", "8"),
                    ("select", "payload,run_id,updated_at"),
                ]
            )
            return ps

        try:
            with httpx.Client(timeout=60.0, trust_env=False) as client:
                attempts: list[list[tuple[str, str]]] = []
                if ocr_fingerprint:
                    attempts.append(_params(ocr_fingerprint))
                attempts.append(_params(None))

                for params in attempts:
                    r = client.get(endpoint, headers=headers, params=params)
                    if r.status_code >= 300:
                        return None, r.text
                    rows = r.json()
                    if not isinstance(rows, list):
                        continue
                    for row in rows:
                        if not isinstance(row, dict):
                            continue
                        p = row.get("payload")
                        if not isinstance(p, dict):
                            continue
                        fp = str(p.get("ocr_fingerprint") or "")
                        if ocr_fingerprint and fp and fp != ocr_fingerprint:
                            continue
                        if str(p.get("chunk_token_limit", ctl)) != ctl:
                            continue
                        return p, None
                return None, None
        except Exception as exc:
            return None, str(exc)

    def list_recipe_run_artifact_payloads(
        self, run_id: str, artifact_type: str
    ) -> tuple[list[dict[str, Any]], str | None]:
        """Return decoded ``payload`` objects for all rows matching run + type."""
        tbl = settings.SUPABASE_TABLE_RECIPE_RUN_ARTIFACTS
        out: list[dict[str, Any]] = []
        page = 300
        offset = 0
        while True:
            rows, err = self._fetch(
                tbl,
                {"run_id": run_id, "artifact_type": artifact_type},
                order="document_id.asc",
                limit=page,
                offset=offset,
                timeout=120.0,
            )
            if err:
                return [], err
            if not rows:
                break
            for row in rows:
                p = row.get("payload")
                if isinstance(p, dict):
                    out.append(p)
            if len(rows) < page:
                break
            offset += page
        return out, None
