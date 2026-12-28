"""SEO enrichment routes."""


from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agents.tools.seo_api import get_search_volume, get_serp_analysis
from api.deps import get_current_actor, require_role
from api.project_access import require_project_access
from api.schemas import (
    KeywordLookupResponse,
    SEOEnrichResponse,
    SEOOpportunitiesResponse,
    SERPAnalysisResponse,
)
from api.task_registry import queue_tracked_task, reject_duplicate_active_task
from billing.deps import (
    record_accepted_task_usage,
    record_billable_usage,
    require_quota,
)
from models.gap import ContentGap, SEOData
from rate_limit import limiter
from storage.postgres import get_db
from tasks.seo_tasks import enrich_project_seo

router = APIRouter(prefix="/seo", tags=["seo"])


class KeywordQuery(BaseModel):
    keyword: str = Field(..., min_length=1)

    @field_validator("keyword")
    @classmethod
    def normalize_keyword(cls, value: str) -> str:
        normalized = " ".join(value.strip().split())
        if not normalized:
            raise ValueError("Keyword is required")
        if any(ord(char) < 32 for char in normalized):
            raise ValueError("Keyword cannot contain control characters")
        if len(normalized) > 120:
            raise ValueError("Keyword must be 120 characters or fewer")
        return normalized


@router.post("/{project_id}/enrich", response_model=SEOEnrichResponse)
@limiter.limit("5/minute")
async def enrich_project_gaps(
    request: Request,
    project_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
    _plan: dict = Depends(require_quota("api_calls_per_day")),
):
    """Enrich all open gaps with SEO data and compute priority scores."""
    org_id = actor["org_id"]
    await require_project_access(project_id, actor, db, minimum_role="editor")
    await reject_duplicate_active_task(
        db,
        org_id=org_id,
        project_id=project_id,
        task_type="enrich_seo",
        resource_type="project",
        resource_id=project_id,
        display_name="SEO enrichment",
    )

    task_run = await queue_tracked_task(
        db,
        enrich_project_seo,
        org_id=org_id,
        project_id=project_id,
        initiated_by_user_id=actor["user_id"],
        task_type="enrich_seo",
        source_route=f"POST /api/v1/seo/{project_id}/enrich",
        args=[project_id],
        resource_type="project",
        resource_id=project_id,
    )
    await record_accepted_task_usage(db, task_run, org_id, "api_calls_per_day", project_id=project_id)
    return {"task_id": task_run.task_id, "enriched": 0, "skipped": 0}


@router.get("/{project_id}/opportunities", response_model=SEOOpportunitiesResponse)
async def seo_opportunities(
    project_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Get gaps ranked by SEO opportunity (priority_score)."""
    await require_project_access(project_id, actor, db, minimum_role="viewer")

    result = await db.execute(
        select(ContentGap, SEOData)
        .outerjoin(SEOData, SEOData.gap_id == ContentGap.id)
        .where(ContentGap.project_id == project_id)
        .order_by(ContentGap.priority_score.desc())
        .limit(50)
    )
    rows = result.all()

    opportunities = []
    for gap, seo in rows:
        opportunities.append({
            "gap_id": gap.id,
            "topic": gap.topic,
            "gap_type": gap.gap_type,
            "severity": gap.severity,
            "seo_opportunity": gap.seo_opportunity,
            "priority_score": gap.priority_score,
            "status": gap.status,
            "enriched": seo is not None,
            "keyword": seo.keyword if seo else gap.topic,
            "monthly_volume": seo.monthly_volume if seo else 0,
            "difficulty": seo.difficulty if seo else None,
            "cpc": seo.cpc if seo else 0,
            "serp_features": seo.serp_features if seo else [],
            "related_keywords": seo.related_keywords if seo else [],
            "search_intent": seo.search_intent if seo else None,
            "intent_confidence": seo.intent_confidence if seo else 0,
            "intent_signals": seo.intent_signals if seo else {},
        })

    return {"opportunities": opportunities}


@router.post("/keyword-lookup", response_model=KeywordLookupResponse)
@limiter.limit("10/minute")
async def keyword_lookup(
    request: Request,
    body: KeywordQuery,
    actor: dict = Depends(require_role("editor")),
    db: AsyncSession = Depends(get_db),
    _plan: dict = Depends(require_quota("api_calls_per_day")),
):
    """Quick keyword volume lookup."""
    data = await get_search_volume([body.keyword])
    await record_billable_usage(db, actor["org_id"], "api_calls_per_day")
    await db.commit()
    return {"results": data}


@router.post("/serp-analysis", response_model=SERPAnalysisResponse)
@limiter.limit("10/minute")
async def serp_analysis(
    request: Request,
    body: KeywordQuery,
    actor: dict = Depends(require_role("editor")),
    db: AsyncSession = Depends(get_db),
    _plan: dict = Depends(require_quota("api_calls_per_day")),
):
    """SERP analysis for a keyword."""
    data = await get_serp_analysis(body.keyword)
    await record_billable_usage(db, actor["org_id"], "api_calls_per_day")
    await db.commit()
    return data
