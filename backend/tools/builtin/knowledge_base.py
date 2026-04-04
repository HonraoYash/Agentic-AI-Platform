"""Knowledge Base built-in tool — semantic search over a Qdrant collection from a KB recipe."""
from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.services.qdrant_service import QdrantService
from app.services.recipe_executor import RecipeExecutor


def _coerce_bool(v: Any, default: bool = False) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(v, (int, float)):
        return bool(v)
    return default


def execute_knowledge_base_search(
    query: str = "",
    top_k: int = 5,
    use_hybrid: bool = False,
    collection_name: str = "",
    embedding_model: str = "",
    embedding_provider: str = "google",
    **kwargs: Any,
) -> dict[str, Any]:
    """
    Embed ``query`` with the same provider/model used for the index, then search Qdrant.

    ``collection_name`` and embedding defaults are normally bound when the tool is created
    (stored on the Tool row and merged by ToolExecutor).
    """
    q = (query or "").strip()
    if not q:
        return {"error": "query is required (natural-language question or search terms).", "matches": []}

    coll = (collection_name or str(kwargs.get("index_name") or "")).strip()
    if not coll:
        return {
            "error": "No Qdrant collection is bound to this tool. Re-create the Knowledge Base tool and pick an index.",
            "matches": [],
        }

    prov = (embedding_provider or "google").lower().strip()
    model = (embedding_model or "").strip()
    if not model:
        if prov == "google":
            model = "gemini-embedding-001"
        elif prov in ("huggingface", "hf"):
            model = "sentence-transformers/clip-ViT-B-32"
        elif prov == "openai":
            model = "text-embedding-3-small"
        else:
            model = "gemini-embedding-001"
            prov = "google"

    if prov == "google":
        vector, err = RecipeExecutor._embed_with_google(q, model)
    elif prov in ("huggingface", "hf"):
        vector, err = RecipeExecutor._embed_with_huggingface(q, model)
    elif prov == "openai":
        vector, err = RecipeExecutor._embed_with_openai(q, model)
    elif prov == "ollama":
        return {
            "error": "Ollama embedding for Knowledge Base search is not enabled in this tool — use Google/OpenAI/HF in the recipe.",
            "matches": [],
        }
    else:
        vector, err = RecipeExecutor._embed_with_google(q, model)

    if err or not vector:
        return {"error": err or "Embedding request returned no vector.", "matches": []}

    endpoint = (settings.QDRANT_URL or "").strip()
    key = (settings.QDRANT_API_KEY or "").strip()
    if not endpoint or not key:
        return {
            "error": "QDRANT_URL and QDRANT_API_KEY must be set in backend/.env to search the knowledge base.",
            "matches": [],
        }

    try:
        tk = max(1, min(int(top_k), 20))
    except (TypeError, ValueError):
        tk = 5

    hybrid = _coerce_bool(use_hybrid, False)

    if hybrid:
        hits, search_err = QdrantService.search_points_hybrid(
            coll,
            vector,
            q,
            limit=tk,
            endpoint=endpoint,
            api_key=key,
        )
    else:
        hits, search_err = QdrantService.search_points(
            coll,
            vector,
            limit=tk,
            endpoint=endpoint,
            api_key=key,
        )
    if search_err:
        return {"error": search_err, "matches": []}

    return {
        "query": q,
        "collection_name": coll,
        "embedding_model": model,
        "embedding_provider": prov,
        "use_hybrid": hybrid,
        "matches": hits,
    }
