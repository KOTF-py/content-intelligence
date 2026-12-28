"""Competitor management and analysis routes."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import AnyHttpUrl, BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agents.competitor_agent import competitor_collection_name, get_comparison_summary
from api.deps import get_current_actor
from api.project_access import require_project_access
from api.resource_locks import acquire_site_config_lock
from api.schemas import (
    ComparisonSummaryResponse,
    CompetitorAnalysisResponse,
    CompetitorListItem,
    CompetitorOut,
)
from api.task_registry import queue_tracked_task, reject_duplicate_active_task
from billing.deps import record_accepted_task_usage, require_quota
from models.competitor import CompetitorDomain
from rate_limit import limiter
from services.audit_events import record_project_audit_event
from storage.postgres import get_db
from storage.vector_store import delete_by_metadata
from tasks.competitor_tasks import analyze_competitor_task
from utils.url import canonical_site_url, configured_fetch_url_error, url_matches_domain

router = APIRouter(prefix="/competitors", tags=["competitors"])


class CompetitorAdd(BaseModel):
    url: AnyHttpUrl
    name: str | None = Field(default=None)
    sitemap_url: AnyHttpUrl | None = Field(default=None)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        name = " ".join(value.strip().split())
        if not name:
            return None
        if len(name) > 255:
            raise ValueError("Competitor name is too long")
        if any(ord(char) < 32 for char in name):
            raise ValueError("Competitor name cannot contain control characters")
        return name


class CompetitorUpdate(BaseModel):
    name: str | None = Field(default=None)
    sitemap_url: AnyHttpUrl | None = Field(default=None)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        return CompetitorAdd.normalize_name(value)


def _normalized_sitemap_url(value: AnyHttpUrl | None) -> str | None:
    return str(value) if value else None


def _validate_competitor_sitemap_url(
    sitemap_url: str | None,
    competitor_url: str,
) -> None:
    if not sitemap_url:
        return
    if error := configured_fetch_url_error(sitemap_url):
        raise HTTPException(400, f"Competitor sitemap URL {error}")
    if not url_matches_domain(sitemap_url, competitor_url):
        raise HTTPException(
            400,
            "Competitor sitemap URL must use the competitor domain",
        )


def _project_name_from_access(access) -> str | None:
    project = getattr(access, "project", None)
    name = getattr(project, "name", None)
    return name if isinstance(name, str) else None


def _competitor_audit_metadata(
    competitor: CompetitorDomain,
    *,
    project_name: str | None = None,
    deleted_vectors: int | None = None,
    previous: dict | None = None,
    current: dict | None = None,
) -> dict:
    metadata = {
        "project_name": project_name,
        "competitor_id": competitor.id,
        "competitor_url": competitor.url,
        "competitor_name": competitor.name,
        "sitemap_url": competitor.sitemap_url,
    }
    if deleted_vectors is not None:
        metadata["deleted_vectors"] = deleted_vectors
    if previous is not None:
        metadata["previous"] = previous
    if current is not None:
        metadata["current"] = current
    return metadata


def _competitor_config_state(competitor: CompetitorDomain) -> dict:
    return {
        "name": competitor.name,
        "sitemap_url": competitor.sitemap_url,
    }


@router.post("/{project_id}", response_model=CompetitorOut)
async def add_competitor(
    project_id: str,
    body: CompetitorAdd,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    access = await require_project_access(project_id, actor, db, minimum_role="editor")
    url = canonical_site_url(str(body.url))
    sitemap_url = _normalized_sitemap_url(body.sitemap_url)
    _validate_competitor_sitemap_url(sitemap_url, url)
    await acquire_site_config_lock(
        db,
        resource_type="competitor_domain",
        project_id=project_id,
        canonical_url=url,
    )
    duplicate = await db.execute(
        select(CompetitorDomain).where(
            CompetitorDomain.project_id == project_id,
            CompetitorDomain.url == url,
        )
    )
    if duplicate.scalar_one_or_none():
        raise HTTPException(409, "Competitor already exists for this project")

    comp = CompetitorDomain(
        id=str(uuid.uuid4()),
        project_id=project_id,
        url=url,
        name=body.name or url,
        sitemap_url=sitemap_url,
    )
    db.add(comp)
    record_project_audit_event(
        db,
        org_id=actor["org_id"],
        project_id=project_id,
        actor_user_id=actor["user_id"],
        event_type="competitor_domain_added",
        metadata=_competitor_audit_metadata(comp, project_name=_project_name_from_access(access)),
    )
    await db.commit()
    await db.refresh(comp)
    return {"id": comp.id, "url": comp.url, "name": comp.name, "sitemap_url": comp.sitemap_url}


@router.get("/{project_id}", response_model=list[CompetitorListItem])
async def list_competitors(
    project_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    await require_project_access(project_id, actor, db, minimum_role="viewer")

    result = await db.execute(
        select(CompetitorDomain)
        .where(CompetitorDomain.project_id == project_id)
        .offset(skip)
        .limit(limit)
    )
    comps = result.scalars().all()
    return [
        {
            "id": c.id, "url": c.url, "name": c.name,
            "sitemap_url": c.sitemap_url,
            "page_count": c.page_count,
            "last_analyzed": c.last_analyzed.isoformat() if c.last_analyzed else None,
        }
        for c in comps
    ]


@router.patch("/{project_id}/{competitor_id}", response_model=CompetitorOut)
async def update_competitor(
    project_id: str,
    competitor_id: str,
    body: CompetitorUpdate,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    access = await require_project_access(project_id, actor, db, minimum_role="editor")

    result = await db.execute(
        select(CompetitorDomain).where(
            CompetitorDomain.id == competitor_id,
            CompetitorDomain.project_id == project_id,
        )
    )
    comp = result.scalar_one_or_none()
    if not comp:
        raise HTTPException(404, "Competitor not found")

    fields_set = body.model_fields_set
    previous = _competitor_config_state(comp)
    requested = dict(previous)
    if "name" in fields_set:
        requested["name"] = body.name or comp.url
    if "sitemap_url" in fields_set:
        sitemap_url = _normalized_sitemap_url(body.sitemap_url)
        _validate_competitor_sitemap_url(sitemap_url, comp.url)
        requested["sitemap_url"] = sitemap_url
    if requested == previous:
        return {"id": comp.id, "url": comp.url, "name": comp.name, "sitemap_url": comp.sitemap_url}

    comp.name = requested["name"]
    comp.sitemap_url = requested["sitemap_url"]
    record_project_audit_event(
        db,
        org_id=actor["org_id"],
        project_id=project_id,
        actor_user_id=actor["user_id"],
        event_type="competitor_domain_updated",
        metadata=_competitor_audit_metadata(
            comp,
            project_name=_project_name_from_access(access),
            previous=previous,
            current=requested,
        ),
    )

    await db.commit()
    await db.refresh(comp)
    return {"id": comp.id, "url": comp.url, "name": comp.name, "sitemap_url": comp.sitemap_url}


@router.post("/{project_id}/{competitor_id}/analyze", response_model=CompetitorAnalysisResponse)
@limiter.limit("5/minute")
async def analyze_competitor_route(
    request: Request,
    project_id: str, competitor_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
    _plan: dict = Depends(require_quota("api_calls_per_day")),
):
    """Dispatch competitor crawl + analysis to Celery; client polls /tasks/{id}."""
    org_id = actor["org_id"]
    await require_project_access(project_id, actor, db, minimum_role="editor")

    comp = await db.execute(
        select(CompetitorDomain).where(
            CompetitorDomain.id == competitor_id,
            CompetitorDomain.project_id == project_id,
        )
    )
    if not comp.scalar_one_or_none():
        raise HTTPException(404, "Competitor not found")
    await reject_duplicate_active_task(
        db,
        org_id=org_id,
        project_id=project_id,
        task_type="analyze_competitor",
        resource_type="competitor_domain",
        resource_id=competitor_id,
        display_name="Competitor analysis",
    )

    task_run = await queue_tracked_task(
        db,
        analyze_competitor_task,
        org_id=org_id,
        project_id=project_id,
        initiated_by_user_id=actor["user_id"],
        task_type="analyze_competitor",
        source_route=f"POST /api/v1/competitors/{project_id}/{competitor_id}/analyze",
        args=[competitor_id, project_id, actor["user_id"]],
        resource_type="competitor_domain",
        resource_id=competitor_id,
    )
    await record_accepted_task_usage(db, task_run, org_id, "api_calls_per_day", project_id=project_id)
    return {"task_id": task_run.task_id, "competitor_id": competitor_id, "status": "queued"}


@router.get("/{project_id}/comparison", response_model=ComparisonSummaryResponse)
async def comparison_summary(
    project_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Get topic coverage comparison across all competitors."""
    await require_project_access(project_id, actor, db, minimum_role="viewer")

    return await get_comparison_summary(project_id, db)


@router.delete("/{project_id}/{competitor_id}", status_code=204)
async def delete_competitor(
    project_id: str, competitor_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    access = await require_project_access(project_id, actor, db, minimum_role="admin")

    result = await db.execute(
        select(CompetitorDomain).where(
            CompetitorDomain.id == competitor_id,
            CompetitorDomain.project_id == project_id,
        )
    )
    comp = result.scalar_one_or_none()
    if not comp:
        raise HTTPException(404, "Competitor not found")
    deleted_vectors = await delete_by_metadata(
        competitor_collection_name(competitor_id),
        {"$and": [{"project_id": project_id}, {"competitor_domain_id": competitor_id}]},
        session=db,
    )
    record_project_audit_event(
        db,
        org_id=actor["org_id"],
        project_id=project_id,
        actor_user_id=actor["user_id"],
        event_type="competitor_domain_deleted",
        metadata=_competitor_audit_metadata(
            comp,
            project_name=_project_name_from_access(access),
            deleted_vectors=deleted_vectors,
        ),
    )
    await db.delete(comp)
    await db.commit()
