"""Project CRUD routes."""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_current_actor, normalize_role, require_role
from api.project_access import (
    ensure_project_access,
    require_project_access,
    role_allows,
)
from api.resource_locks import acquire_site_config_lock
from api.schemas import DomainOut
from billing.deps import require_quota
from models.domain import Domain, Project, ProjectMember
from services.audit_events import record_project_audit_event
from services.document_retention import (
    delete_project_external_source_bytes,
    find_project_retention_blockers,
)
from storage.document_storage import DocumentStorageError
from storage.postgres import get_db
from storage.vector_store import delete_by_metadata_all_collections
from utils.url import canonical_site_url, configured_fetch_url_error, url_matches_domain

router = APIRouter(prefix="/projects", tags=["projects"])

ProjectMemberRole = Literal["viewer", "contributor", "editor", "admin"]


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = Field(default="", max_length=2000)


class DomainAdd(BaseModel):
    url: AnyHttpUrl
    sitemap_url: AnyHttpUrl | None = None
    crawl_delay_seconds: float | None = Field(default=None, ge=0, le=60)
    crawl_robots_policy: Literal["respect", "ignore", "block_all"] = "respect"
    crawl_max_concurrency: int = Field(default=1, ge=1, le=10)


class DomainUpdate(BaseModel):
    sitemap_url: AnyHttpUrl | None = None
    crawl_delay_seconds: float | None = Field(default=None, ge=0, le=60)
    crawl_robots_policy: Literal["respect", "ignore", "block_all"] | None = None
    crawl_max_concurrency: int | None = Field(default=None, ge=1, le=10)


class ProjectMemberCreate(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=255)
    email: str | None = Field(default=None, max_length=320)
    display_name: str | None = Field(default=None, max_length=255)
    role: ProjectMemberRole = "contributor"

    @field_validator("user_id")
    @classmethod
    def user_id_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("user_id cannot be blank")
        return value

    @field_validator("email", "display_name")
    @classmethod
    def blank_optional_to_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class ProjectMemberUpdate(BaseModel):
    email: str | None = Field(default=None, max_length=320)
    display_name: str | None = Field(default=None, max_length=255)
    role: ProjectMemberRole | None = None

    @field_validator("email", "display_name")
    @classmethod
    def blank_optional_to_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str
    org_id: str
    created_at: datetime
    domain_count: int = 0


class ProjectMemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    user_id: str
    email: str | None = None
    display_name: str | None = None
    role: str
    created_by_user_id: str | None = None
    updated_by_user_id: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


def _domain_out(domain: Domain) -> dict:
    return {
        "id": domain.id,
        "url": domain.url,
        "sitemap_url": domain.sitemap_url,
        "crawl_delay_seconds": domain.crawl_delay_seconds,
        "crawl_robots_policy": domain.crawl_robots_policy or "respect",
        "crawl_max_concurrency": domain.crawl_max_concurrency or 1,
        "page_count": domain.page_count,
        "last_crawl": domain.last_crawl,
        "crawl_status": domain.crawl_status,
    }


def _normalized_sitemap_url(value: AnyHttpUrl | None) -> str | None:
    return str(value) if value else None


def _validate_domain_sitemap_url(sitemap_url: str | None, domain_url: str) -> None:
    if not sitemap_url:
        return
    if error := configured_fetch_url_error(sitemap_url):
        raise HTTPException(400, f"Domain sitemap URL {error}")
    if not url_matches_domain(sitemap_url, domain_url):
        raise HTTPException(400, "Domain sitemap URL must use the domain host")


def _domain_crawl_policy_state(domain: Domain) -> dict:
    return {
        "sitemap_url": domain.sitemap_url,
        "crawl_delay_seconds": domain.crawl_delay_seconds,
        "crawl_robots_policy": domain.crawl_robots_policy or "respect",
        "crawl_max_concurrency": domain.crawl_max_concurrency or 1,
    }


def _member_audit_metadata(
    member: ProjectMember,
    *,
    project_name: str | None = None,
    previous: dict | None = None,
    current: dict | None = None,
) -> dict:
    metadata = {
        "project_name": project_name,
        "member_id": member.id,
        "target_user_id": member.user_id,
        "target_email": member.email,
        "target_display_name": member.display_name,
        "role": member.role,
    }
    if previous is not None:
        metadata["previous"] = previous
    if current is not None:
        metadata["current"] = current
    return metadata


def _domain_audit_metadata(
    domain: Domain,
    *,
    project_name: str | None = None,
    previous: dict | None = None,
    current: dict | None = None,
) -> dict:
    metadata = {
        "project_name": project_name,
        "domain_id": domain.id,
        "domain_url": domain.url,
        "sitemap_url": domain.sitemap_url,
        "crawl_delay_seconds": domain.crawl_delay_seconds,
        "crawl_robots_policy": domain.crawl_robots_policy,
        "crawl_max_concurrency": domain.crawl_max_concurrency,
    }
    if previous is not None:
        metadata["previous"] = previous
    if current is not None:
        metadata["current"] = current
    return metadata


async def _require_member(project_id: str, member_id: str, db: AsyncSession) -> ProjectMember:
    result = await db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.id == member_id,
        )
    )
    member = result.scalar_one_or_none()
    if not member:
        raise HTTPException(404, "Project member not found")
    return member


async def _ensure_admin_member_can_be_removed_or_downgraded(
    project_id: str,
    member: ProjectMember,
    db: AsyncSession,
) -> None:
    if normalize_role(member.role) != "admin":
        return
    result = await db.execute(
        select(func.count(ProjectMember.id)).where(
            ProjectMember.project_id == project_id,
            ProjectMember.role == "admin",
        )
    )
    admin_count = int(result.scalar() or 0)
    if admin_count <= 1:
        raise HTTPException(409, "Project must keep at least one admin member")


@router.post("", response_model=ProjectOut, status_code=201)
async def create_project(
    body: ProjectCreate,
    actor: dict = Depends(require_role("editor")),
    db: AsyncSession = Depends(get_db),
    _plan: dict = Depends(require_quota("max_projects")),
):
    org_id = actor["org_id"]
    project = Project(name=body.name, description=body.description or "", org_id=org_id)
    db.add(project)
    await db.commit()
    await db.refresh(project)
    return ProjectOut(
        id=project.id, name=project.name, description=project.description,
        org_id=project.org_id, created_at=project.created_at, domain_count=0,
    )


@router.get("", response_model=list[ProjectOut])
async def list_projects(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    org_id = actor["org_id"]
    query = (
        select(Project, func.count(Domain.id).label("domain_count"))
        .outerjoin(Domain, Domain.project_id == Project.id)
        .where(Project.org_id == org_id)
        .group_by(Project.id)
        .order_by(Project.created_at.desc())
        .offset(skip)
        .limit(limit)
    )

    if not role_allows(actor.get("role"), "admin"):
        member_count = (
            select(func.count(ProjectMember.id))
            .where(ProjectMember.project_id == Project.id)
            .correlate(Project)
            .scalar_subquery()
        )
        user_member_exists = (
            select(ProjectMember.id)
            .where(
                ProjectMember.project_id == Project.id,
                ProjectMember.org_id == org_id,
                ProjectMember.user_id == actor["user_id"],
            )
            .exists()
        )
        query = query.where(or_(member_count == 0, user_member_exists))

    result = await db.execute(query)
    rows = result.all()
    return [
        ProjectOut(
            id=p.id, name=p.name, description=p.description,
            org_id=p.org_id, created_at=p.created_at,
            domain_count=count,
        )
        for p, count in rows
    ]


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(
    project_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Project, func.count(Domain.id).label("domain_count"))
        .outerjoin(Domain, Domain.project_id == Project.id)
        .where(Project.id == project_id, Project.org_id == actor["org_id"])
        .group_by(Project.id)
    )
    row = result.one_or_none()
    if not row:
        raise HTTPException(404, "Project not found")
    project, domain_count = row
    await ensure_project_access(project, actor, db, minimum_role="viewer")
    return ProjectOut(
        id=project.id, name=project.name, description=project.description,
        org_id=project.org_id, created_at=project.created_at,
        domain_count=domain_count,
    )


@router.get("/{project_id}/members", response_model=list[ProjectMemberOut])
async def list_project_members(
    project_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    access = await require_project_access(project_id, actor, db, minimum_role="viewer")
    result = await db.execute(
        select(ProjectMember)
        .where(ProjectMember.project_id == project_id, ProjectMember.org_id == access.project.org_id)
        .order_by(ProjectMember.created_at.asc())
    )
    return result.scalars().all()


@router.post("/{project_id}/members", response_model=ProjectMemberOut, status_code=201)
async def add_project_member(
    project_id: str,
    body: ProjectMemberCreate,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    access = await require_project_access(project_id, actor, db, minimum_role="admin")
    member = ProjectMember(
        id=str(uuid.uuid4()),
        project_id=project_id,
        org_id=access.project.org_id,
        user_id=body.user_id,
        email=body.email,
        display_name=body.display_name,
        role=body.role,
        created_by_user_id=actor["user_id"],
        updated_by_user_id=actor["user_id"],
    )
    db.add(member)
    record_project_audit_event(
        db,
        org_id=access.project.org_id,
        project_id=project_id,
        actor_user_id=actor["user_id"],
        event_type="project_member_added",
        metadata=_member_audit_metadata(member, project_name=access.project.name),
    )
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Project member already exists") from exc
    await db.refresh(member)
    return member


@router.patch("/{project_id}/members/{member_id}", response_model=ProjectMemberOut)
async def update_project_member(
    project_id: str,
    member_id: str,
    body: ProjectMemberUpdate,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    org_id = actor["org_id"]
    access = await require_project_access(project_id, actor, db, minimum_role="admin")
    member = await _require_member(project_id, member_id, db)
    if member.org_id != org_id:
        raise HTTPException(404, "Project member not found")

    previous = {
        "email": member.email,
        "display_name": member.display_name,
        "role": member.role,
    }
    if "email" in body.model_fields_set:
        member.email = body.email
    if "display_name" in body.model_fields_set:
        member.display_name = body.display_name
    if body.role is not None:
        if normalize_role(body.role) != "admin":
            await _ensure_admin_member_can_be_removed_or_downgraded(project_id, member, db)
        member.role = body.role
    member.updated_by_user_id = actor["user_id"]
    current = {
        "email": member.email,
        "display_name": member.display_name,
        "role": member.role,
    }
    record_project_audit_event(
        db,
        org_id=access.project.org_id,
        project_id=project_id,
        actor_user_id=actor["user_id"],
        event_type="project_member_updated",
        metadata=_member_audit_metadata(
            member,
            project_name=access.project.name,
            previous=previous,
            current=current,
        ),
    )
    await db.commit()
    await db.refresh(member)
    return member


@router.delete("/{project_id}/members/{member_id}", status_code=204)
async def delete_project_member(
    project_id: str,
    member_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    org_id = actor["org_id"]
    access = await require_project_access(project_id, actor, db, minimum_role="admin")
    member = await _require_member(project_id, member_id, db)
    if member.org_id != org_id:
        raise HTTPException(404, "Project member not found")
    await _ensure_admin_member_can_be_removed_or_downgraded(project_id, member, db)
    record_project_audit_event(
        db,
        org_id=access.project.org_id,
        project_id=project_id,
        actor_user_id=actor["user_id"],
        event_type="project_member_removed",
        metadata=_member_audit_metadata(member, project_name=access.project.name),
    )
    await db.delete(member)
    await db.commit()


@router.delete("/{project_id}", status_code=204)
async def delete_project(
    project_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    access = await require_project_access(project_id, actor, db, minimum_role="admin")
    project = access.project
    project_name = project.name
    project_org_id = project.org_id
    blockers = await find_project_retention_blockers(db, project_id=project_id)
    if blockers:
        record_project_audit_event(
            db,
            org_id=project_org_id,
            project_id=project_id,
            actor_user_id=actor["user_id"],
            event_type="project_delete_blocked",
            metadata={
                "project_name": project_name,
                "reason": "retention_blockers",
                "blocker_count": len(blockers),
                "blockers": blockers,
            },
        )
        await db.commit()
        raise HTTPException(
            409,
            {
                "error": "Project contains retention-protected documents",
                "blockers": blockers,
            },
        )
    started_event = record_project_audit_event(
        db,
        org_id=project_org_id,
        project_id=project_id,
        actor_user_id=actor["user_id"],
        event_type="project_delete_started",
        metadata={
            "project_name": project_name,
            "retention_blockers_checked": True,
        },
    )
    await db.commit()
    try:
        source_cleanup = await delete_project_external_source_bytes(
            db,
            project_id=project_id,
            actor_user_id=actor["user_id"],
        )
    except DocumentStorageError as exc:
        record_project_audit_event(
            db,
            org_id=project_org_id,
            project_id=project_id,
            actor_user_id=actor["user_id"],
            event_type="project_delete_failed",
            metadata={
                "project_name": project_name,
                "stage": "source_storage_cleanup",
                "started_event_id": started_event.id,
                "error": str(exc),
            },
        )
        await db.commit()
        raise HTTPException(503, str(exc)) from exc
    try:
        deleted_vectors = await delete_by_metadata_all_collections({"project_id": project_id}, session=db)
        record_project_audit_event(
            db,
            org_id=project_org_id,
            project_id=project_id,
            actor_user_id=actor["user_id"],
            event_type="project_delete_completed",
            metadata={
                "project_name": project_name,
                "started_event_id": started_event.id,
                "source_cleanup": source_cleanup,
                "deleted_vectors": deleted_vectors,
            },
        )
        await db.delete(project)
        await db.commit()
    except Exception as exc:
        await db.rollback()
        record_project_audit_event(
            db,
            org_id=project_org_id,
            project_id=project_id,
            actor_user_id=actor["user_id"],
            event_type="project_delete_failed",
            metadata={
                "project_name": project_name,
                "stage": "project_sql_delete",
                "started_event_id": started_event.id,
                "source_cleanup": source_cleanup,
                "error": type(exc).__name__,
            },
        )
        await db.commit()
        raise


@router.post("/{project_id}/domains", response_model=DomainOut, status_code=201)
async def add_domain(
    project_id: str,
    body: DomainAdd,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    access = await require_project_access(project_id, actor, db, minimum_role="editor")
    domain_url = canonical_site_url(str(body.url))
    sitemap_url = _normalized_sitemap_url(body.sitemap_url)
    _validate_domain_sitemap_url(sitemap_url, domain_url)
    await acquire_site_config_lock(
        db,
        resource_type="owned_domain",
        project_id=project_id,
        canonical_url=domain_url,
    )
    duplicate = await db.execute(
        select(Domain).where(Domain.project_id == project_id, Domain.url == domain_url)
    )
    if duplicate.scalar_one_or_none():
        raise HTTPException(409, "Domain already exists for this project")

    domain = Domain(
        id=str(uuid.uuid4()),
        project_id=project_id,
        url=domain_url,
        sitemap_url=sitemap_url,
        crawl_delay_seconds=body.crawl_delay_seconds,
        crawl_robots_policy=body.crawl_robots_policy,
        crawl_max_concurrency=body.crawl_max_concurrency,
    )
    db.add(domain)
    record_project_audit_event(
        db,
        org_id=access.project.org_id,
        project_id=project_id,
        actor_user_id=actor["user_id"],
        event_type="project_domain_added",
        metadata=_domain_audit_metadata(domain, project_name=access.project.name),
    )
    await db.commit()
    await db.refresh(domain)
    return _domain_out(domain)


@router.patch("/{project_id}/domains/{domain_id}", response_model=DomainOut)
async def update_domain_crawl_policy(
    project_id: str,
    domain_id: str,
    body: DomainUpdate,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    access = await require_project_access(project_id, actor, db, minimum_role="editor")
    result = await db.execute(
        select(Domain)
        .join(Project, Domain.project_id == Project.id)
        .where(Domain.id == domain_id, Domain.project_id == project_id, Project.org_id == access.project.org_id)
    )
    domain = result.scalar_one_or_none()
    if not domain:
        raise HTTPException(404, "Domain not found")

    previous = _domain_crawl_policy_state(domain)
    requested = dict(previous)
    if "sitemap_url" in body.model_fields_set:
        sitemap_url = _normalized_sitemap_url(body.sitemap_url)
        _validate_domain_sitemap_url(sitemap_url, domain.url)
        requested["sitemap_url"] = sitemap_url
    if "crawl_delay_seconds" in body.model_fields_set:
        requested["crawl_delay_seconds"] = body.crawl_delay_seconds
    if body.crawl_robots_policy is not None:
        requested["crawl_robots_policy"] = body.crawl_robots_policy
    if body.crawl_max_concurrency is not None:
        requested["crawl_max_concurrency"] = body.crawl_max_concurrency
    if requested == previous:
        return _domain_out(domain)

    domain.sitemap_url = requested["sitemap_url"]
    domain.crawl_delay_seconds = requested["crawl_delay_seconds"]
    domain.crawl_robots_policy = requested["crawl_robots_policy"]
    domain.crawl_max_concurrency = requested["crawl_max_concurrency"]
    record_project_audit_event(
        db,
        org_id=access.project.org_id,
        project_id=project_id,
        actor_user_id=actor["user_id"],
        event_type="project_domain_updated",
        metadata=_domain_audit_metadata(
            domain,
            project_name=access.project.name,
            previous=previous,
            current=requested,
        ),
    )
    await db.commit()
    await db.refresh(domain)
    return _domain_out(domain)


@router.get("/{project_id}/domains", response_model=list[DomainOut])
async def list_domains(
    project_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    await require_project_access(project_id, actor, db, minimum_role="viewer")
    d_result = await db.execute(select(Domain).where(Domain.project_id == project_id))
    domains = d_result.scalars().all()
    return [_domain_out(d) for d in domains]
