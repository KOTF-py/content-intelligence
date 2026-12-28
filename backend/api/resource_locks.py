"""Shared PostgreSQL advisory locks for API-level resource creation."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def site_config_lock_key(resource_type: str, project_id: str, canonical_url: str) -> str:
    return f"site-config:{resource_type}:{project_id}:{canonical_url}"


async def acquire_site_config_lock(
    db: AsyncSession,
    *,
    resource_type: str,
    project_id: str,
    canonical_url: str,
) -> None:
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
        {"lock_key": site_config_lock_key(resource_type, project_id, canonical_url)},
    )
