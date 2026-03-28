"""Application configuration settings."""
from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""
    
    # Database
    DATABASE_URL: str = "sqlite:///./agentic_chatbot.db"
    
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

    # Google Drive / Docs ingestion
    GOOGLE_DRIVE_API_KEY: Optional[str] = None

    # Qdrant
    QDRANT_URL: Optional[str] = None
    QDRANT_API_KEY: Optional[str] = None

    # Supabase — PostgreSQL direct connection (used by workspace schema)
    # Format (Session Pooler, recommended):
    #   postgresql://postgres.[ref]:[password]@aws-0-[region].pooler.supabase.com:6543/postgres
    # Format (Direct connection):
    #   postgresql://postgres:[password]@db.[ref].supabase.co:5432/postgres
    SUPABASE_DB_URL: Optional[str] = None
    
    class Config:
        env_file = ".env"
        case_sensitive = True


settings = Settings()


