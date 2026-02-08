"""Google Trends built-in tool - fetches recent trending searches from SerpAPI."""
from typing import Any

from app.core.config import settings


def execute_google_trends(geo: str = "US", limit: int = 20, **kwargs: Any) -> dict[str, Any]:
    """
    Execute the Google Trends tool and return trending searches.

    Args:
        geo: Geographic region (e.g., "US", "GB"). Defaults to "US".
        limit: Number of trends to return. Capped at 20.
        **kwargs: Additional optional parameters (ignored for now).

    Returns:
        Dict with trending_searches and metadata.
    """
    api_key = getattr(settings, "SERPAPI_API_KEY", None)
    if not api_key:
        return {
            "error": "SERPAPI_API_KEY is not configured. Set it in your .env file.",
            "trending_searches": [],
        }

    params = {
        "engine": "google_trends_trending_now",
        "geo": geo,
        "api_key": api_key,
    }

    try:
        from serpapi import GoogleSearch

        search = GoogleSearch(params)
        results = search.get_dict()
        raw_trends = results.get("trending_searches", [])

        safe_limit = 20
        try:
            safe_limit = max(1, min(int(limit), 20))
        except Exception:
            safe_limit = 20

        top_items = raw_trends[:safe_limit]
        top_queries: list[str] = []
        for item in top_items:
            if isinstance(item, dict):
                query = item.get("query")
                if isinstance(query, str) and query.strip():
                    top_queries.append(query.strip())
            elif isinstance(item, str) and item.strip():
                top_queries.append(item.strip())

        return {
            "trending_searches": top_queries,
            "geo": geo,
            "limit": safe_limit,
            "returned_count": len(top_queries),
            "total_available": len(raw_trends) if isinstance(raw_trends, list) else len(top_queries),
        }
    except ModuleNotFoundError:
        return {
            "error": "SerpAPI package not installed. Run: pip install google-search-results",
            "trending_searches": [],
        }
    except Exception as e:
        return {
            "error": str(e),
            "trending_searches": [],
        }
