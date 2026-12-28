"""DataForSEO API client with retry and Redis caching."""

import hashlib
import json
import logging
from typing import Any

import httpx

from config import settings

logger = logging.getLogger(__name__)

DATAFORSEO_BASE = "https://api.dataforseo.com"
CACHE_TTL = 86400  # 24 hours


def _dataforseo_auth() -> httpx.BasicAuth:
    return httpx.BasicAuth(settings.dataforseo_login or "", settings.dataforseo_password or "")


def _cache_key(endpoint: str, params: dict) -> str:
    raw = f"{endpoint}:{json.dumps(params, sort_keys=True)}"
    return f"seo_cache:{hashlib.md5(raw.encode()).hexdigest()}"


async def _get_redis():
    try:
        import redis.asyncio as aioredis
        return aioredis.from_url(settings.redis_url)
    except (ImportError, ValueError):
        return None


async def _cached_post(endpoint: str, payload: list[dict[str, Any]]) -> dict[str, Any] | None:
    """POST to DataForSEO with Redis caching and retry."""
    if not settings.dataforseo_login or not settings.dataforseo_password:
        logger.warning("DataForSEO credentials not configured")
        return None

    cache_k = _cache_key(endpoint, {"payload": payload})
    redis = await _get_redis()
    if redis:
        try:
            cached = await redis.get(cache_k)
            if cached:
                return json.loads(cached)
        except Exception:  # noqa: BLE001  Isolate optional provider failures
            logger.debug("Isolate optional provider failures")

    url = f"{DATAFORSEO_BASE}{endpoint}"
    headers = {
        "Content-Type": "application/json",
    }

    for attempt in range(3):
        try:
            async with httpx.AsyncClient(timeout=30, auth=_dataforseo_auth()) as client:
                resp = await client.post(url, json=payload, headers=headers)
                resp.raise_for_status()
                data = resp.json()

            if redis:
                try:
                    await redis.setex(cache_k, CACHE_TTL, json.dumps(data))
                except Exception:  # noqa: BLE001  Isolate optional provider failures
                    logger.debug("Isolate optional provider failures")

            return data
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                import asyncio
                await asyncio.sleep(2 ** attempt)
                continue
            logger.error("DataForSEO API error: HTTP %s", e.response.status_code)
            break
        except Exception as e:  # noqa: BLE001  Isolate optional provider failures
            logger.error("DataForSEO request failed: %s", type(e).__name__)
            break

    return None


async def get_search_volume(keywords: list[str], location_code: int = 2840, language_code: str = "en") -> list[dict[str, Any]]:
    """Fetch search volume data for keywords (2840 = US)."""
    payload = [{
        "keywords": keywords[:700],
        "location_code": location_code,
        "language_code": language_code,
    }]

    data = await _cached_post("/v3/keywords_data/google_ads/search_volume/live", payload)
    if not data:
        return []

    results = []
    try:
        for task in data.get("tasks", []):
            for item in task.get("result", []) or []:
                results.append({
                    "keyword": item.get("keyword", ""),
                    "monthly_volume": item.get("search_volume", 0),
                    # Keep the paid competition ratio for the keyword lookup API.
                    "competition": (item["competition_index"] / 100
                                    if item.get("competition_index") is not None else None),
                    "cpc": item.get("cpc", 0),
                    "categories": item.get("categories", []),
                    "monthly_searches": item.get("monthly_searches", []),
                })
    except (IndexError, KeyError, TypeError, ValueError, AttributeError, OverflowError) as e:
        logger.error("Parse error for search volume: %s", type(e).__name__)

    return results


async def get_related_keywords(keyword: str, location_code: int = 2840) -> list[dict[str, Any]]:
    """Fetch related keywords for expansion."""
    payload = [{
        "keyword": keyword,
        "location_code": location_code,
        "language_code": "en",
        "limit": 50,
    }]

    data = await _cached_post("/v3/dataforseo_labs/google/related_keywords/live", payload)
    if not data:
        return []

    results = []
    try:
        for task in data.get("tasks", []):
            for item in task.get("result", []) or []:
                for kw_item in item.get("items", []) or []:
                    kw_data = kw_item.get("keyword_data") or {}
                    if not kw_data.get("keyword"):
                        continue
                    results.append({
                        "keyword": kw_data.get("keyword", ""),
                        "monthly_volume": (kw_data.get("keyword_info") or {}).get("search_volume") or 0,
                        "difficulty": (kw_data.get("keyword_properties") or {}).get("keyword_difficulty"),
                        "cpc": (kw_data.get("keyword_info") or {}).get("cpc") or 0,
                    })
    except (IndexError, KeyError, TypeError, ValueError, AttributeError, OverflowError) as e:
        logger.error("Parse error for related keywords: %s", type(e).__name__)

    return results


async def get_serp_analysis(keyword: str, location_code: int = 2840) -> dict[str, Any]:
    """Get SERP features and top results for a keyword."""
    payload = [{
        "keyword": keyword,
        "location_code": location_code,
        "language_code": "en",
        "depth": 10,
    }]

    data = await _cached_post("/v3/serp/google/organic/live/regular", payload)
    if not data:
        return {"keyword": keyword, "results": [], "features": []}

    results = []
    features = set()
    try:
        for task in data.get("tasks", []):
            for res in task.get("result", []) or []:
                for item in res.get("items", []) or []:
                    item_type = item.get("type", "")
                    if item_type == "organic":
                        results.append({
                            "position": item.get("rank_absolute", 0),
                            "url": item.get("url", ""),
                            "title": item.get("title", ""),
                            "description": item.get("description", ""),
                        })
                    elif item_type in ("featured_snippet", "people_also_ask", "knowledge_graph"):
                        features.add(item_type)
    except (IndexError, KeyError, TypeError, ValueError, AttributeError, OverflowError) as e:
        logger.error("Parse error for SERP: %s", type(e).__name__)

    return {"keyword": keyword, "results": results[:10], "features": list(features)}
