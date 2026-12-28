"""Project-scoped access checks backed by the project member roster."""

from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import ROLE_ORDER, normalize_role
from models.domain import Project, ProjectMember


@dataclass
class ProjectAccess:
    project: Project
    role: str
    member: ProjectMember | None
    roster_enforced: bool


def role_allows(role: str, minimum_role: str) -> bool:
    return ROLE_ORDER[normalize_role(role)] >= ROLE_ORDER[normalize_role(minimum_role)]


async def ensure_project_access(
    project: Project,
    actor: dict,
    db: AsyncSession,
    *,
    minimum_role: str = "viewer",
) -> ProjectAccess:
    """Authorize actor against a project.

    If a project has no member rows, CSIP keeps the legacy org-level role model.
    Once a roster exists, non-admin users must be listed in `project_members` and
    their project role must satisfy the requested role.
    """
    org_id = actor["org_id"]
    if project.org_id != org_id:
        raise HTTPException(404, "Project not found")

    org_role = normalize_role(actor.get("role"), "viewer")
    if role_allows(org_role, "admin"):
        return ProjectAccess(project=project, role=org_role, member=None, roster_enforced=False)

    count_result = await db.execute(
        select(func.count(ProjectMember.id)).where(ProjectMember.project_id == project.id)
    )
    member_count = int(count_result.scalar() or 0)
    if member_count == 0:
        if role_allows(org_role, minimum_role):
            return ProjectAccess(project=project, role=org_role, member=None, roster_enforced=False)
        raise HTTPException(403, f"{minimum_role} project role required")

    member_result = await db.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project.id,
            ProjectMember.org_id == org_id,
            ProjectMember.user_id == actor["user_id"],
        )
    )
    member = member_result.scalar_one_or_none()
    if not member:
        raise HTTPException(403, "Project membership required")

    project_role = normalize_role(member.role, "viewer")
    if not role_allows(project_role, minimum_role):
        raise HTTPException(403, f"{minimum_role} project role required")

    actor["project_role"] = project_role
    actor["project_member_id"] = member.id
    return ProjectAccess(project=project, role=project_role, member=member, roster_enforced=True)


async def require_project_access(
    project_id: str,
    actor: dict,
    db: AsyncSession,
    *,
    minimum_role: str = "viewer",
) -> ProjectAccess:
    result = await db.execute(
        select(Project).where(Project.id == project_id, Project.org_id == actor["org_id"])
    )
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(404, "Project not found")
    return await ensure_project_access(project, actor, db, minimum_role=minimum_role)
