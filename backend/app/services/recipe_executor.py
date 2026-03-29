"""Recipe stage executor for knowledge base pipelines."""
from __future__ import annotations

import io
import json
import os
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from secrets import token_hex
from typing import Any, Optional
from xml.etree import ElementTree as ET

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_ollama import ChatOllama
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.database_models import Recipe, RecipeRun
from app.services.qdrant_service import QdrantService
from app.services.supabase_logger import SupabaseLogger

try:
    from langchain_google_genai import ChatGoogleGenerativeAI
except Exception:  # pragma: no cover - optional at runtime
    ChatGoogleGenerativeAI = None


@dataclass
class RecipeDocument:
    """In-memory representation of an ingested document."""

    document_id: str
    file_id: str
    name: str
    mime_type: str
    content_bytes: bytes
    text: str = ""
    metadata: dict[str, Any] | None = None
    embedding: list[float] | None = None
    qdrant_point_id: str | None = None


class RecipeExecutor:
    """Executes recipe stages without affecting existing app logic."""

    def __init__(self, db: Session):
        self.db = db
        self.supabase = SupabaseLogger()

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _append_local_log(run: RecipeRun, stage: str, status: str, details: dict[str, Any] | None = None) -> None:
        logs = list(run.stage_logs or [])
        logs.append(
            {
                "timestamp": RecipeExecutor._now(),
                "stage": stage,
                "status": status,
                "details": details or {},
            }
        )
        run.stage_logs = logs

    def _log_stage(self, run: RecipeRun, stage: str, status: str, details: dict[str, Any] | None = None) -> None:
        self._append_local_log(run, stage, status, details)
        self.supabase.log_stage(run.run_id, stage, status, details=details)
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)

    def _log_document(
        self,
        run: RecipeRun,
        dataset_key: str,
        document: RecipeDocument,
        stage: str,
        status: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.supabase.log_document_stage(
            run_id=run.run_id,
            dataset_key=dataset_key,
            document_id=document.document_id,
            document_name=document.name,
            stage=stage,
            status=status,
            details=details,
        )

    def _get_drive_auth(self) -> tuple[Optional[str], Optional[str]]:
        """Return (bearer_token, api_key).

        Service Account is tried first (works for any "Anyone with link" folder).
        Falls back to a plain API key if no SA file is configured.
        """
        sa_file = settings.GOOGLE_SERVICE_ACCOUNT_FILE
        if sa_file and os.path.exists(sa_file):
            try:
                from google.auth.transport.requests import Request as GoogleRequest  # type: ignore[import]
                from google.oauth2 import service_account  # type: ignore[import]

                creds = service_account.Credentials.from_service_account_file(
                    sa_file,
                    scopes=["https://www.googleapis.com/auth/drive.readonly"],
                )
                creds.refresh(GoogleRequest())
                return creds.token, None
            except Exception as exc:
                raise RuntimeError(f"Failed to load service account credentials: {exc}") from exc

        # GOOGLE_DRIVE_API_KEY takes priority; fall back to the general
        # GOOGLE_API_KEY which may also have Drive API access enabled.
        api_key = settings.GOOGLE_DRIVE_API_KEY or settings.GOOGLE_API_KEY
        if api_key:
            return None, api_key
        return None, None

    @staticmethod
    def _folder_id_from_link(url: str) -> str | None:
        if not url:
            return None
        patterns = [
            r"/folders/([a-zA-Z0-9_-]+)",
            r"[?&]id=([a-zA-Z0-9_-]+)",
        ]
        for pattern in patterns:
            match = re.search(pattern, url)
            if match:
                return match.group(1)
        return None

    def _list_drive_files(
        self, folder_id: str, token: Optional[str], api_key: Optional[str]
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "q": f"'{folder_id}' in parents and trashed = false",
            "fields": "files(id,name,mimeType,webViewLink)",
            "includeItemsFromAllDrives": "true",
            "supportsAllDrives": "true",
            "pageSize": 1000,
        }
        headers: dict[str, str] = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        elif api_key:
            params["key"] = api_key
        else:
            raise ValueError(
                "No Google credentials configured. "
                "Add GOOGLE_SERVICE_ACCOUNT_FILE (recommended) or "
                "GOOGLE_DRIVE_API_KEY to backend/.env"
            )
        url = "https://www.googleapis.com/drive/v3/files"
        all_files: list[dict[str, Any]] = []
        with httpx.Client(timeout=30.0) as client:
            page_token: Optional[str] = None
            while True:
                if page_token:
                    params["pageToken"] = page_token
                response = client.get(url, params=params, headers=headers)
                response.raise_for_status()
                payload = response.json()
                all_files.extend(payload.get("files", []))
                page_token = payload.get("nextPageToken")
                if not page_token:
                    break
        return all_files

    def _download_drive_file(
        self, file_id: str, mime_type: str, token: Optional[str], api_key: Optional[str]
    ) -> bytes:
        export_map = {
            "application/vnd.google-apps.document": "text/plain",
            "application/vnd.google-apps.spreadsheet": "text/csv",
        }
        headers: dict[str, str] = {}
        params: dict[str, str] = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        elif api_key:
            params["key"] = api_key
        with httpx.Client(timeout=60.0) as client:
            if mime_type in export_map:
                url = f"https://www.googleapis.com/drive/v3/files/{file_id}/export"
                params["mimeType"] = export_map[mime_type]
                response = client.get(url, params=params, headers=headers)
            else:
                url = f"https://www.googleapis.com/drive/v3/files/{file_id}"
                params["alt"] = "media"
                response = client.get(url, params=params, headers=headers)
            response.raise_for_status()
            return response.content

    @staticmethod
    def _extract_text_pdf(pdf_bytes: bytes) -> str:
        try:
            import fitz  # PyMuPDF

            doc = fitz.open(stream=pdf_bytes, filetype="pdf")
            text = []
            for page in doc:
                text.append(page.get_text("text"))
            return "\n".join(text).strip()
        except Exception:
            return ""

    @staticmethod
    def _extract_text_docx(docx_bytes: bytes) -> str:
        try:
            with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
                with zf.open("word/document.xml") as f:
                    tree = ET.parse(f)
                    root = tree.getroot()
                    text_nodes = root.findall(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t")
                    return "\n".join(node.text for node in text_nodes if node.text).strip()
        except Exception:
            return ""

    @staticmethod
    def _extract_text_xlsx(xlsx_bytes: bytes) -> str:
        # Minimal extractor: supports CSV-exported sheets and simple sharedStrings content.
        try:
            with zipfile.ZipFile(io.BytesIO(xlsx_bytes)) as zf:
                parts = []
                if "xl/sharedStrings.xml" in zf.namelist():
                    with zf.open("xl/sharedStrings.xml") as f:
                        tree = ET.parse(f)
                        root = tree.getroot()
                        text_nodes = root.findall(".//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")
                        parts.extend(node.text for node in text_nodes if node.text)
                return "\n".join(parts).strip()
        except Exception:
            return ""

    @staticmethod
    def _extract_text_by_type(name: str, mime_type: str, content: bytes) -> tuple[str, str]:
        lower = name.lower()
        if lower.endswith(".pdf") or mime_type == "application/pdf":
            text = RecipeExecutor._extract_text_pdf(content)
            return text, "pymupdf"
        if lower.endswith(".docx"):
            text = RecipeExecutor._extract_text_docx(content)
            return text, "docx-xml"
        if lower.endswith(".xlsx") or mime_type in (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "text/csv",
        ):
            text = RecipeExecutor._extract_text_xlsx(content)
            if not text and mime_type == "text/csv":
                text = content.decode("utf-8", errors="ignore")
            return text, "xlsx/csv"
        if lower.endswith(".txt"):
            return content.decode("utf-8", errors="ignore"), "plain-text"
        return "", "unsupported"

    @staticmethod
    def _call_ocr_endpoint(ocr_endpoint: str, document_name: str, content: bytes) -> str:
        files = {"file": (document_name, content, "application/octet-stream")}
        with httpx.Client(timeout=120.0) as client:
            response = client.post(ocr_endpoint, files=files)
            response.raise_for_status()
            payload = response.json()
        if isinstance(payload, dict):
            text = payload.get("text") or payload.get("extracted_text") or ""
            if isinstance(text, str):
                return text
        return ""

    def _extract_metadata_with_model(
        self,
        text: str,
        metadata_schema_json: str,
        model_name: str,
    ) -> dict[str, Any]:
        if not text.strip():
            return {}
        schema_hint = metadata_schema_json.strip() if metadata_schema_json else '{"fields":[]}'
        prompt = (
            "Extract metadata as strict JSON only.\n"
            "Use this target schema as guidance:\n"
            f"{schema_hint}\n\n"
            "If schema has no fields, infer useful entities with proper primitive types.\n"
            "Return only valid JSON object with no markdown."
        )
        user_text = text[:12000]
        if model_name.startswith("gemini-") and ChatGoogleGenerativeAI and settings.GOOGLE_API_KEY:
            llm = ChatGoogleGenerativeAI(model=model_name, api_key=settings.GOOGLE_API_KEY, temperature=0)
        else:
            llm = ChatOllama(
                model=model_name or settings.OLLAMA_MODEL,
                base_url=settings.OLLAMA_BASE_URL,
                temperature=0,
            )
        response = llm.invoke([SystemMessage(content=prompt), HumanMessage(content=user_text)])
        content = str(getattr(response, "content", "") or "").strip()
        if content.startswith("```"):
            content = content.strip("`")
            content = content.replace("json", "", 1).strip()
        try:
            parsed = json.loads(content)
            return parsed if isinstance(parsed, dict) else {"raw": parsed}
        except Exception:
            return {"raw_text": content}

    @staticmethod
    def _split_chunks(text: str, chunk_size: int = 1200, overlap: int = 200) -> list[str]:
        clean = text.strip()
        if not clean:
            return []
        chunks: list[str] = []
        step = max(chunk_size - overlap, 1)
        for i in range(0, len(clean), step):
            chunk = clean[i : i + chunk_size]
            if chunk:
                chunks.append(chunk)
        return chunks

    @staticmethod
    def _embed_with_ollama(text: str, model_name: str) -> list[float]:
        with httpx.Client(timeout=60.0) as client:
            response = client.post(
                f"{settings.OLLAMA_BASE_URL}/api/embeddings",
                json={"model": model_name or settings.OLLAMA_MODEL, "prompt": text},
            )
            response.raise_for_status()
            payload = response.json()
        emb = payload.get("embedding")
        if isinstance(emb, list):
            return [float(x) for x in emb]
        return []

    @staticmethod
    def _embed_with_google(text: str, model_name: str) -> list[float]:
        if not settings.GOOGLE_API_KEY:
            return []
        model = model_name or "text-embedding-004"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:embedContent"
        params = {"key": settings.GOOGLE_API_KEY}
        body = {"content": {"parts": [{"text": text}]}}
        with httpx.Client(timeout=60.0) as client:
            response = client.post(url, params=params, json=body)
            response.raise_for_status()
            payload = response.json()
        values = payload.get("embedding", {}).get("values", [])
        return [float(x) for x in values] if isinstance(values, list) else []

    def _embed_text(self, text: str, provider: str, model_name: str) -> tuple[list[float], str | None]:
        try:
            if provider == "google":
                emb = self._embed_with_google(text, model_name)
                if not emb:
                    return [], "Google embedding returned empty vector."
                return emb, None
            if provider == "aws":
                return [], "AWS embedding provider is not configured yet. Use Ollama or Google for now."
            emb = self._embed_with_ollama(text, model_name)
            if not emb:
                return [], "Ollama embedding returned empty vector."
            return emb, None
        except Exception as exc:
            return [], str(exc)

    def _build_node_map(self, recipe: Recipe) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for node in recipe.nodes or []:
            tile = (node or {}).get("tile_type")
            if tile and tile not in out:
                out[tile] = node
        return out

    def execute_knowledge_base_recipe(self, recipe: Recipe, run: RecipeRun) -> RecipeRun:
        node_map = self._build_node_map(recipe)
        source_node = node_map.get("data_source", {})
        dataset_node = node_map.get("dataset", {})
        processing_node = node_map.get("data_processing", {})
        kb_node = node_map.get("knowledge_base", {})

        source_cfg = source_node.get("config", {}) if isinstance(source_node, dict) else {}
        dataset_cfg = dataset_node.get("config", {}) if isinstance(dataset_node, dict) else {}
        processing_cfg = processing_node.get("config", {}) if isinstance(processing_node, dict) else {}
        kb_cfg = kb_node.get("config", {}) if isinstance(kb_node, dict) else {}

        dataset_key = str(dataset_cfg.get("dataset_key") or token_hex(12))
        run_meta = dict(run.run_metadata or {})
        run_meta["dataset_key"] = dataset_key
        run.run_metadata = run_meta
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)

        if self.supabase.enabled:
            self.supabase.log_run(recipe.id, run.run_id, recipe.name, recipe.recipe_type)
        self._log_stage(run, "init", "ok", {"dataset_key": dataset_key})

        # Check for dataset name collision BEFORE doing any work
        dataset_name_requested = str(dataset_cfg.get("dataset_name") or "").strip()
        folder_link = str(source_cfg.get("drive_folder_link") or "").strip()

        # Dataset name collision check — warn if same name exists with a different source
        if dataset_name_requested and self.supabase.enabled:
            existing = self.supabase.fetch_dataset_by_name(dataset_name_requested)
            if existing:
                existing_link = str(existing.get("source_link") or "")
                if existing_link and existing_link != folder_link:
                    # Different source → flag as warning in logs so the frontend can surface it
                    self._log_stage(run, "init", "warning", {
                        "dataset_name_collision": True,
                        "dataset_name": dataset_name_requested,
                        "existing_source": existing_link,
                        "new_source": folder_link,
                        "reason": (
                            f"Dataset '{dataset_name_requested}' already exists but points to a "
                            f"different source. The existing record will be updated."
                        ),
                    })
                else:
                    # Same source — safe to reuse existing dataset_key
                    dataset_key = str(existing.get("dataset_key") or dataset_key)
                    run_meta["dataset_key"] = dataset_key
                    run.run_metadata = run_meta
                    self.db.add(run); self.db.commit(); self.db.refresh(run)

        folder_id = self._folder_id_from_link(folder_link)
        if not folder_id:
            self._log_stage(run, "data_source", "error", {"reason": "Invalid Google Drive folder link"})
            run.status = "failed"
            self.db.add(run); self.db.commit(); self.db.refresh(run)
            return run

        # Resolve Google credentials (SA token preferred, API key as fallback)
        try:
            drive_token, drive_api_key = self._get_drive_auth()
        except RuntimeError as exc:
            self._log_stage(run, "data_source", "error", {"reason": str(exc)})
            run.status = "failed"
            self.db.add(run); self.db.commit(); self.db.refresh(run)
            return run

        if not drive_token and not drive_api_key:
            self._log_stage(
                run, "data_source", "error",
                {"reason": (
                    "No Google credentials configured. "
                    "Add GOOGLE_SERVICE_ACCOUNT_FILE (recommended) or "
                    "GOOGLE_DRIVE_API_KEY to backend/.env"
                )},
            )
            run.status = "failed"
            self.db.add(run); self.db.commit(); self.db.refresh(run)
            return run

        auth_method = "service_account" if drive_token else "api_key"
        self._log_stage(run, "data_source", "started", {"folder_id": folder_id, "auth": auth_method})
        try:
            drive_files = self._list_drive_files(folder_id, drive_token, drive_api_key)
        except Exception as exc:
            self._log_stage(run, "data_source", "error", {"reason": str(exc)})
            run.status = "failed"
            self.db.add(run)
            self.db.commit()
            self.db.refresh(run)
            return run

        allowed_patterns = (".pdf", ".doc", ".docx", ".xlsx", ".xls", ".csv")
        candidate_files = [
            f
            for f in drive_files
            if str(f.get("name", "")).lower().endswith(allowed_patterns)
            or str(f.get("mimeType", "")).startswith("application/vnd.google-apps.")
        ]
        self._log_stage(
            run,
            "data_source",
            "ok",
            {"files_total": len(drive_files), "files_selected": len(candidate_files)},
        )

        documents: list[RecipeDocument] = []
        for item in candidate_files:
            file_id = str(item.get("id", ""))
            name = str(item.get("name", "unnamed"))
            mime_type = str(item.get("mimeType", ""))
            doc = RecipeDocument(
                document_id=token_hex(12),
                file_id=file_id,
                name=name,
                mime_type=mime_type,
                content_bytes=b"",
            )
            try:
                doc.content_bytes = self._download_drive_file(file_id, mime_type, drive_token, drive_api_key)
                documents.append(doc)
                self._log_document(run, dataset_key, doc, "download", "ok", {"mime_type": mime_type})
            except Exception as exc:
                self._log_document(run, dataset_key, doc, "download", "error", {"reason": str(exc)})

        # Stage: Dataset + OCR/text extraction
        ocr_mode = str(dataset_cfg.get("ocr_mode") or "pymupdf")
        ocr_endpoint = str(dataset_cfg.get("ocr_endpoint") or "").strip()
        metadata_model = str(dataset_cfg.get("metadata_model") or settings.OLLAMA_MODEL)
        metadata_schema_json = str(dataset_cfg.get("metadata_schema_json") or '{"fields":[]}')
        self._log_stage(run, "dataset", "started", {"documents": len(documents), "ocr_mode": ocr_mode})

        processed_docs: list[RecipeDocument] = []
        for doc in documents:
            text, extractor_name = self._extract_text_by_type(doc.name, doc.mime_type, doc.content_bytes)
            if not text and ocr_mode == "endpoint" and ocr_endpoint:
                try:
                    text = self._call_ocr_endpoint(ocr_endpoint, doc.name, doc.content_bytes)
                    extractor_name = "ocr-endpoint"
                except Exception as exc:
                    self._log_document(run, dataset_key, doc, "ocr", "error", {"reason": str(exc)})
            if not text:
                self._log_document(
                    run,
                    dataset_key,
                    doc,
                    "ocr",
                    "error",
                    {"reason": "Unable to extract text", "extractor": extractor_name},
                )
                continue

            doc.text = text
            self._log_document(
                run,
                dataset_key,
                doc,
                "ocr",
                "ok",
                {"extractor": extractor_name, "char_count": len(text)},
            )
            self.supabase.store_ocr_text(
                run_id=run.run_id,
                dataset_key=dataset_key,
                document_id=doc.document_id,
                document_name=doc.name,
                text=doc.text,
            )

            try:
                metadata = self._extract_metadata_with_model(doc.text, metadata_schema_json, metadata_model)
                doc.metadata = metadata
                self.supabase.store_metadata(
                    run_id=run.run_id,
                    dataset_key=dataset_key,
                    document_id=doc.document_id,
                    document_name=doc.name,
                    metadata_json=metadata,
                )
                self._log_document(
                    run,
                    dataset_key,
                    doc,
                    "metadata",
                    "ok",
                    {"metadata_keys": list(metadata.keys())[:20]},
                )
            except Exception as exc:
                doc.metadata = {}
                self._log_document(run, dataset_key, doc, "metadata", "error", {"reason": str(exc)})

            processed_docs.append(doc)

        self._log_stage(
            run,
            "dataset",
            "ok",
            {"documents_processed": len(processed_docs), "dataset_key": dataset_key},
        )

        # Persist dataset record to Supabase (fire-and-forget; errors are non-fatal)
        if self.supabase.enabled:
            kb_cfg_now = kb_node.get("config", {}) if isinstance(kb_node, dict) else {}
            _ok, _err = self.supabase.store_dataset(
                dataset_key=dataset_key,
                dataset_name=str(dataset_cfg.get("dataset_name") or dataset_key),
                run_id=run.run_id,
                recipe_id=recipe.id,
                source_type=str(source_cfg.get("source_type") or "google_drive"),
                source_link=str(source_cfg.get("drive_folder_link") or ""),
                file_count=len(processed_docs),
                collection_name=str(kb_cfg_now.get("collection_name") or kb_cfg_now.get("index_name") or ""),
                vector_name=str(kb_cfg_now.get("index_name") or "") if kb_cfg_now.get("collection_name") else "",
            )
            if not _ok:
                import logging as _logging
                _logging.getLogger(__name__).warning("store_dataset failed: %s", _err)

        # Stage: Data Processing (embeddings)
        provider = str(processing_cfg.get("embedding_provider") or "ollama").lower()
        embedding_model = str(processing_cfg.get("embedding_model") or settings.OLLAMA_MODEL)
        self._log_stage(run, "data_processing", "started", {"provider": provider, "model": embedding_model})
        vector_points: list[dict[str, Any]] = []
        for doc in processed_docs:
            chunks = self._split_chunks(doc.text)
            if not chunks:
                self._log_document(run, dataset_key, doc, "embedding", "error", {"reason": "No text chunks"})
                continue
            for idx, chunk in enumerate(chunks):
                vector, err = self._embed_text(chunk, provider, embedding_model)
                if err or not vector:
                    self._log_document(
                        run,
                        dataset_key,
                        doc,
                        "embedding",
                        "error",
                        {"reason": err or "embedding empty", "chunk_index": idx},
                    )
                    continue
                point_id = token_hex(12)
                vector_points.append(
                    {
                        "id": point_id,
                        "vector": vector,
                        "payload": {
                            "run_id": run.run_id,
                            "dataset_key": dataset_key,
                            "document_id": doc.document_id,
                            "document_name": doc.name,
                            "chunk_index": idx,
                            "chunk_text": chunk,
                            "metadata": doc.metadata or {},
                        },
                    }
                )
                doc.qdrant_point_id = point_id
                self._log_document(
                    run,
                    dataset_key,
                    doc,
                    "embedding",
                    "ok",
                    {"chunk_index": idx, "vector_size": len(vector)},
                )
        self._log_stage(run, "data_processing", "ok", {"points_prepared": len(vector_points)})

        # Stage: Knowledge Base push to Qdrant
        qdrant_endpoint = str(kb_cfg.get("vector_db_endpoint") or settings.QDRANT_URL or "").strip()
        qdrant_api_key = str(kb_cfg.get("vector_db_api_key") or settings.QDRANT_API_KEY or "").strip()
        # collection_name → top-level Qdrant collection
        # index_name      → named vector within that collection (may be empty for single-vector collections)
        collection_name = str(kb_cfg.get("collection_name") or kb_cfg.get("index_name") or "").strip()
        vector_name = str(kb_cfg.get("index_name") or "").strip() if kb_cfg.get("collection_name") else ""
        self._log_stage(run, "knowledge_base", "started", {
            "collection_name": collection_name,
            "vector_name": vector_name,
        })
        ok, err = QdrantService.upsert_points(
            collection_name=collection_name,
            points=vector_points,
            endpoint=qdrant_endpoint,
            api_key=qdrant_api_key,
            vector_name=vector_name or None,
        )
        if not ok:
            self._log_stage(run, "knowledge_base", "error", {"reason": err or "Qdrant upsert failed"})
            run.status = "failed"
            self.db.add(run)
            self.db.commit()
            self.db.refresh(run)
            return run

        self._log_stage(run, "knowledge_base", "ok", {"points_upserted": len(vector_points)})
        run.status = "completed"
        run_meta = dict(run.run_metadata or {})
        run_meta["completed_at"] = self._now()
        run_meta["documents_total"] = len(processed_docs)
        run_meta["points_upserted"] = len(vector_points)
        run_meta["dataset_key"] = dataset_key
        run.run_metadata = run_meta
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)
        return run

    def execute_recipe_run(self, recipe_id: int, run_id: str) -> RecipeRun | None:
        recipe = self.db.query(Recipe).filter(Recipe.id == recipe_id).first()
        run = self.db.query(RecipeRun).filter(RecipeRun.run_id == run_id).first()
        if not recipe or not run:
            return None
        run.status = "running"
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)
        try:
            if recipe.recipe_type != "knowledge_base":
                self._log_stage(run, "recipe", "error", {"reason": f"Unsupported recipe type: {recipe.recipe_type}"})
                run.status = "failed"
                self.db.add(run)
                self.db.commit()
                self.db.refresh(run)
                return run
            return self.execute_knowledge_base_recipe(recipe, run)
        except Exception as exc:
            self._log_stage(run, "recipe", "error", {"reason": str(exc)})
            run.status = "failed"
            self.db.add(run)
            self.db.commit()
            self.db.refresh(run)
            return run
