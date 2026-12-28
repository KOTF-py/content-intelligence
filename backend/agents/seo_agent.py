"""SEO Agent — enriches content gaps with search volume and keyword data."""

import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agents.tools.seo_api import (
    get_related_keywords,
    get_search_volume,
    get_serp_analysis,
)
from config import settings
from models.gap import ContentGap, SEOData
from utils.time import utc_now

logger = logging.getLogger(__name__)

_INTENT_TERMS: dict[str, tuple[str, ...]] = {
    "conversion": (
        "pricing", "price", "cost", "buy", "purchase", "quote", "demo", "trial",
        "signup", "sign up", "subscribe", "vendor", "vendors", "agency",
        "consultant", "near me", "hire",
    ),
    "comparison": (
        "vs", "versus", "compare", "comparison", "alternative", "alternatives",
        "competitor", "competitors", "best", "top",
    ),
    "support": (
        "docs", "documentation", "setup", "install", "installation", "configure",
        "configuration", "troubleshoot", "troubleshooting", "error", "issue",
        "fix", "faq", "help", "support",
    ),
    "product": (
        "software", "tool", "tools", "platform", "service", "services",
        "solution", "solutions", "template", "templates", "integration",
        "integrations", "api", "feature", "features",
    ),
    "proof": (
        "case study", "case studies", "customer story", "customer stories",
        "testimonial", "testimonials", "review", "reviews", "rating", "ratings",
        "examples",
    ),
    "trust": (
        "security", "secure", "compliance", "gdpr", "soc 2", "soc2", "privacy",
        "terms", "legal", "audit", "certification", "certified",
    ),
    "informational": (
        "how", "what", "why", "guide", "tutorial", "checklist", "learn",
        "definition", "meaning", "tips", "best practices", "playbook",
        "strategy", "framework",
    ),
    "navigation": (
        "login", "log in", "signin", "sign in", "homepage", "home page",
        "contact", "about",
    ),
}

_INTENT_PRIORITY = {
    "conversion": 0,
    "comparison": 1,
    "support": 2,
    "product": 3,
    "proof": 4,
    "trust": 5,
    "informational": 6,
    "navigation": 7,
}

_SERP_FEATURE_INTENTS: dict[str, str] = {
    "ads": "conversion",
    "paid": "conversion",
    "shopping": "conversion",
    "local_pack": "conversion",
    "popular_products": "product",
    "product": "product",
    "featured_snippet": "informational",
    "people_also_ask": "informational",
    "related_questions": "informational",
    "knowledge_graph": "informational",
    "reviews": "proof",
    "review": "proof",
    "rating": "proof",
    "site_links": "navigation",
    "sitelinks": "navigation",
}


def _normalize_query_text(value: str) -> str:
    return f" {re.sub(r'[^a-z0-9]+', ' ', (value or '').lower()).strip()} "


def _normalize_signal(value: Any) -> str:
    if isinstance(value, dict):
        value = (
            value.get("type")
            or value.get("feature")
            or value.get("name")
            or value.get("title")
            or ""
        )
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").lower()).strip("_")


def _normalize_serp_features(serp_features: list[Any] | None) -> list[str]:
    seen = set()
    normalized = []
    for feature in serp_features or []:
        value = _normalize_signal(feature)
        if value and value not in seen:
            seen.add(value)
            normalized.append(value)
    return normalized


def _related_keyword_text(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("keyword") or "")
    return str(value or "")


def _normalize_related_keywords(related_keywords: list[Any] | None) -> list[str]:
    seen = set()
    normalized = []
    for item in related_keywords or []:
        value = _related_keyword_text(item).strip()
        if value and value.lower() not in seen:
            seen.add(value.lower())
            normalized.append(value)
    return normalized


def _score_text_signals(
    text: str,
    *,
    weight: float,
    scores: dict[str, float],
    matches: dict[str, set[str]],
) -> None:
    normalized = _normalize_query_text(text)
    if not normalized.strip():
        return

    for intent, terms in _INTENT_TERMS.items():
        for term in terms:
            normalized_term = _normalize_query_text(term)
            if normalized_term.strip() == "best" and " best practices " in normalized:
                continue
            if normalized_term in normalized:
                scores[intent] = scores.get(intent, 0.0) + weight
                matches.setdefault(intent, set()).add(term)


def classify_search_intent(
    keyword: str,
    *,
    serp_features: list[Any] | None = None,
    related_keywords: list[Any] | None = None,
) -> dict[str, Any]:
    """Classify query intent using durable, deterministic SEO signals."""
    scores: dict[str, float] = {}
    matches: dict[str, set[str]] = {}
    feature_intents: dict[str, list[str]] = {}

    _score_text_signals(keyword, weight=1.0, scores=scores, matches=matches)

    related_texts = [_related_keyword_text(item) for item in (related_keywords or [])[:10]]
    for related in related_texts:
        _score_text_signals(related, weight=0.25, scores=scores, matches=matches)

    normalized_features = _normalize_serp_features(serp_features)
    for feature in normalized_features:
        for feature_key, intent in _SERP_FEATURE_INTENTS.items():
            if feature_key in feature:
                scores[intent] = scores.get(intent, 0.0) + 1.25
                feature_intents.setdefault(intent, []).append(feature)
                break

    if not scores:
        return {
            "intent": "other",
            "confidence": 0.1,
            "signals": {
                "matched_terms": {},
                "serp_features": normalized_features,
                "feature_intents": {},
                "related_keywords_sample": [value for value in related_texts[:5] if value],
                "scores": {},
            },
        }

    ranked = sorted(
        scores.items(),
        key=lambda item: (-item[1], _INTENT_PRIORITY.get(item[0], 99), item[0]),
    )
    intent, top_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0
    margin = top_score - second_score
    confidence = 0.35 + min(0.35, top_score * 0.11) + min(0.15, margin * 0.08)
    if feature_intents:
        confidence += 0.1

    return {
        "intent": intent,
        "confidence": round(min(0.95, confidence), 2),
        "signals": {
            "matched_terms": {
                key: sorted(value)
                for key, value in sorted(matches.items())
            },
            "serp_features": normalized_features[:20],
            "feature_intents": feature_intents,
            "related_keywords_sample": [value for value in related_texts[:5] if value],
            "scores": {
                key: round(value, 2)
                for key, value in sorted(scores.items())
            },
            "score_margin": round(margin, 2),
        },
    }


async def _fetch_serp_features_for_intent(keyword: str) -> list[str]:
    try:
        serp_analysis = await get_serp_analysis(keyword)
    except Exception as exc:  # noqa: BLE001  Isolate optional provider failures
        logger.warning("SERP intent lookup failed: %s", type(exc).__name__)
        return []
    return _normalize_serp_features(serp_analysis.get("features", []))


async def _seo_record_for_gap(db: AsyncSession, gap_id: str) -> SEOData | None:
    existing_seo = await db.execute(select(SEOData).where(SEOData.gap_id == gap_id))
    return existing_seo.scalar_one_or_none()


def _apply_seo_record(
    seo_record: SEOData,
    *,
    gap: ContentGap,
    monthly_volume: int,
    difficulty: float | None,
    cpc: float,
    serp_features: list[str],
    related_keywords: list[str],
    intent: dict[str, Any],
) -> None:
    seo_record.keyword = gap.topic
    seo_record.monthly_volume = monthly_volume
    seo_record.difficulty = difficulty
    seo_record.cpc = cpc
    seo_record.serp_features = serp_features
    seo_record.related_keywords = related_keywords
    seo_record.search_intent = intent["intent"]
    seo_record.intent_confidence = intent["confidence"]
    seo_record.intent_signals = intent["signals"]
    seo_record.fetched_at = utc_now()


async def enrich_gaps_with_seo(project_id: str, db: AsyncSession) -> dict[str, Any]:
    """Fetch SEO data for all open gaps in a project and compute priority scores."""
    result = await db.execute(
        select(ContentGap).where(
            ContentGap.project_id == project_id,
            ContentGap.status.in_(["open", "acknowledged"]),
        )
    )
    gaps = result.scalars().all()
    if not gaps:
        return {"enriched": 0}

    keywords = [g.topic for g in gaps]
    volume_data = await get_search_volume(keywords)

    vol_map: dict[str, dict[str, Any]] = {}
    for v in volume_data:
        vol_map[v["keyword"].lower()] = v

    enriched_count = 0
    serp_intent_lookups = 0
    serp_intent_limit = max(settings.seo_serp_intent_limit, 0)
    for gap in gaps:
        keyword_lower = gap.topic.lower()
        seo_info = vol_map.get(keyword_lower)
        seo_record = await _seo_record_for_gap(db, gap.id)

        if seo_info:
            monthly_vol = seo_info.get("monthly_volume", 0) or 0
            cpc = seo_info.get("cpc", 0) or 0
            related_keywords = _normalize_related_keywords(seo_info.get("related_keywords") or [])
            serp_features = _normalize_serp_features(
                seo_info.get("serp_features") or (seo_record.serp_features if seo_record else [])
            )
            if serp_intent_lookups < serp_intent_limit:
                fetched_features = await _fetch_serp_features_for_intent(gap.topic)
                serp_intent_lookups += 1
                if fetched_features:
                    serp_features = fetched_features

            # Google Ads competition measures advertisers, not organic rankings.
            difficulty = seo_info.get("difficulty")
            seo_opportunity = _calculate_seo_opportunity(monthly_vol, difficulty, cpc)
            intent = classify_search_intent(
                gap.topic,
                serp_features=serp_features,
                related_keywords=related_keywords,
            )

            gap.seo_opportunity = seo_opportunity
            gap.priority_score = gap.severity * seo_opportunity

            if not seo_record:
                seo_record = SEOData(gap_id=gap.id)
                db.add(seo_record)
            _apply_seo_record(
                seo_record,
                gap=gap,
                monthly_volume=monthly_vol,
                difficulty=difficulty,
                cpc=cpc,
                serp_features=serp_features,
                related_keywords=related_keywords,
                intent=intent,
            )

            enriched_count += 1
        else:
            related = await get_related_keywords(gap.topic)
            if related:
                total_vol = sum(r.get("monthly_volume", 0) for r in related[:5])
                known = [r["difficulty"] for r in related[:5] if r.get("difficulty") is not None]
                avg_diff = sum(known) / len(known) if known else None
                avg_cpc = sum(r.get("cpc", 0) or 0 for r in related[:5]) / max(len(related[:5]), 1)
                related_keywords = _normalize_related_keywords(related[:10])
                serp_features = _normalize_serp_features(seo_record.serp_features if seo_record else [])
                if serp_intent_lookups < serp_intent_limit:
                    fetched_features = await _fetch_serp_features_for_intent(gap.topic)
                    serp_intent_lookups += 1
                    if fetched_features:
                        serp_features = fetched_features

                monthly_vol = total_vol // max(len(related[:5]), 1)
                seo_opportunity = _calculate_seo_opportunity(monthly_vol, avg_diff, avg_cpc)
                intent = classify_search_intent(
                    gap.topic,
                    serp_features=serp_features,
                    related_keywords=related_keywords,
                )
                gap.seo_opportunity = seo_opportunity
                gap.priority_score = gap.severity * seo_opportunity

                if not seo_record:
                    seo_record = SEOData(gap_id=gap.id)
                    db.add(seo_record)
                _apply_seo_record(
                    seo_record,
                    gap=gap,
                    monthly_volume=monthly_vol,
                    difficulty=avg_diff,
                    cpc=avg_cpc,
                    serp_features=serp_features,
                    related_keywords=related_keywords,
                    intent=intent,
                )
                enriched_count += 1

    await db.commit()
    return {
        "enriched": enriched_count,
        "total_gaps": len(gaps),
        "serp_intent_lookups": serp_intent_lookups,
    }


def _calculate_seo_opportunity(volume: int, difficulty: float | None, cpc: float) -> float:
    """Compute normalized SEO opportunity score (0-1).

    Formula: volume_score * difficulty_inverse * (1 + commercial_intent_bonus)
    """
    if volume <= 0:
        return 0.0

    if volume > 10000:
        vol_score = 1.0
    elif volume > 5000:
        vol_score = 0.8
    elif volume > 1000:
        vol_score = 0.6
    elif volume > 100:
        vol_score = 0.4
    elif volume > 10:
        vol_score = 0.2
    else:
        vol_score = 0.1

    # Preserve the existing neutral weight when difficulty is unavailable.
    diff_inverse = 0.5 if difficulty is None else max(0.1, 1.0 - (difficulty / 100.0))

    commercial_bonus = 0
    if cpc > 5:
        commercial_bonus = 0.15
    elif cpc > 1:
        commercial_bonus = 0.1
    elif cpc > 0:
        commercial_bonus = 0.05

    return min(1.0, vol_score * diff_inverse * (1 + commercial_bonus))
