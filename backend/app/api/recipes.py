"""API endpoints for no-code recipe management."""
import asyncio
import os
import re
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.schemas.pydantic_models import (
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
    sa_file = settings.GOOGLE_SERVICE_ACCOUNT_FILE
    if not sa_file or not os.path.exists(sa_file):
        return None
    try:
        from google.auth.transport.requests import Request as GoogleRequest
        from google.oauth2 import service_account

        creds = service_account.Credentials.from_service_account_file(
            sa_file, scopes=_DRIVE_SCOPES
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

    async with httpx.AsyncClient(timeout=15) as client:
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
                "description": "Ingest documents, extract metadata, generate embeddings, and publish to a vector DB.",
                "tiles": [
                    "Data Source",
                    "Dataset",
                    "Data Processing",
                    "Knowledge Base",
                ],
            }
        ]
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


@router.post("/{recipe_id}/run", response_model=RecipeRunResponse, status_code=status.HTTP_201_CREATED)
async def run_recipe(recipe_id: int, db: Session = Depends(get_db)):
    """Start and execute recipe run with stage-level logging."""
    run = RecipeService.start_recipe_run(
        db,
        recipe_id=recipe_id,
        notes="Run created and queued for execution.",
    )
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipe not found.")
    executor = RecipeExecutor(db)
    executed = executor.execute_recipe_run(recipe_id=recipe_id, run_id=run.run_id)
    if not executed:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Recipe run execution failed.")
    return executed


@router.get("/{recipe_id}/runs", response_model=list[RecipeRunResponse])
async def get_recipe_runs(recipe_id: int, db: Session = Depends(get_db)):
    """List runs for a recipe."""
    recipe = RecipeService.get_recipe(db, recipe_id)
    if not recipe:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipe not found.")
    return RecipeService.list_recipe_runs(db, recipe_id)
