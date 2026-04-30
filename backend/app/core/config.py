"""Application configuration settings."""
import os
from pathlib import Path
from typing import Optional

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Always load backend/.env regardless of shell cwd (uvicorn may start from repo root).
_BACKEND_ROOT = Path(__file__).resolve().parents[2]
_ENV_FILE = _BACKEND_ROOT / ".env"


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE) if _ENV_FILE.is_file() else ".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # API
    API_V1_PREFIX: str = "/api/v1"
    PROJECT_NAME: str = "Agentic Chatbot"
    VERSION: str = "0.1.0"
    
    # Ollama
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "llama3.2"
    
    # CORS
    CORS_ORIGINS: list[str] = ["http://localhost:3000", "http://localhost:5173"]
    
    # Security
    SECRET_KEY: str = "your-secret-key-change-in-production"
    
    # SerpAPI (for Google Trends and other search tools)
    SERPAPI_API_KEY: Optional[str] = None

    # Google AI (Gemini) - get key from https://aistudio.google.com/apikey
    GOOGLE_API_KEY: Optional[str] = None

    # OpenAI (embeddings / chat)
    OPENAI_API_KEY: Optional[str] = None

    # HuggingFace Inference API — for CLIP and other embedding models
    # https://huggingface.co/settings/tokens  (also accepts HF_TOKEN in .env)
    HUGGINGFACE_API_TOKEN: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("HUGGINGFACE_API_TOKEN", "HF_TOKEN"),
    )

    # AWS Bedrock
    AWS_REGION: str = "us-east-1"
    AWS_ACCESS_KEY_ID: Optional[str] = None
    AWS_SECRET_ACCESS_KEY: Optional[str] = None
    AWS_SESSION_TOKEN: Optional[str] = None

    # Supabase
    SUPABASE_URL: Optional[str] = None
    SUPABASE_ANON_KEY: Optional[str] = None
    SUPABASE_SERVICE_ROLE_KEY: Optional[str] = None
    SUPABASE_TABLE_RECIPE_RUNS: str = "recipe_runs"
    SUPABASE_TABLE_STAGE_LOGS: str = "recipe_stage_logs"
    SUPABASE_TABLE_DOCUMENT_LOGS: str = "recipe_document_logs"
    SUPABASE_TABLE_OCR_DATA: str = "recipe_ocr_data"
    SUPABASE_TABLE_METADATA_DATA: str = "recipe_metadata_data"
    SUPABASE_TABLE_RECIPE_RUN_ARTIFACTS: str = "recipe_run_artifacts"

    # Google Drive / Docs ingestion
    # Option A (recommended): path to a Google Service Account JSON key file.
    #   The service account must be granted "Viewer" access to each Drive folder.
    #   Create one at: GCP Console → IAM → Service Accounts → Create Key (JSON)
    GOOGLE_SERVICE_ACCOUNT_FILE: Optional[str] = None
    # Option B (fallback): a simple API key (works only for files published
    #   publicly on the web; does NOT work for "Anyone with link" shared folders)
    GOOGLE_DRIVE_API_KEY: Optional[str] = None

    # Chat — max tokens for the embedded conversation-history block (older turns dropped first).
    CHAT_HISTORY_MAX_TOKENS: int = 8000

    # Qdrant — platform-level cluster credentials (set once in .env, not per-recipe)
    # QDRANT_URL     : REST endpoint of your cluster, e.g. https://xxxx.qdrant.io:6333
    # QDRANT_API_KEY : Data-plane API key for reading/writing vectors
    # QDRANT_CLOUD_API_KEY : Cloud Management Key — used to create/manage clusters
    #                        programmatically (future: auto-provisioning)
    QDRANT_URL: Optional[str] = None
    QDRANT_API_KEY: Optional[str] = None
    QDRANT_CLOUD_API_KEY: Optional[str] = None

    # Email (Resend — https://resend.com)
    RESEND_API_KEY: Optional[str] = None
    RESEND_FROM_EMAIL: str = "noreply@resend.dev"   # replace with your verified domain

    # Frontend URL (used in invitation email links)
    FRONTEND_URL: str = "http://localhost:5173"

    # LangSmith — mirrored into os.environ so LangChain/LangGraph pick them up from .env via Settings
    LANGCHAIN_TRACING_V2: Optional[str] = None
    LANGCHAIN_API_KEY: Optional[str] = None
    LANGCHAIN_PROJECT: Optional[str] = None

    # ── Primary database connection ───────────────────────────────────────────
    # Single source of truth for ALL SQLAlchemy connections (agents, tools,
    # recipes, conversations, workspace schema, alembic migrations).
    # Format (Session Pooler — use this):
    #   postgresql://postgres.[ref]:[password]@aws-N-[region].pooler.supabase.com:6543/postgres
    # NOTE: Encode special chars in the password, e.g. '@' → '%40'.
    # Set this in backend/.env — never hard-code credentials here.
    SUPABASE_DB_URL: str = ""


settings = Settings()

for _key in ("LANGCHAIN_TRACING_V2", "LANGCHAIN_API_KEY", "LANGCHAIN_PROJECT"):
    _val = getattr(settings, _key, None)
    if _val is not None and str(_val).strip() != "":
        os.environ[_key] = str(_val)


