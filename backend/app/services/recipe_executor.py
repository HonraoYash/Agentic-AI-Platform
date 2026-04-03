"""Recipe stage executor for knowledge base pipelines."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import time
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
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
from app.services.embedding_catalog import default_model_id, get_model_by_id
from app.services.qdrant_service import QdrantService
from app.services.recipe_run_artifacts import (
    chunk_text_by_tokens,
    list_embeddings_payloads,
    list_ocr_payloads,
    store_embeddings_document_payload,
    store_ocr_document_payload,
)
from app.services.supabase_logger import SupabaseLogger

# Namespace for deterministic Qdrant point IDs (UUID v5) per collection + chunk_id
_QDRANT_POINT_ID_NS = uuid.UUID("8c2f2c8e-9b1d-5f4e-a7c6-1e2d3a4b5c6d")

try:
    from langchain_google_genai import ChatGoogleGenerativeAI
except Exception:  # pragma: no cover - optional at runtime
    ChatGoogleGenerativeAI = None

# Browser-like UA for link-shared Drive downloads (uc?export=download, Docs/Sheets export).
_DRIVE_PUBLIC_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
_DRIVE_PUBLIC_HEADERS = {"User-Agent": _DRIVE_PUBLIC_UA, "Accept": "*/*"}


@dataclass
class RecipeDocument:
    """In-memory representation of an ingested document."""

    document_id: str
    file_id: str
    name: str
    mime_type: str
    content_bytes: bytes
    text: str = ""
    drive_modified_time: str = ""
    metadata: dict[str, Any] | None = None
    embedding: list[float] | None = None
    qdrant_point_id: str | None = None


class RecipeExecutor:
    """Executes recipe stages without affecting existing app logic."""

    def __init__(self, db: Session):
        self.db = db
        self.supabase = SupabaseLogger()

    def _check_cancelled(self, run: RecipeRun) -> bool:
        """
        Re-fetch the run from the DB to see if it was cancelled externally.
        Returns True if the run is in a cancelled/failed state so the executor
        can exit early between stages.
        """
        self.db.expire(run)  # evict SQLAlchemy cache so we read fresh DB value
        fresh = self.db.query(RecipeRun).filter(RecipeRun.run_id == run.run_id).first()
        return fresh is not None and fresh.status == "cancelled"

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

    @staticmethod
    def _resolve_google_service_account_path() -> Optional[str]:
        """Absolute path to SA JSON if it exists (cwd-independent)."""
        raw = (settings.GOOGLE_SERVICE_ACCOUNT_FILE or "").strip()
        if not raw:
            return None
        p = Path(raw).expanduser()
        backend_root = Path(__file__).resolve().parents[2]
        candidates = [p]
        if not p.is_absolute():
            candidates.append(backend_root / p)
        for c in candidates:
            try:
                rp = c.resolve()
            except OSError:
                continue
            if rp.is_file():
                return str(rp)
        return None

    def _get_drive_auth(self) -> tuple[Optional[str], Optional[str]]:
        """Return (bearer_token, api_key).

        Service Account is tried first (works for folders shared with the SA).
        Without SA, listing still uses GOOGLE_DRIVE_API_KEY / GOOGLE_API_KEY; downloads use
        public link URLs when there is no bearer token (link-shared folders).
        """
        sa_path = self._resolve_google_service_account_path()
        if sa_path:
            try:
                from google.auth.transport.requests import Request as GoogleRequest  # type: ignore[import]
                from google.oauth2 import service_account  # type: ignore[import]

                creds = service_account.Credentials.from_service_account_file(
                    sa_path,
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

    @staticmethod
    def _ocr_fingerprint(processing_cfg: dict[str, Any]) -> str:
        mode = str(processing_cfg.get("ocr_mode") or "pymupdf")
        ep = str(processing_cfg.get("ocr_endpoint") or "").strip()
        return hashlib.sha256(f"{mode}|{ep}".encode()).hexdigest()[:16]

    @staticmethod
    def _ocr_payload_matches_drive_version(payload: dict[str, Any], doc: RecipeDocument) -> bool:
        """Reuse OCR only if Drive file revision matches (or both times unknown — legacy)."""
        p_mtime = str(payload.get("drive_modified_time") or "")
        d_mtime = str(doc.drive_modified_time or "")
        if d_mtime and p_mtime:
            return p_mtime == d_mtime
        if not d_mtime and not p_mtime:
            return True
        return False

    @staticmethod
    def _remap_ocr_chunks_for_new_document(
        prev: dict[str, Any], new_document_id: str
    ) -> list[dict[str, Any]] | None:
        chunks_in = prev.get("chunks")
        if not isinstance(chunks_in, list) or not chunks_in:
            return None
        out: list[dict[str, Any]] = []
        for ch in chunks_in:
            if not isinstance(ch, dict):
                continue
            txt = str(ch.get("text") or "").strip()
            if not txt:
                continue
            old_cid = str(ch.get("chunk_id") or "")
            if "_" in old_cid:
                suffix = old_cid.rsplit("_", 1)[-1]
            else:
                suffix = f"c{len(out)}"
            out.append({"chunk_id": f"{new_document_id}_{suffix}", "text": txt})
        return out or None

    def _list_drive_files(
        self, folder_id: str, token: Optional[str], api_key: Optional[str]
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "q": f"'{folder_id}' in parents and trashed = false",
            "fields": "files(id,name,mimeType,webViewLink,modifiedTime)",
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
        timeout = httpx.Timeout(60.0, connect=15.0)
        max_pages = 500  # safety cap — avoids infinite pagination loops
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            page_token: Optional[str] = None
            prev_token: Optional[str] = None
            for _page in range(max_pages):
                if page_token:
                    params["pageToken"] = page_token
                elif "pageToken" in params:
                    del params["pageToken"]
                response = client.get(url, params=params, headers=headers)
                response.raise_for_status()
                payload = response.json()
                all_files.extend(payload.get("files", []))
                next_tok = payload.get("nextPageToken")
                if not next_tok:
                    break
                if next_tok == page_token or next_tok == prev_token:
                    break
                prev_token = page_token
                page_token = next_tok
        return all_files

    def _raise_if_drive_html_login_wall(self, response: httpx.Response) -> None:
        ctype = (response.headers.get("content-type") or "").lower()
        if "text/html" not in ctype:
            return
        body = (response.text or "").lower()
        if "sign in" in body or "accounts.google.com" in body:
            raise RuntimeError(
                "Google returned a sign-in wall instead of the file. "
                "Share the folder as Anyone with the link (Viewer), or set GOOGLE_SERVICE_ACCOUNT_FILE."
            )

    def _finalize_drive_uc_download(
        self,
        client: httpx.Client,
        base_url: str,
        response: httpx.Response,
        headers: dict[str, str],
    ) -> bytes:
        """Handle `uc?export=download` interstitial (virus-scan confirm) for large files."""
        ctype = (response.headers.get("content-type") or "").lower()
        if "text/html" not in ctype:
            return response.content
        body = response.text or ""
        low = body.lower()
        m = re.search(r"confirm=([0-9A-Za-z_-]+)", body)
        if m and (
            "virus scan" in low
            or "download anyway" in low
            or "too large for google to scan" in low
            or "can't scan this file for viruses" in low
            or len(response.content) < 500_000
        ):
            retry_url = f"{base_url}&confirm={m.group(1)}"
            r2 = client.get(retry_url, headers=headers)
            r2.raise_for_status()
            c2 = (r2.headers.get("content-type") or "").lower()
            if "text/html" in c2 and len(r2.content) < 8000:
                raise RuntimeError(
                    "Google Drive still returned HTML after virus-scan confirm. "
                    "Share the file as Anyone with the link, use a service account, "
                    "or try a smaller export."
                )
            return r2.content
        self._raise_if_drive_html_login_wall(response)
        if len(response.content) < 50000:
            raise RuntimeError(
                "Public Drive download returned HTML instead of file bytes. "
                "Share the folder as Anyone with the link (Viewer), or set GOOGLE_SERVICE_ACCOUNT_FILE."
            )
        return response.content

    def _download_drive_file_public_link(self, file_id: str, mime_type: str) -> bytes:
        """
        Download without OAuth, using the same URLs browsers use for link-shared files.
        Requires the file/folder to be shared with “Anyone with the link” (Viewer).
        """
        timeout = httpx.Timeout(120.0, connect=15.0)
        headers = _DRIVE_PUBLIC_HEADERS
        with httpx.Client(timeout=timeout, trust_env=False, follow_redirects=True) as client:
            if mime_type == "application/vnd.google-apps.document":
                url = f"https://docs.google.com/document/d/{file_id}/export?format=txt"
                r = client.get(url, headers=headers)
                r.raise_for_status()
                self._raise_if_drive_html_login_wall(r)
                return r.content
            if mime_type == "application/vnd.google-apps.spreadsheet":
                url = f"https://docs.google.com/spreadsheets/d/{file_id}/export?format=csv"
                r = client.get(url, headers=headers)
                r.raise_for_status()
                self._raise_if_drive_html_login_wall(r)
                return r.content
            base = f"https://drive.google.com/uc?export=download&id={file_id}"
            r = client.get(base, headers=headers)
            r.raise_for_status()
            return self._finalize_drive_uc_download(client, base, r, headers)

    def _download_drive_file(
        self,
        file_id: str,
        mime_type: str,
        token: Optional[str],
        _api_key: Optional[str],
    ) -> bytes:
        export_map = {
            "application/vnd.google-apps.document": "text/plain",
            "application/vnd.google-apps.spreadsheet": "text/csv",
        }
        if token:
            headers = {"Authorization": f"Bearer {token}"}
            params: dict[str, str] = {"supportsAllDrives": "true"}
            timeout = httpx.Timeout(120.0, connect=15.0)
            with httpx.Client(timeout=timeout, trust_env=False) as client:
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

        # Link-shared “Anyone with the link”: list via API key, download via public URLs (no `alt=media` + key).
        return self._download_drive_file_public_link(file_id, mime_type)

    @staticmethod
    def _extract_text_pdf(pdf_bytes: bytes) -> tuple[str, str, Optional[str]]:
        """
        Native PDF text first; if empty (typical for scanned / image-only PDFs), use
        PyMuPDF's Tesseract integration (``get_textpage_ocr``).
        Returns ``(text, extractor_label, optional_detail_for_errors)``.
        """
        from app.platform_paths import ensure_tesseract_on_path

        ensure_tesseract_on_path()
        if not pdf_bytes or len(pdf_bytes) < 8:
            return "", "pymupdf-empty-bytes", None
        try:
            import fitz  # PyMuPDF

            doc = fitz.open(stream=pdf_bytes, filetype="pdf")
            if doc.is_encrypted and not doc.authenticate(""):
                return "", "pymupdf-encrypted", None

            native_parts: list[str] = []
            for page in doc:
                native_parts.append(page.get_text("text") or "")
            native = "\n".join(native_parts).strip()
            if native:
                return native, "pymupdf", None

            ocr_parts: list[str] = []
            ocr_errors: list[str] = []
            for page in doc:
                try:
                    tp = page.get_textpage_ocr(dpi=200, language="eng", full=True)
                    ocr_parts.append(page.get_text(textpage=tp) or "")
                except Exception as exc:
                    msg = str(exc).strip() or repr(exc)
                    if msg:
                        ocr_errors.append(msg[:400])
                    continue
            ocr_text = "\n".join(ocr_parts).strip()
            if ocr_text:
                return ocr_text, "pymupdf+ocr", None
            if ocr_errors:
                uniq = list(dict.fromkeys(ocr_errors))[:3]
                return "", "pymupdf+ocr-failed", "; ".join(uniq)
            return "", "pymupdf+ocr-empty", None
        except Exception as exc:
            err = str(exc).strip()[:800]
            return "", "pymupdf-corrupt", err or None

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
    def _ocr_failure_hint(
        extractor: str,
        file_name: str,
        mime_type: str,
        detail: Optional[str] = None,
    ) -> str:
        lower = file_name.lower()
        if extractor == "pymupdf-encrypted":
            return (
                "PDF is password-protected. Remove encryption or supply a password (not supported in tile yet)."
            )
        if extractor == "pymupdf+ocr-failed":
            msg = (
                "Tesseract OCR failed on every PDF page (PyMuPDF). "
                "Check eng.traineddata / TESSDATA_PREFIX, or use an OCR Endpoint URL on Data Processing."
            )
            return f"{msg} Details: {detail}" if detail else msg
        if extractor == "pymupdf-corrupt":
            return (
                "PyMuPDF could not open this PDF. "
                f"{detail or 'File may be corrupt, truncated, or not a real PDF.'}"
            )
        if extractor == "pymupdf-empty-bytes":
            return "PDF has no bytes after download (empty file)."
        if extractor == "pymupdf+ocr-empty":
            return (
                "PDF has no selectable text and OCR returned no characters on any page. "
                "Try `tesseract --list-langs` (need `eng`), or an OCR Endpoint URL for cloud OCR."
            )
        if extractor == "legacy-office-not-supported":
            return "Legacy .doc / .xls is not supported — save as .docx / .xlsx or PDF."
        if extractor == "unsupported":
            return f"Unsupported type for text extract: {file_name!r} ({mime_type!r})."
        if lower.endswith(".pdf") or mime_type == "application/pdf":
            base = (
                "No text from this PDF after native extract + Tesseract OCR (via PyMuPDF). "
                "Common causes: (1) Tesseract not installed — macOS: brew install tesseract; "
                "Linux: apt-get install -y tesseract-ocr; (2) corrupt or non-PDF bytes; "
                "(3) OCR Endpoint URL on the Data Processing tile."
            )
            return f"{base} Extra: {detail}" if detail else base
        return (
            f"No extractable text (extractor={extractor}). "
            "For image-heavy files, use OCR Engine → Custom OCR Endpoint or install Tesseract for PDF OCR."
        )

    @staticmethod
    def _extract_text_by_type(name: str, mime_type: str, content: bytes) -> tuple[str, str, Optional[str]]:
        lower = name.lower()
        # Google-native files are *downloaded* as text/plain or text/csv via export, but the
        # Drive listing still returns the Apps MIME — match that here or text is always empty.
        if mime_type == "application/vnd.google-apps.document":
            return content.decode("utf-8", errors="ignore"), "google-docs-export", None
        if mime_type == "application/vnd.google-apps.spreadsheet":
            return content.decode("utf-8", errors="ignore"), "google-sheets-export", None
        if lower.endswith(".pdf") or mime_type == "application/pdf":
            return RecipeExecutor._extract_text_pdf(content)
        if lower.endswith(".docx"):
            text = RecipeExecutor._extract_text_docx(content)
            return text, "docx-xml", None
        if lower.endswith(".csv") or mime_type == "text/csv":
            return content.decode("utf-8", errors="ignore"), "csv", None
        if lower.endswith(".xlsx") or mime_type in (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ):
            text = RecipeExecutor._extract_text_xlsx(content)
            return text, "xlsx/csv", None
        if lower.endswith(".txt") or mime_type == "text/plain":
            return content.decode("utf-8", errors="ignore"), "plain-text", None
        if lower.endswith((".doc", ".xls")):
            return "", "legacy-office-not-supported", None
        return "", "unsupported", None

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
    def _document_text_chunks(text: str, processing_cfg: dict[str, Any]) -> list[str]:
        """Split document text for embedding; optional sliding windows from Data Processing tile."""
        clean = (text or "").strip()
        if not clean:
            return []
        if bool(processing_cfg.get("enable_chunking")):
            try:
                cs = int(processing_cfg.get("chunk_size") or 2000)
            except (TypeError, ValueError):
                cs = 2000
            try:
                ov = int(processing_cfg.get("chunk_overlap") or 200)
            except (TypeError, ValueError):
                ov = 200
            return RecipeExecutor._split_chunks(clean, chunk_size=max(cs, 100), overlap=max(0, ov))
        # One segment per document — CLIP path truncates per request
        return [clean]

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
    def _normalize_google_embedding_model_id(model_name: str | None) -> str:
        """Map legacy names and strip ListModels-style `models/` prefix for embedContent URLs."""
        raw = (model_name or "gemini-embedding-001").strip()
        if raw.startswith("models/"):
            raw = raw[len("models/") :]
        legacy = {
            "text-embedding-004": "gemini-embedding-001",
            "text-embedding-005": "gemini-embedding-001",
        }
        return legacy.get(raw, raw)

    @staticmethod
    def _embed_with_google(text: str, model_name: str) -> tuple[list[float], str | None]:
        if not settings.GOOGLE_API_KEY:
            return [], "GOOGLE_API_KEY is not set in backend/.env (required for Google embeddings)."
        model = RecipeExecutor._normalize_google_embedding_model_id(model_name or "gemini-embedding-001")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:embedContent"
        params = {"key": settings.GOOGLE_API_KEY}
        body = {"content": {"parts": [{"text": text}]}}
        with httpx.Client(timeout=60.0) as client:
            response = client.post(url, params=params, json=body)
            response.raise_for_status()
            payload = response.json()
        emb_obj = payload.get("embedding")
        if isinstance(emb_obj, dict):
            values = emb_obj.get("values", [])
        else:
            values = []
        if isinstance(values, list) and values:
            return [float(x) for x in values], None
        return [], f"Google embedContent returned no values (check model id: {model})."

    @staticmethod
    def _truncate_for_clip_text(text: str, max_chars: int = 280) -> str:
        """CLIP uses ~77 tokens; long chunks break the free Inference API."""
        t = text.strip()
        if len(t) <= max_chars:
            return t
        return t[: max_chars - 1].rsplit(" ", 1)[0] + "…"

    @staticmethod
    def _hf_api_token() -> str:
        """HF token from pydantic-settings *or* raw os.environ (avoids alias / cwd issues)."""
        t = (settings.HUGGINGFACE_API_TOKEN or "").strip()
        if t:
            return t
        return (os.environ.get("HUGGINGFACE_API_TOKEN") or os.environ.get("HF_TOKEN") or "").strip()

    @staticmethod
    def _parse_hf_embedding_vector(data: Any) -> tuple[list[float] | None, str | None]:
        """Normalize HF JSON into one 1-D float vector (mean-pool CLIP seq outputs)."""
        if data is None:
            return None, "null response"
        # huggingface_hub returns numpy arrays or torch tensors depending on environment
        if hasattr(data, "detach") and callable(getattr(data, "detach", None)):
            try:
                data = data.detach().cpu().tolist()
            except Exception:
                pass
        elif hasattr(data, "tolist") and callable(getattr(data, "tolist", None)) and not isinstance(
            data, (dict, list, str, bytes)
        ):
            try:
                data = data.tolist()
            except Exception:
                pass
        if isinstance(data, dict):
            if "error" in data:
                return None, str(data.get("error", data))
            for key in ("embeddings", "embedding", "last_hidden_state", "tensor", "predictions"):
                if key in data:
                    return RecipeExecutor._parse_hf_embedding_vector(data[key])
            return None, f"unrecognized dict keys: {list(data.keys())[:8]}"
        if isinstance(data, list):
            if not data:
                return None, "empty list"
            # Flat vector
            if all(isinstance(x, (int, float)) for x in data):
                return [float(x) for x in data], None
            # Matrix: list of rows, each row numeric (e.g. CLIP 77×512) → mean-pool
            if all(isinstance(row, list) and row for row in data):
                if all(isinstance(x, (int, float)) for row in data for x in row):
                    dim = len(data[0])
                    if all(len(row) == dim for row in data):
                        acc = [0.0] * dim
                        for row in data:
                            for i, x in enumerate(row):
                                acc[i] += float(x)
                        n = float(len(data))
                        return [x / n for x in acc], None
            # Single row as vector
            return RecipeExecutor._parse_hf_embedding_vector(data[0])
        return None, f"unexpected type {type(data).__name__}"

    @staticmethod
    def _embed_with_huggingface(text: str, model_id: str) -> tuple[list[float], str | None]:
        """Embeddings via Hugging Face Inference (hub client routes to current provider endpoints)."""
        token = RecipeExecutor._hf_api_token()
        if not token:
            return [], (
                "No Hugging Face token found. Set HUGGINGFACE_API_TOKEN or HF_TOKEN in backend/.env, "
                "save the file, restart uvicorn from the backend folder, and ensure the process cwd loads that .env."
            )
        mid = (model_id or "sentence-transformers/clip-ViT-B-32").strip()
        clip_input = RecipeExecutor._truncate_for_clip_text(text)
        try:
            from huggingface_hub import InferenceClient

            client = InferenceClient(model=mid, token=token)
            for attempt in range(3):
                try:
                    out = client.feature_extraction(clip_input)
                except Exception as exc:
                    msg = str(exc)
                    if "429" in msg or "rate" in msg.lower():
                        wait_s = 5 * (attempt + 1)
                        if attempt < 2:
                            time.sleep(wait_s)
                            continue
                    return [], f"HuggingFace feature_extraction failed: {msg[:800]}"
                vec, err = RecipeExecutor._parse_hf_embedding_vector(out)
                if vec:
                    return vec, None
                return [], err or "HuggingFace returned no parseable embedding vector."
            return [], "HuggingFace embedding failed after retries."
        except ImportError:
            return [], (
                "huggingface_hub is not installed. Run `pip install -r requirements.txt` in `backend/` "
                "(Inference API now requires the hub client)."
            )


    @staticmethod
    def _embed_with_openai(text: str, model_name: str) -> tuple[list[float], str | None]:
        if not settings.OPENAI_API_KEY:
            return [], "OPENAI_API_KEY is not set in backend/.env."
        model = model_name or "text-embedding-3-small"
        with httpx.Client(timeout=60.0) as client:
            r = client.post(
                "https://api.openai.com/v1/embeddings",
                headers={
                    "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={"model": model, "input": text},
            )
            if r.status_code >= 400:
                return [], f"OpenAI embeddings HTTP {r.status_code}: {r.text[:400]}"
            payload = r.json()
        arr = payload.get("data") or []
        if arr and isinstance(arr[0].get("embedding"), list):
            return [float(x) for x in arr[0]["embedding"]], None
        return [], "OpenAI returned no embedding vector."

    def _embed_text(self, text: str, provider: str, model_name: str) -> tuple[list[float], str | None]:
        try:
            if provider == "google":
                return self._embed_with_google(text, model_name)
            if provider in ("huggingface", "hf"):
                return self._embed_with_huggingface(text, model_name)
            if provider == "openai":
                return self._embed_with_openai(text, model_name)
            if provider == "jina":
                return [], "Jina embedding provider is not wired yet — use huggingface (CLIP) or ollama."
            if provider == "aws":
                return [], "AWS embedding provider is not configured yet. Use Ollama, Google, OpenAI, or HuggingFace."
            emb = self._embed_with_ollama(text, model_name)
            if not emb:
                return [], "Ollama embedding returned empty vector (use an embedding model, e.g. nomic-embed-text)."
            return emb, None
        except Exception as exc:
            return [], str(exc)

    @staticmethod
    def _resolve_embedding_settings(
        kb_cfg: dict[str, Any], processing_cfg: dict[str, Any]
    ) -> tuple[str, str]:
        """
        Embedding provider/model live on the Knowledge Base tile in the UI.
        Older recipes may still set them on data_processing — merge both.
        """
        prov = str(
            kb_cfg.get("embedding_provider")
            or processing_cfg.get("embedding_provider")
            or "ollama"
        ).lower()
        model = str(
            kb_cfg.get("embedding_model")
            or processing_cfg.get("embedding_model")
            or ""
        ).strip()
        if model in ("text-embedding-004", "text-embedding-005"):
            model = "gemini-embedding-001"
        if not model:
            if prov == "google":
                model = "gemini-embedding-001"
            elif prov in ("huggingface", "hf"):
                model = "sentence-transformers/clip-ViT-B-32"
            elif prov == "openai":
                model = "text-embedding-3-small"
            elif prov == "ollama":
                model = "nomic-embed-text"
        return prov, model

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
        embedding_node = node_map.get("embedding", {})
        kb_node = node_map.get("knowledge_base", {})

        source_cfg = source_node.get("config", {}) if isinstance(source_node, dict) else {}
        dataset_cfg = dataset_node.get("config", {}) if isinstance(dataset_node, dict) else {}
        processing_cfg = processing_node.get("config", {}) if isinstance(processing_node, dict) else {}
        embedding_cfg = embedding_node.get("config", {}) if isinstance(embedding_node, dict) else {}
        kb_cfg = kb_node.get("config", {}) if isinstance(kb_node, dict) else {}

        if not node_map.get("embedding") and node_map.get("metadata_extraction"):
            self._log_stage(
                run,
                "init",
                "error",
                {
                    "reason": (
                        "This recipe still has a Metadata Extraction tile. Remove it and add an "
                        "Embedding tile, then save the recipe."
                    ),
                },
            )
            run.status = "failed"
            self.db.add(run)
            self.db.commit()
            self.db.refresh(run)
            return run

        if not node_map.get("embedding"):
            self._log_stage(
                run,
                "init",
                "error",
                {"reason": "Add an Embedding tile between Data Processing and Knowledge Base."},
            )
            run.status = "failed"
            self.db.add(run)
            self.db.commit()
            self.db.refresh(run)
            return run

        dataset_key = str(dataset_cfg.get("dataset_key") or token_hex(12))
        run_meta = dict(run.run_metadata or {})
        run_meta["dataset_key"] = dataset_key
        run_meta["recipe_id"] = recipe.id
        run_meta["recipe_type"] = recipe.recipe_type
        run_meta["dataset_name"] = str(dataset_cfg.get("dataset_name") or "").strip() or dataset_key
        run.run_metadata = run_meta
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)

        if not self.supabase.enabled:
            self._log_stage(
                run,
                "init",
                "error",
                {
                    "reason": (
                        "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required. "
                        "OCR chunks and embeddings are stored in Postgres (public.recipe_run_artifacts), not on disk."
                    ),
                },
            )
            run.status = "failed"
            self.db.add(run)
            self.db.commit()
            self.db.refresh(run)
            return run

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
        max_docs_raw = source_cfg.get("max_documents")
        try:
            max_docs = int(max_docs_raw) if max_docs_raw is not None else 0
        except (TypeError, ValueError):
            max_docs = 0
        if max_docs > 0:
            candidate_files = candidate_files[:max_docs]

        if not candidate_files:
            self._log_stage(
                run,
                "data_source",
                "error",
                {
                    "reason": (
                        "No supported files in this Drive folder. "
                        "Use PDF, DOCX, XLSX, CSV, TXT, Google Docs, or Google Sheets."
                    ),
                    "files_total": len(drive_files),
                    "files_selected": 0,
                },
            )
            run.status = "failed"
            self.db.add(run)
            self.db.commit()
            self.db.refresh(run)
            return run

        self._log_stage(
            run,
            "data_source",
            "ok",
            {
                "files_total": len(drive_files),
                "files_selected": len(candidate_files),
                "capped": max_docs > 0,
            },
        )
        run_meta_fs = dict(run.run_metadata or {})
        run_meta_fs["file_count"] = len(candidate_files)
        run.run_metadata = run_meta_fs
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)

        # Downloads are attributed to the Dataset tile in the UI.
        ocr_mode_hint = str(processing_cfg.get("ocr_mode") or "pymupdf")
        self._log_stage(
            run,
            "dataset",
            "started",
            {
                "phase": "download",
                "file_count": len(candidate_files),
                "ocr_mode": ocr_mode_hint,
            },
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
                drive_modified_time=str(item.get("modifiedTime") or ""),
            )
            cached_text: str | None = None
            if self.supabase.enabled and file_id:
                cached_text = self.supabase.fetch_ocr_cache(dataset_key, file_id)

            if cached_text:
                doc.text = cached_text
                documents.append(doc)
                self._log_document(
                    run,
                    dataset_key,
                    doc,
                    "download",
                    "ok",
                    {"mime_type": mime_type, "from_cache": True, "skipped_download": True},
                )
                continue

            try:
                doc.content_bytes = self._download_drive_file(file_id, mime_type, drive_token, drive_api_key)
                documents.append(doc)
                self._log_document(run, dataset_key, doc, "download", "ok", {"mime_type": mime_type})
            except Exception as exc:
                self._log_document(run, dataset_key, doc, "download", "error", {"reason": str(exc)})

        if not documents:
            self._log_stage(
                run,
                "dataset",
                "error",
                {
                    "reason": (
                        "Every selected file failed to download (or returned no cache). "
                        "Open recipe_document_logs in Supabase (stage=download) for per-file errors."
                    ),
                    "selected": len(candidate_files),
                },
            )
            run.status = "failed"
            self.db.add(run)
            self.db.commit()
            self.db.refresh(run)
            return run

        # ── Cancellation checkpoint ───────────────────────────────────────────
        if self._check_cancelled(run):
            self._log_stage(run, "dataset", "cancelled", {"reason": "Run was cancelled by user."})
            return run

        # Dataset tile: downloads complete.
        self._log_stage(
            run,
            "dataset",
            "ok",
            {"documents_downloaded": len(documents), "dataset_key": dataset_key},
        )
        run_meta_ds0 = dict(run.run_metadata or {})
        run_meta_ds0["file_count"] = len(documents)
        run_meta_ds0["artifacts_table"] = "public.recipe_run_artifacts"
        run_meta_ds0["ocr_artifacts"] = f"run_id={run.run_id}, artifact_type=ocr"
        run.run_metadata = run_meta_ds0
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)

        # ── Cancellation checkpoint ───────────────────────────────────────────
        if self._check_cancelled(run):
            self._log_stage(run, "data_processing", "cancelled", {"reason": "Run was cancelled by user."})
            return run

        # Stage: Data Processing — OCR, token chunking, upsert rows in recipe_run_artifacts (artifact_type=ocr)
        ocr_mode = str(processing_cfg.get("ocr_mode") or "pymupdf")
        ocr_endpoint = str(processing_cfg.get("ocr_endpoint") or "").strip()
        try:
            chunk_token_limit = int(dataset_cfg.get("chunk_token_limit") or 512)
        except (TypeError, ValueError):
            chunk_token_limit = 512
        chunk_token_limit = max(32, min(chunk_token_limit, 8192))
        dataset_display_name = str(dataset_cfg.get("dataset_name") or dataset_key)

        self._log_stage(
            run,
            "data_processing",
            "started",
            {
                "ocr_mode": ocr_mode,
                "chunk_token_limit": chunk_token_limit,
                "artifacts": "supabase:recipe_run_artifacts (ocr)",
            },
        )

        ocr_fp = RecipeExecutor._ocr_fingerprint(processing_cfg)
        processed_docs: list[RecipeDocument] = []
        for doc in documents:
            # Reuse OCR+chunks from a prior run when dataset, file, chunking, OCR settings, and Drive revision match.
            reused_chunks: list[dict[str, Any]] | None = None
            prev_payload: dict[str, Any] | None = None
            if doc.file_id and self.supabase.enabled:
                prev_payload, _pe = self.supabase.fetch_latest_ocr_artifact_for_file(
                    recipe.id, dataset_key, doc.file_id, chunk_token_limit, ocr_fp
                )
                if (
                    isinstance(prev_payload, dict)
                    and RecipeExecutor._ocr_payload_matches_drive_version(prev_payload, doc)
                ):
                    reused_chunks = RecipeExecutor._remap_ocr_chunks_for_new_document(
                        prev_payload, doc.document_id
                    )

            if reused_chunks and isinstance(prev_payload, dict):
                reuse_src_run = str(prev_payload.get("recipe_run_id") or "").strip() or "unknown"
                doc.text = str(prev_payload.get("ocr") or doc.text or "").strip()
                if doc.text:
                    ok_store, err_store = self.supabase.store_ocr_text(
                        run_id=run.run_id,
                        dataset_key=dataset_key,
                        document_id=doc.document_id,
                        document_name=doc.name,
                        text=doc.text,
                        file_id=doc.file_id or None,
                    )
                    if self.supabase.enabled and not ok_store:
                        import logging as _logging

                        _logging.getLogger(__name__).warning("store_ocr_text failed: %s", err_store)

                    ok_art, err_art = store_ocr_document_payload(
                        self.supabase,
                        run.run_id,
                        recipe.id,
                        recipe_type=recipe.recipe_type,
                        document_id=doc.document_id,
                        dataset_key=dataset_key,
                        dataset_name=dataset_display_name,
                        document_name=doc.name,
                        ocr_text=doc.text,
                        chunk_token_limit=chunk_token_limit,
                        chunks=reused_chunks,
                        file_id=doc.file_id or "",
                        drive_modified_time=doc.drive_modified_time or "",
                        ocr_fingerprint=ocr_fp,
                    )
                    if not ok_art:
                        self._log_document(
                            run,
                            dataset_key,
                            doc,
                            "ocr",
                            "error",
                            {"reason": f"Failed to store OCR artifact in Supabase: {err_art}"},
                        )
                        continue

                    doc.metadata = doc.metadata or {}
                    ocr_ok_detail: dict[str, Any] = {
                        "char_count": len(doc.text),
                        "chunks_written": len(reused_chunks),
                        "artifact": f"recipe_run_artifacts/ocr/{doc.document_id}",
                        "reused_ocr_from_run": reuse_src_run,
                        "skipped_extraction_and_chunking": True,
                    }
                    if doc.content_bytes:
                        ocr_ok_detail["cached"] = False
                    elif (doc.text or "").strip():
                        ocr_ok_detail["from_text_cache"] = True
                    self._log_document(run, dataset_key, doc, "ocr", "ok", ocr_ok_detail)
                    processed_docs.append(doc)
                    continue

            if not doc.text:
                text, extractor_name, extract_ocr_detail = self._extract_text_by_type(
                    doc.name, doc.mime_type, doc.content_bytes
                )
                if not text and ocr_mode == "endpoint" and ocr_endpoint:
                    try:
                        text = self._call_ocr_endpoint(ocr_endpoint, doc.name, doc.content_bytes)
                        extractor_name = "ocr-endpoint"
                    except Exception as exc:
                        self._log_document(run, dataset_key, doc, "ocr", "error", {"reason": str(exc)})
                # Optional: same URL can be used as fallback when PyMuPDF/OCR left text empty
                if not text and ocr_mode != "endpoint" and ocr_endpoint:
                    try:
                        text = self._call_ocr_endpoint(ocr_endpoint, doc.name, doc.content_bytes)
                        if text.strip():
                            extractor_name = "ocr-endpoint-fallback"
                    except Exception:
                        pass
                if not text:
                    hint = RecipeExecutor._ocr_failure_hint(
                        extractor_name, doc.name, doc.mime_type, detail=extract_ocr_detail
                    )
                    self._log_document(
                        run,
                        dataset_key,
                        doc,
                        "ocr",
                        "error",
                        {
                            "reason": hint,
                            "extractor": extractor_name,
                            **({"ocr_detail": extract_ocr_detail} if extract_ocr_detail else {}),
                        },
                    )
                    continue

                doc.text = text
                ok_store, err_store = self.supabase.store_ocr_text(
                    run_id=run.run_id,
                    dataset_key=dataset_key,
                    document_id=doc.document_id,
                    document_name=doc.name,
                    text=doc.text,
                    file_id=doc.file_id or None,
                )
                if self.supabase.enabled and not ok_store:
                    import logging as _logging

                    _logging.getLogger(__name__).warning("store_ocr_text failed: %s", err_store)

            parts = chunk_text_by_tokens(doc.text, chunk_token_limit)
            if not parts:
                self._log_document(
                    run,
                    dataset_key,
                    doc,
                    "ocr",
                    "error",
                    {"reason": "No chunks after tokenization (empty text)"},
                )
                continue
            chunk_objs = [{"chunk_id": f"{doc.document_id}_{cid}", "text": txt} for cid, txt in parts]
            ok_art, err_art = store_ocr_document_payload(
                self.supabase,
                run.run_id,
                recipe.id,
                recipe_type=recipe.recipe_type,
                document_id=doc.document_id,
                dataset_key=dataset_key,
                dataset_name=dataset_display_name,
                document_name=doc.name,
                ocr_text=doc.text,
                chunk_token_limit=chunk_token_limit,
                chunks=chunk_objs,
                file_id=doc.file_id or "",
                drive_modified_time=doc.drive_modified_time or "",
                ocr_fingerprint=ocr_fp,
            )
            if not ok_art:
                self._log_document(
                    run,
                    dataset_key,
                    doc,
                    "ocr",
                    "error",
                    {"reason": f"Failed to store OCR artifact in Supabase: {err_art}"},
                )
                continue

            doc.metadata = doc.metadata or {}
            ocr_detail: dict[str, Any] = {
                "char_count": len(doc.text),
                "chunks_written": len(chunk_objs),
                "artifact": f"recipe_run_artifacts/ocr/{doc.document_id}",
            }
            if doc.content_bytes:
                ocr_detail["cached"] = False
            else:
                ocr_detail["from_cache"] = True
            self._log_document(run, dataset_key, doc, "ocr", "ok", ocr_detail)
            processed_docs.append(doc)

        if not processed_docs:
            self._log_stage(
                run,
                "data_processing",
                "error",
                {
                    "reason": (
                        "No OCR artifacts were stored in Supabase (all extractions failed or empty). "
                        "See recipe_document_logs (stage=ocr)."
                    ),
                    "documents_downloaded": len(documents),
                },
            )
            run.status = "failed"
            self.db.add(run)
            self.db.commit()
            self.db.refresh(run)
            return run

        self._log_stage(
            run,
            "data_processing",
            "ok",
            {
                "ocr_rows": len(processed_docs),
            },
        )
        run_meta_ds = dict(run.run_metadata or {})
        run_meta_ds["file_count"] = len(processed_docs)
        run_meta_ds["embedding_artifacts"] = f"run_id={run.run_id}, artifact_type=embeddings"
        run.run_metadata = run_meta_ds
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)

        kb_cfg_now = kb_node.get("config", {}) if isinstance(kb_node, dict) else {}
        _ok_ds, _err_ds = self.supabase.store_dataset(
            dataset_key=dataset_key,
            dataset_name=str(dataset_cfg.get("dataset_name") or dataset_key),
            run_id=run.run_id,
            recipe_id=recipe.id,
            source_type=str(source_cfg.get("source_type") or "google_drive"),
            source_link=str(source_cfg.get("drive_folder_link") or ""),
            file_count=len(processed_docs),
            collection_name=str(kb_cfg_now.get("index_name") or ""),
            vector_name="",
        )
        if not _ok_ds:
            import logging as _logging

            _logging.getLogger(__name__).warning("store_dataset failed: %s", _err_ds)

        # ── Cancellation checkpoint ───────────────────────────────────────────
        if self._check_cancelled(run):
            self._log_stage(run, "embedding", "cancelled", {"reason": "Run was cancelled by user."})
            return run

        # Stage: Embedding — read OCR payloads from Supabase, embed chunks, upsert embeddings rows
        em_id = str(embedding_cfg.get("embedding_model_id") or "").strip() or default_model_id()
        spec = get_model_by_id(em_id) or get_model_by_id(default_model_id())
        if not spec:
            self._log_stage(run, "embedding", "error", {"reason": "Embedding model catalog is empty."})
            run.status = "failed"
            self.db.add(run)
            self.db.commit()
            self.db.refresh(run)
            return run

        provider = str(spec["provider"]).lower()
        embedding_model = str(spec["model"])
        run_meta_emb = dict(run.run_metadata or {})
        run_meta_emb["embedding_provider"] = provider
        run_meta_emb["embedding_model"] = embedding_model
        run_meta_emb["embedding_model_id"] = em_id
        run.run_metadata = run_meta_emb
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)

        self._log_stage(
            run,
            "embedding",
            "started",
            {
                "provider": provider,
                "model": embedding_model,
                "source": "recipe_run_artifacts (ocr)",
                "sink": "recipe_run_artifacts (embeddings)",
            },
        )

        ocr_payloads, ocr_list_err = list_ocr_payloads(self.supabase, run.run_id)
        if ocr_list_err:
            self._log_stage(
                run,
                "embedding",
                "error",
                {"reason": f"Failed to list OCR artifacts from Supabase: {ocr_list_err}"},
            )
            run.status = "failed"
            self.db.add(run)
            self.db.commit()
            self.db.refresh(run)
            return run

        last_embedding_error: str | None = None
        emb_docs_written = 0
        rate_limited = False

        for raw in ocr_payloads:
            if rate_limited:
                break
            if not raw:
                continue
            doc_id = str(raw.get("document_id") or "")
            if not doc_id:
                continue
            doc_name = str(raw.get("document_name") or doc_id)
            ch_list = raw.get("chunks")
            if not isinstance(ch_list, list) or not ch_list:
                last_embedding_error = last_embedding_error or f"No chunks for document {doc_id}"
                continue

            out_chunks: list[dict[str, Any]] = []
            for ch in ch_list:
                if not isinstance(ch, dict):
                    continue
                cid = str(ch.get("chunk_id") or "")
                ctext = str(ch.get("text") or "")
                if not ctext.strip():
                    continue
                vector, err = self._embed_text(ctext, provider, embedding_model)
                if err or not vector:
                    last_embedding_error = err or "embedding empty"
                    self._log_document(
                        run,
                        dataset_key,
                        RecipeDocument(
                            document_id=doc_id,
                            file_id="",
                            name=doc_name,
                            mime_type="",
                            content_bytes=b"",
                        ),
                        "embedding",
                        "error",
                        {"reason": last_embedding_error, "chunk_id": cid},
                    )
                    if "rate limit" in (last_embedding_error or "").lower() or "http 429" in (last_embedding_error or "").lower():
                        rate_limited = True
                        break
                    continue
                out_chunks.append({"chunk_id": cid, "text": ctext, "embedding": vector})

            if not out_chunks:
                continue
            ok_emb, err_emb = store_embeddings_document_payload(
                self.supabase,
                run.run_id,
                recipe.id,
                recipe_type=recipe.recipe_type,
                document_id=doc_id,
                document_name=doc_name,
                embedding_model=embedding_model,
                chunks=out_chunks,
            )
            if not ok_emb:
                last_embedding_error = err_emb or "embeddings upsert failed"
                continue
            emb_docs_written += 1
            self._log_document(
                run,
                dataset_key,
                RecipeDocument(
                    document_id=doc_id,
                    file_id="",
                    name=doc_name,
                    mime_type="",
                    content_bytes=b"",
                ),
                "embedding",
                "ok",
                {"chunks_embedded": len(out_chunks), "artifact": f"recipe_run_artifacts/embeddings/{doc_id}"},
            )

        if emb_docs_written == 0:
            detail = f" First error hint: {last_embedding_error}" if last_embedding_error else ""
            self._log_stage(
                run,
                "embedding",
                "error",
                {
                    "reason": ("No embedding artifacts stored in Supabase. Check HF token / model access." + detail),
                },
            )
            run.status = "failed"
            self.db.add(run)
            self.db.commit()
            self.db.refresh(run)
            return run

        self._log_stage(
            run,
            "embedding",
            "ok",
            {"embedding_rows": emb_docs_written},
        )

        emb_payloads, emb_list_err = list_embeddings_payloads(self.supabase, run.run_id)
        if emb_list_err:
            self._log_stage(
                run,
                "knowledge_base",
                "error",
                {"reason": f"Failed to list embedding artifacts: {emb_list_err}"},
            )
            run.status = "failed"
            self.db.add(run)
            self.db.commit()
            self.db.refresh(run)
            return run

        qdrant_index_name = str(kb_cfg.get("index_name") or "").strip()

        vector_points: list[dict[str, Any]] = []
        for emb_raw in emb_payloads:
            if not emb_raw:
                continue
            doc_id = str(emb_raw.get("document_id") or "")
            doc_name = str(emb_raw.get("document_name") or doc_id)
            echunks = emb_raw.get("chunks")
            if not isinstance(echunks, list):
                continue
            for idx, ch in enumerate(echunks):
                if not isinstance(ch, dict):
                    continue
                vec = ch.get("embedding")
                if not isinstance(vec, list) or not vec:
                    continue
                ctext = str(ch.get("text") or "")
                cid = str(ch.get("chunk_id") or f"{doc_id}_{idx}")
                # Qdrant accepts only unsigned int or UUID string — not 24-char hex ObjectIds
                point_id = str(
                    uuid.uuid5(_QDRANT_POINT_ID_NS, f"{qdrant_index_name}:{cid}")
                )
                vector_points.append(
                    {
                        "id": point_id,
                        "vector": [float(x) for x in vec],
                        "payload": {
                            "recipe_id": recipe.id,
                            "recipe_type": recipe.recipe_type,
                            "recipe_run_id": run.run_id,
                            "dataset_key": dataset_key,
                            "document_id": doc_id,
                            "document_name": doc_name,
                            "chunk_id": cid,
                            "chunk_index": idx,
                            "chunk_text": ctext,
                            "embedding_model": emb_raw.get("embedding_model") or embedding_model,
                        },
                    }
                )

        if not vector_points:
            self._log_stage(
                run,
                "knowledge_base",
                "error",
                {"reason": "No vectors loaded from Supabase embedding artifacts."},
            )
            run.status = "failed"
            self.db.add(run)
            self.db.commit()
            self.db.refresh(run)
            return run

        # ── Cancellation checkpoint ───────────────────────────────────────────
        if self._check_cancelled(run):
            self._log_stage(run, "knowledge_base", "cancelled", {"reason": "Run was cancelled by user."})
            return run

        # Stage: Knowledge Base push to Qdrant
        # Credentials come from platform-level .env — users only provide the index name.
        qdrant_endpoint = (settings.QDRANT_URL or "").strip()
        qdrant_api_key  = (settings.QDRANT_API_KEY or "").strip()
        index_name      = qdrant_index_name
        overwrite_index = bool(kb_cfg.get("overwrite_index", True))

        # Pre-flight validation
        kb_errors: list[str] = []
        if not qdrant_endpoint:
            kb_errors.append(
                "QDRANT_URL is not set. Add it to backend/.env "
                "(e.g. QDRANT_URL=https://xxxx.qdrant.io:6333)."
            )
        if not qdrant_api_key:
            kb_errors.append(
                "QDRANT_API_KEY is not set. Add the cluster data API key to backend/.env."
            )
        if not index_name:
            kb_errors.append(
                "Index Name is empty. Open the Knowledge Base tile and set an Index Name."
            )
        if kb_errors:
            self._log_stage(run, "knowledge_base", "error", {"reason": " | ".join(kb_errors)})
            run.status = "failed"
            self.db.add(run); self.db.commit(); self.db.refresh(run)
            return run

        # Derive vector size from first point
        vector_size = len(vector_points[0]["vector"])

        self._log_stage(run, "knowledge_base", "started", {
            "index_name": index_name,
            "vector_size": vector_size,
            "overwrite": overwrite_index,
            "points": len(vector_points),
        })

        # Auto-create (or overwrite) the Qdrant collection
        ok, err = QdrantService.ensure_collection(
            collection_name=index_name,
            vector_size=vector_size,
            distance="Cosine",
            overwrite=overwrite_index,
            endpoint=qdrant_endpoint,
            api_key=qdrant_api_key,
        )
        if not ok:
            self._log_stage(run, "knowledge_base", "error", {"reason": f"Collection setup failed: {err}"})
            run.status = "failed"
            self.db.add(run); self.db.commit(); self.db.refresh(run)
            return run

        ok, err = QdrantService.upsert_points(
            collection_name=index_name,
            points=vector_points,
            endpoint=qdrant_endpoint,
            api_key=qdrant_api_key,
        )
        if not ok:
            self._log_stage(run, "knowledge_base", "error", {"reason": err or "Qdrant upsert failed"})
            run.status = "failed"
            self.db.add(run)
            self.db.commit()
            self.db.refresh(run)
            return run

        self._log_stage(run, "knowledge_base", "ok", {
            "index_name": index_name,
            "points_upserted": len(vector_points),
            "overwritten": overwrite_index,
        })
        run.status = "completed"
        run_meta = dict(run.run_metadata or {})
        run_meta["completed_at"] = self._now()
        run_meta["documents_total"] = len(processed_docs)
        run_meta["points_upserted"] = len(vector_points)
        run_meta["dataset_key"] = dataset_key
        run_meta["index_name"] = index_name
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
