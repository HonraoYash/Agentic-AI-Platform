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

    def _upsert(self, table_name: str, payload: dict[str, Any], on_conflict: str = "") -> tuple[bool, str | None]:
        """Insert or update a row. ``on_conflict`` names the unique column(s) for conflict resolution."""
        if not self.enabled:
            return False, "Supabase is not configured."
        endpoint = f"{self.url}/rest/v1/{table_name}"
        headers = dict(self._headers())
        headers["Prefer"] = f"resolution=merge-duplicates,return=minimal"
        if on_conflict:
            endpoint += f"?on_conflict={on_conflict}"
        try:
            with httpx.Client(timeout=20.0) as client:
                response = client.post(endpoint, headers=headers, json=payload)
                if response.status_code >= 300:
                    return False, response.text
            return True, None
        except Exception as exc:
            return False, str(exc)

    def _fetch(self, table_name: str, filters: dict[str, str]) -> tuple[list[dict[str, Any]], str | None]:
        """Fetch rows from a PostgREST table using eq filters."""
        if not self.enabled:
            return [], "Supabase is not configured."
        endpoint = f"{self.url}/rest/v1/{table_name}"
        params = {k: f"eq.{v}" for k, v in filters.items()}
        headers = dict(self._headers())
        headers["Prefer"] = "return=representation"
        headers["Accept"] = "application/json"
        try:
            with httpx.Client(timeout=20.0) as client:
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
    ) -> tuple[bool, str | None]:
        return self._insert(
            settings.SUPABASE_TABLE_OCR_DATA,
            {
                "run_id": run_id,
                "dataset_key": dataset_key,
                "document_id": document_id,
                "document_name": document_name,
                "text": text,
                "created_at": self._utc_now(),
            },
        )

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
