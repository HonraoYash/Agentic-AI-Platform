"""Trend context web search tool using SerpAPI Google Search."""
from typing import Any

from app.core.config import settings


def execute_trend_context_search(
    query: str,
    geo: str = "us",
    language: str = "en",
    max_results: int = 5,
    time_period: str = "day",
    **kwargs: Any,
) -> dict[str, Any]:
    """
    Search recent web context for a trend and return compact evidence snippets.

    Args:
        query: Trend keyword/topic to search for.
        geo: Google country code (gl), e.g. "us".
        language: Google UI language (hl), e.g. "en".
        max_results: Number of organic results to return (1..8).
        time_period: Recency filter: "day" | "week" | "month" | "none".
        **kwargs: Reserved for compatibility.

    Returns:
        Dict containing compact search evidence for reasoning.
    """
    api_key = getattr(settings, "SERPAPI_API_KEY", None)
    if not api_key:
        return {
            "error": "SERPAPI_API_KEY is not configured. Set it in your .env file.",
            "query": query,
            "results": [],
        }

    query = (query or "").strip()
    if not query:
        return {"error": "query is required", "query": query, "results": []}

    try:
        safe_max = max(1, min(int(max_results), 8))
    except Exception:
        safe_max = 5

    recency_map = {
        "day": "qdr:d",
        "week": "qdr:w",
        "month": "qdr:m",
        "none": "",
    }
    tbs = recency_map.get((time_period or "day").lower(), "qdr:d")

    params: dict[str, Any] = {
        "engine": "google",
        "q": query,
        "num": safe_max,
        "gl": (geo or "us").lower(),
        "hl": (language or "en").lower(),
        "api_key": api_key,
    }
    if tbs:
        params["tbs"] = tbs

    try:
        from serpapi import GoogleSearch

        search = GoogleSearch(params)
        data = search.get_dict()
        organic = data.get("organic_results", []) or []

        compact_results: list[dict[str, Any]] = []
        for item in organic[:safe_max]:
            if not isinstance(item, dict):
                continue
            compact_results.append(
                {
                    "title": item.get("title"),
                    "snippet": item.get("snippet"),
                    "source": item.get("source"),
                    "date": item.get("date"),
                    "link": item.get("link"),
                }
            )

        return {
            "query": query,
            "geo": (geo or "us").lower(),
            "language": (language or "en").lower(),
            "time_period": (time_period or "day").lower(),
            "results": compact_results,
            "returned_count": len(compact_results),
        }
    except ModuleNotFoundError:
        return {
            "error": "SerpAPI package not installed. Run: pip install google-search-results",
            "query": query,
            "results": [],
        }
    except Exception as e:
        return {"error": str(e), "query": query, "results": []}

