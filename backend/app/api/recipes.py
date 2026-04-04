"""API endpoints for no-code recipe management."""
import asyncio
import logging
import os
import re
from pathlib import Path
import shutil
import subprocess
from typing import Optional

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal, get_db

logger = logging.getLogger(__name__)
from app.schemas.pydantic_models import (
    KnowledgeBaseIndexItem,
    RecipeCreate,
    RecipeResponse,
    RecipeRunResponse,
    RecipeUpdate,
)
from app.services.recipe_executor import RecipeExecutor
from app.services.recipe_service import RecipeService

router = APIRouter(prefix="/recipes", tags=["recipes"])

# ── Supported MIME types for the Knowledge Base recipe ────────────────────────
_SUPPORTED_MIME = {
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.google-apps.spreadsheet",
    "application/vnd.google-apps.document",
}

_DRIVE_FILES_ENDPOINT = "https://www.googleapis.com/drive/v3/files"
_DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]


def _extract_folder_id(url: str) -> Optional[str]:
    """Extract the Google Drive folder ID from a variety of URL formats."""
    patterns = [
        r"drive\.google\.com/drive/(?:u/\d+/)?folders/([A-Za-z0-9_\-]+)",
        r"drive\.google\.com/open\?id=([A-Za-z0-9_\-]+)",
        r"id=([A-Za-z0-9_\-]+)",
    ]
    for pat in patterns:
        m = re.search(pat, url)
        if m:
            return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_\-]{10,}", url.strip()):
        return url.strip()
    return None


def _get_service_account_token() -> Optional[str]:
    """
    Synchronously obtain a short-lived OAuth2 Bearer token from a Google
    Service Account JSON key file.  Returns None if no SA file is configured.

    WHY: The Drive API v3 `files.list` endpoint does NOT list files inside
    folders you don't own when using only an API key — even for "Anyone with
    link" public folders.  A service account acts as a real user and, once
    granted "Viewer" access to the folder, can enumerate its contents.
    """
    sa_path = RecipeExecutor._resolve_google_service_account_path()
    if not sa_path:
        return None
    try:
        from google.auth.transport.requests import Request as GoogleRequest
        from google.oauth2 import service_account

        creds = service_account.Credentials.from_service_account_file(
            sa_path, scopes=_DRIVE_SCOPES
        )
        creds.refresh(GoogleRequest())
        return creds.token
    except Exception as exc:
        raise RuntimeError(f"Failed to load service account credentials: {exc}") from exc


async def _list_folder_files(folder_id: str) -> list[dict]:
    """
    List all (non-trashed) files inside a Google Drive folder, paginating
    through all result pages.

    Auth priority:
      1. Service Account (GOOGLE_SERVICE_ACCOUNT_FILE in .env) — reliable for
         any folder the SA has been shared with.
      2. API Key fallback (GOOGLE_DRIVE_API_KEY / GOOGLE_API_KEY) — works only
         for files published publicly on the web, NOT for "Anyone with link".
    """
    token = await asyncio.to_thread(_get_service_account_token)

    base_params: dict = {
        "q": f"'{folder_id}' in parents and trashed = false",
        "fields": "nextPageToken,files(name,mimeType)",
        "pageSize": 1000,
        "supportsAllDrives": "true",
        "includeItemsFromAllDrives": "true",
    }

    if token:
        auth_headers = {"Authorization": f"Bearer {token}"}
        auth_params: dict = {}
    else:
        api_key = settings.GOOGLE_DRIVE_API_KEY or settings.GOOGLE_API_KEY
        if not api_key:
            raise ValueError(
                "No Google credentials configured. "
                "Add GOOGLE_SERVICE_ACCOUNT_FILE (recommended) or GOOGLE_DRIVE_API_KEY to backend/.env."
            )
        auth_headers = {}
        auth_params = {"key": api_key}

    all_files: list[dict] = []
    page_token: Optional[str] = None

    async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
        while True:
            params = {**base_params, **auth_params}
            if page_token:
                params["pageToken"] = page_token

            resp = await client.get(
                _DRIVE_FILES_ENDPOINT,
                params=params,
                headers=auth_headers,
            )

            if resp.status_code == 403:
                body = resp.json()
                msg = body.get("error", {}).get("message", resp.text[:300])
                raise PermissionError(
                    f"Access denied (403): {msg}. "
                    "If using a Service Account, make sure you shared the folder with "
                    "the service account email (Viewer access). "
                    "If using an API key, it cannot list files in 'Anyone with link' folders — "
                    "use a Service Account instead."
                )
            if resp.status_code == 404:
                raise FileNotFoundError(
                    "Folder not found (404). Check the URL and make sure the folder exists."
                )
            if resp.status_code != 200:
                raise RuntimeError(
                    f"Google Drive API returned HTTP {resp.status_code}: {resp.text[:300]}"
                )

            data = resp.json()
            all_files.extend(data.get("files", []))
            page_token = data.get("nextPageToken")
            if not page_token:
                break

    return all_files


class TestDatasourceRequest(BaseModel):
    source_type: str = "google_drive"
    drive_url: Optional[str] = None
    max_documents: Optional[int] = None


class TestDatasourceResponse(BaseModel):
    success: bool
    file_count: int = 0
    capped_count: int = 0
    preview: list[str] = []
    auth_method: Optional[str] = None   # "service_account" | "api_key" — shown in UI
    error: Optional[str] = None


@router.post("/test-datasource", response_model=TestDatasourceResponse)
async def test_datasource(payload: TestDatasourceRequest):
    """
    Test connectivity to a data source.  For Google Drive, lists all supported
    documents in the folder and returns their count + a short preview.
    Does NOT modify any recipe / run data.
    """
    if payload.source_type != "google_drive":
        return TestDatasourceResponse(
            success=False,
            error=f"Source type '{payload.source_type}' is not yet supported.",
        )

    if not payload.drive_url:
        return TestDatasourceResponse(success=False, error="No Drive URL provided.")

    folder_id = _extract_folder_id(payload.drive_url)
    if not folder_id:
        return TestDatasourceResponse(
            success=False,
            error="Could not extract a folder ID from the URL. "
                  "Expected: https://drive.google.com/drive/folders/<ID>",
        )

    # Determine which auth method will be used (for the UI badge)
    sa_file = settings.GOOGLE_SERVICE_ACCOUNT_FILE
    uses_sa = bool(sa_file and os.path.exists(sa_file))
    auth_method = "service_account" if uses_sa else "api_key"

    try:
        all_files = await _list_folder_files(folder_id)
    except ValueError as exc:
        return TestDatasourceResponse(success=False, error=str(exc))
    except PermissionError as exc:
        return TestDatasourceResponse(success=False, error=str(exc))
    except FileNotFoundError as exc:
        return TestDatasourceResponse(success=False, error=str(exc))
    except RuntimeError as exc:
        return TestDatasourceResponse(success=False, error=str(exc))
    except httpx.RequestError as exc:
        return TestDatasourceResponse(
            success=False, error=f"Network error: {exc}"
        )

    supported = [f for f in all_files if f.get("mimeType") in _SUPPORTED_MIME]
    total  = len(supported)
    cap    = payload.max_documents if payload.max_documents and payload.max_documents > 0 else total
    capped = min(total, cap)

    return TestDatasourceResponse(
        success=True,
        file_count=total,
        capped_count=capped,
        preview=[f["name"] for f in supported[:5]],
        auth_method=auth_method,
    )


@router.get("/types")
async def get_recipe_types():
    """List supported recipe types and default template metadata."""
    return {
        "types": [
            {
                "id": "knowledge_base",
                "name": "Knowledge Base Recipe",
                "description": (
                    "Ingest from Drive, write OCR+chunk JSONs per run, embed, then publish vectors to Qdrant."
                ),
                "tiles": [
                    "Data Source",
                    "Dataset",
                    "Data Processing",
                    "Embedding",
                    "Knowledge Base",
                ],
            }
        ]
    }


@router.get("/embedding-models")
async def list_embedding_models():
    """Models available in the Embedding tile (configured server-side)."""
    from app.services.embedding_catalog import EMBEDDING_MODELS

    return {"models": EMBEDDING_MODELS}


@router.get("/knowledge-base-indexes", response_model=list[KnowledgeBaseIndexItem])
async def list_knowledge_base_indexes(db: Session = Depends(get_db)):
    """
    Qdrant index names from completed Knowledge Base recipe runs.
    Use these when creating a Knowledge Base tool so search targets the right collection.
    """
    rows = RecipeService.list_knowledge_base_indexes(db)
    return [KnowledgeBaseIndexItem(**r) for r in rows]


def _tesseract_version_line(executable: str) -> str:
    try:
        proc = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        out = (proc.stdout or proc.stderr or "").strip()
        return out.split("\n")[0] if out else "no output"
    except Exception as exc:
        return f"failed to run: {exc}"


@router.get("/ocr-diagnostics")
async def ocr_diagnostics():
    """
    Check whether the **API server process** can find Tesseract (same PATH as uvicorn).
    PyMuPDF OCR calls this binary; if missing, scanned PDFs stay empty.
    """
    from importlib import metadata as importlib_metadata

    from app.platform_paths import ensure_tesseract_on_path

    ensure_tesseract_on_path()

    tess_path = shutil.which("tesseract")
    tess_line = None
    if tess_path:
        tess_line = await asyncio.to_thread(_tesseract_version_line, tess_path)

    pymupdf_ver: Optional[str] = None
    try:
        pymupdf_ver = importlib_metadata.version("PyMuPDF")
    except Exception:
        pass

    tess_langs = None
    if tess_path:
        try:

            def _langs():
                proc = subprocess.run(
                    [tess_path, "--list-langs"],
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                return (proc.stdout or proc.stderr or "").strip()

            tess_langs = await asyncio.to_thread(_langs)
        except Exception as exc:
            tess_langs = f"(could not run --list-langs: {exc})"

    return {
        "tesseract_on_path": bool(tess_path),
        "tesseract_executable": tess_path,
        "tesseract_version_line": tess_line,
        "tessdata_prefix": os.environ.get("TESSDATA_PREFIX"),
        "tesseract_list_langs": tess_langs,
        "pymupdf_version": pymupdf_ver,
        "notes": (
            "Install Tesseract on the host that runs uvicorn, then restart the server. "
            "If `tesseract_on_path` is false here but `which tesseract` works in your terminal, "
            "the IDE/launchd environment PATH differs — fix PATH for the API process or symlink tesseract into /usr/local/bin."
        ),
        "test_local_extract": "POST /api/v1/recipes/test-ocr (multipart form: file + optional ocr_endpoint)",
        "test_endpoint_curl_example": (
            'curl -s -X POST "http://localhost:8000/api/v1/recipes/test-ocr" '
            '-F "file=@./your.pdf" -F "ocr_endpoint=https://your-service.com/ocr"'
        ),
    }


@router.get("/google-drive-auth-status")
async def google_drive_auth_status():
    """
    Shows how the **running server** will authenticate to Drive (no secrets returned).
    Use this when downloads fail but listing works — check link sharing vs service account.
    """
    raw = (settings.GOOGLE_SERVICE_ACCOUNT_FILE or "").strip()
    resolved = RecipeExecutor._resolve_google_service_account_path()
    token_ok = False
    token_err: Optional[str] = None
    if resolved:
        try:

            def _tok():
                return _get_service_account_token()

            t = await asyncio.to_thread(_tok)
            token_ok = bool(t)
        except Exception as exc:
            token_err = str(exc)
    api_key_set = bool((settings.GOOGLE_DRIVE_API_KEY or settings.GOOGLE_API_KEY or "").strip())
    if resolved and token_ok:
        mode = "service_account"
    elif resolved and token_err:
        mode = "service_account_token_failed"
    elif resolved:
        mode = "service_account_unknown"
    elif api_key_set:
        mode = "api_key_only"
    else:
        mode = "none"

    hints: list[str] = []
    if not raw:
        hints.append(
            "Set GOOGLE_SERVICE_ACCOUNT_FILE in the same `backend/.env` file this process loads "
            "(always `backend/.env` relative to this API), then restart uvicorn."
        )
    elif raw and not resolved:
        hints.append(
            "GOOGLE_SERVICE_ACCOUNT_FILE is set but no file found at that path. "
            "Use an absolute path, or put the JSON under `backend/` and use e.g. `credentials/sa.json`."
        )
    elif mode == "service_account_token_failed" and token_err:
        hints.append(f"Service account JSON found but token refresh failed: {token_err}")
    elif mode == "api_key_only":
        hints.append(
            "Listing uses your API key; downloads use public link URLs (no SA). "
            "Folders must be Anyone with the link (Viewer). Optional: GOOGLE_SERVICE_ACCOUNT_FILE "
            "for private / Shared Drive files."
        )

    return {
        "drive_auth_mode": mode,
        "service_account_env_set": bool(raw),
        "service_account_json_found": bool(resolved),
        "resolved_service_account_path": resolved,
        "bearer_token_ok": token_ok,
        "bearer_token_error": token_err,
        "api_key_fallback_set": api_key_set,
        "hints": hints,
        "backend_env_file_loaded_by_settings": str(Path(__file__).resolve().parents[2] / ".env"),
    }


@router.get("/pipeline-preflight")
async def pipeline_preflight():
    """
    Single checklist before running a Knowledge Base–style recipe: Supabase artifacts table,
    Google Drive, Tesseract (or endpoint), Hugging Face token, Qdrant.
    """
    from app.platform_paths import ensure_tesseract_on_path

    ensure_tesseract_on_path()
    tess_path = shutil.which("tesseract")
    tess_line = None
    if tess_path:
        tess_line = await asyncio.to_thread(_tesseract_version_line, tess_path)

    checks: list[dict] = []
    blocking: list[str] = []
    warnings: list[str] = []

    sb_ok = bool(settings.SUPABASE_URL and settings.SUPABASE_SERVICE_ROLE_KEY)
    checks.append(
        {
            "key": "supabase_rest_credentials",
            "ok": sb_ok,
            "hint": "SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY in backend/.env",
        }
    )
    if not sb_ok:
        blocking.append(
            "Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY — recipe artifacts and logs use Supabase REST."
        )

    table_ok = False
    table_detail = ""
    if sb_ok:
        base = (settings.SUPABASE_URL or "").rstrip("/")
        table = settings.SUPABASE_TABLE_RECIPE_RUN_ARTIFACTS
        url = f"{base}/rest/v1/{table}?select=id&limit=1"
        headers = {
            "apikey": settings.SUPABASE_SERVICE_ROLE_KEY or "",
            "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
        }

        def _probe():
            with httpx.Client(timeout=15.0, trust_env=False) as client:
                return client.get(url, headers=headers)

        try:
            r = await asyncio.to_thread(_probe)
            if r.status_code == 200:
                table_ok = True
                table_detail = "REST GET succeeded (table exists and is readable)."
            else:
                table_detail = f"HTTP {r.status_code}: {(r.text or '')[:400]}"
                if r.status_code in (404, 406):
                    blocking.append(
                        "Run backend/sql/12_recipe_run_artifacts.sql in the Supabase SQL editor "
                        f"(table `{table}`)."
                    )
                elif r.status_code == 401:
                    blocking.append(
                        "Supabase returned 401 — verify SUPABASE_SERVICE_ROLE_KEY for this project."
                    )
                else:
                    blocking.append(
                        f"Could not read `{table}` via REST — check URL, key, or RLS for the service role."
                    )
        except Exception as exc:
            table_detail = str(exc)
            blocking.append(f"Supabase REST probe failed: {exc}")

    checks.append(
        {
            "key": "supabase_recipe_run_artifacts",
            "ok": table_ok,
            "detail": table_detail,
        }
    )

    checks.append(
        {
            "key": "tesseract",
            "ok": bool(tess_path),
            "path": tess_path,
            "version_line": tess_line,
            "hint": "brew install tesseract (Mac) or set OCR Endpoint URL on the Data Processing step",
        }
    )
    if not tess_path:
        warnings.append(
            "Tesseract not on PATH — text-based PDFs work; scanned PDFs need Tesseract or a custom OCR endpoint."
        )

    sa_ok = bool(RecipeExecutor._resolve_google_service_account_path())
    drive_key = (settings.GOOGLE_DRIVE_API_KEY or "").strip()
    studio_or_cloud_key = (settings.GOOGLE_API_KEY or "").strip()
    api_ok = bool(drive_key or studio_or_cloud_key)
    g_ok = sa_ok or api_ok
    checks.append(
        {
            "key": "google_drive",
            "ok": g_ok,
            "service_account_file_ok": sa_ok,
            "google_drive_api_key_set": bool(drive_key),
            "google_api_key_set": bool(studio_or_cloud_key),
            "hint": (
                "Link-shared folders: GOOGLE_API_KEY lists files; downloads use public Drive URLs (no SA). "
                "Private / Shared Drive: GOOGLE_SERVICE_ACCOUNT_FILE + share folder with SA email."
            ),
        }
    )
    if not g_ok:
        blocking.append(
            "Configure Google Drive: GOOGLE_SERVICE_ACCOUNT_FILE (JSON path) with folder shared to the SA, "
            "or set GOOGLE_DRIVE_API_KEY / GOOGLE_API_KEY with Drive API enabled."
        )
    elif g_ok and not sa_ok and api_ok:
        warnings.append(
            "No GOOGLE_SERVICE_ACCOUNT_FILE: recipe downloads assume the folder is "
            "Anyone with the link (Viewer). For private folders or Shared Drives, add a service account."
        )

    q_url = (settings.QDRANT_URL or "").strip()
    q_key = (settings.QDRANT_API_KEY or "").strip()
    q_ok = bool(q_url and q_key)
    checks.append(
        {
            "key": "qdrant",
            "ok": q_ok,
            "hint": "QDRANT_URL (e.g. https://xxx.qdrant.io:6333) + QDRANT_API_KEY",
        }
    )
    if not q_ok:
        blocking.append("Set QDRANT_URL and QDRANT_API_KEY for the Embedding / Knowledge Base stage.")

    hf = (settings.HUGGINGFACE_API_TOKEN or "").strip()
    hf_ok = bool(hf)
    checks.append(
        {
            "key": "huggingface_token",
            "ok": hf_ok,
            "hint": "HUGGINGFACE_API_TOKEN or HF_TOKEN — accept CLIP model terms on huggingface.co",
        }
    )
    if not hf_ok:
        blocking.append(
            "Set HUGGINGFACE_API_TOKEN — default embedding models use the Hugging Face Inference API."
        )

    ready = len(blocking) == 0

    next_steps: list[str] = []
    if not sb_ok:
        next_steps.append("Add SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY to backend/.env, then restart uvicorn.")
    if sb_ok and not table_ok:
        next_steps.append("Supabase → SQL → run backend/sql/12_recipe_run_artifacts.sql.")
    if not g_ok:
        next_steps.append(
            "Set GOOGLE_SERVICE_ACCOUNT_FILE (recommended) or GOOGLE_DRIVE_API_KEY / GOOGLE_API_KEY "
            "with Drive API enabled; share folder with the service account if using SA."
        )
    elif g_ok and not sa_ok and api_ok:
        next_steps.append(
            "If downloads fail: set the Drive folder to Anyone with the link (Viewer), or add "
            "GOOGLE_SERVICE_ACCOUNT_FILE for private / Shared Drive folders."
        )
    if not tess_path:
        next_steps.append(
            "Install Tesseract (macOS: brew install tesseract) or set OCR Endpoint URL on Data Processing; "
            "restart uvicorn after installing."
        )
    if not hf_ok:
        next_steps.append(
            "Add HUGGINGFACE_API_TOKEN from huggingface.co/settings/tokens and accept the CLIP model license."
        )
    if not q_ok:
        next_steps.append("Copy Qdrant cluster REST URL and data API key into QDRANT_URL and QDRANT_API_KEY.")
    next_steps.append("GET /api/v1/recipes/ocr-diagnostics — then POST /api/v1/recipes/test-ocr with a sample PDF.")
    next_steps.append("Save the recipe (Dataset → Processing → Embedding → KB) and Run.")

    return {
        "ready_to_run_recipe": ready,
        "blocking_issues": blocking,
        "warnings": warnings,
        "checks": checks,
        "do_next": next_steps,
    }


@router.post("/test-ocr")
async def test_ocr(
    file: UploadFile = File(...),
    ocr_endpoint: Optional[str] = Form(default=None),
):
    """
    Run the same local extract path as recipes (PyMuPDF → Tesseract OCR for empty PDFs).
    Optionally POST the same bytes to ``ocr_endpoint`` if local text is still empty
    (mirrors the Data Processing tile fallback).
    """
    content = await file.read()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty upload.")
    name = file.filename or "upload"
    mime = file.content_type or "application/octet-stream"

    def _run_extract() -> tuple[str, str, Optional[str], str, Optional[str], str]:
        text, extractor, ocr_detail = RecipeExecutor._extract_text_by_type(name, mime, content)
        fe = (ocr_endpoint or "").strip()
        fb_text = ""
        fb_err: Optional[str] = None
        if not (text or "").strip() and fe:
            try:
                fb_text = RecipeExecutor._call_ocr_endpoint(fe, name, content)
            except Exception as exc:
                fb_err = str(exc)
        final = ((text or "").strip() or (fb_text or "").strip())
        return text, extractor, ocr_detail, fb_text, fb_err, final

    text, extractor, ocr_detail, fb_text, fb_err, final = await asyncio.to_thread(_run_extract)

    extractor_final = extractor
    if not (text or "").strip() and (fb_text or "").strip():
        extractor_final = "ocr-endpoint-fallback"
    elif not (text or "").strip() and (ocr_endpoint or "").strip() and fb_err:
        extractor_final = f"{extractor} (endpoint failed)"

    preview = final[:1200] + ("…" if len(final) > 1200 else "")

    return {
        "ok": bool(final.strip()),
        "filename": name,
        "content_type": mime,
        "extractor_local": extractor,
        "ocr_detail": ocr_detail,
        "char_count_local": len(text or ""),
        "endpoint_url_tested": bool((ocr_endpoint or "").strip()),
        "endpoint_char_count": len(fb_text or ""),
        "endpoint_error": fb_err,
        "char_count_final": len(final),
        "extractor_final": extractor_final,
        "text_preview": preview,
    }


@router.post("/", response_model=RecipeResponse, status_code=status.HTTP_201_CREATED)
async def create_recipe(payload: RecipeCreate, db: Session = Depends(get_db)):
    """Create a new recipe."""
    return RecipeService.create_recipe(db, payload)


@router.get("/", response_model=list[RecipeResponse])
async def list_recipes(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """List recipes."""
    return RecipeService.list_recipes(db, skip=skip, limit=limit)


@router.get("/{recipe_id}", response_model=RecipeResponse)
async def get_recipe(recipe_id: int, db: Session = Depends(get_db)):
    """Get recipe by ID."""
    recipe = RecipeService.get_recipe(db, recipe_id)
    if not recipe:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipe not found.")
    return recipe


@router.put("/{recipe_id}", response_model=RecipeResponse)
async def update_recipe(recipe_id: int, payload: RecipeUpdate, db: Session = Depends(get_db)):
    """Update recipe."""
    recipe = RecipeService.update_recipe(db, recipe_id, payload)
    if not recipe:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipe not found.")
    return recipe


@router.delete("/{recipe_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_recipe(recipe_id: int, db: Session = Depends(get_db)):
    """Delete recipe."""
    deleted = RecipeService.delete_recipe(db, recipe_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipe not found.")


def _execute_recipe_background(recipe_id: int, run_id: str) -> None:
    """
    Run a recipe in a background thread with its own DB session.
    The HTTP response has already been sent before this runs, so the
    frontend can poll for live stage-by-stage updates.
    """
    db = SessionLocal()
    try:
        executor = RecipeExecutor(db)
        executor.execute_recipe_run(recipe_id=recipe_id, run_id=run_id)
    except Exception as exc:
        logger.error("Background recipe execution failed (run %s): %s", run_id, exc)
    finally:
        db.close()


@router.post("/{recipe_id}/run", response_model=RecipeRunResponse, status_code=status.HTTP_201_CREATED)
async def run_recipe(recipe_id: int, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    """
    Create a recipe run and return it immediately (HTTP 201).
    Execution happens in a background thread — poll GET /{recipe_id}/runs
    for live stage-by-stage status updates.
    """
    run = RecipeService.start_recipe_run(
        db,
        recipe_id=recipe_id,
        notes="Run created and queued for execution.",
    )
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipe not found.")

    # Schedule execution in background so the HTTP response returns immediately
    background_tasks.add_task(_execute_recipe_background, recipe_id, run.run_id)
    return run


@router.get("/{recipe_id}/runs", response_model=list[RecipeRunResponse])
async def get_recipe_runs(recipe_id: int, db: Session = Depends(get_db)):
    """List runs for a recipe."""
    recipe = RecipeService.get_recipe(db, recipe_id)
    if not recipe:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipe not found.")
    return RecipeService.list_recipe_runs(db, recipe_id)


@router.post("/{recipe_id}/runs/{run_id}/cancel", status_code=status.HTTP_200_OK)
async def cancel_recipe_run(recipe_id: int, run_id: str, db: Session = Depends(get_db)):
    """
    Mark a run as 'cancelled' so the background executor exits at the next
    stage boundary. Returns immediately — the executor may still be mid-stage
    and will finish the current operation before stopping.
    """
    from app.models.database_models import RecipeRun as RecipeRunModel
    run = db.query(RecipeRunModel).filter(RecipeRunModel.run_id == run_id).first()
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
    if run.status not in ("pending", "running"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Run is already in terminal state: {run.status}",
        )
    run.status = "cancelled"
    db.add(run)
    db.commit()
    logger.info("Run %s marked as cancelled by user request.", run_id)
    return {"run_id": run_id, "status": "cancelled"}
