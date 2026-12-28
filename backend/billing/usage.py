"""Usage tracking — atomic upsert per billing period."""

import uuid
from datetime import date

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from models.billing import UsageRecord


def _current_period(metric: str) -> str:
    """Daily period for api_calls_per_day, monthly for everything else."""
    now = date.today()
    if "per_day" in metric:
        return now.isoformat()
    return now.strftime("%Y-%m")


async def increment_usage(
    db: AsyncSession,
    org_id: str,
    metric: str,
    delta: int = 1,
    *,
    project_id: str | None = None,
):
    """Atomically increment a usage counter."""
    period = _current_period(metric)
    if project_id:
        await db.execute(
            text("""
                INSERT INTO usage_records (id, org_id, project_id, metric, period, count, updated_at)
                VALUES (:id, :org_id, :project_id, :metric, :period, :delta, NOW())
                ON CONFLICT (org_id, project_id, metric, period) WHERE project_id IS NOT NULL
                DO UPDATE SET count = usage_records.count + :delta, updated_at = NOW()
            """),
            {
                "id": str(uuid.uuid4()),
                "org_id": org_id,
                "project_id": project_id,
                "metric": metric,
                "period": period,
                "delta": delta,
            },
        )
        return

    await db.execute(
        text("""
            INSERT INTO usage_records (id, org_id, project_id, metric, period, count, updated_at)
            VALUES (:id, :org_id, NULL, :metric, :period, :delta, NOW())
            ON CONFLICT (org_id, metric, period) WHERE project_id IS NULL
            DO UPDATE SET count = usage_records.count + :delta, updated_at = NOW()
        """),
        {
            "id": str(uuid.uuid4()),
            "org_id": org_id,
            "metric": metric,
            "period": period,
            "delta": delta,
        },
    )


async def get_current_usage(
    db: AsyncSession,
    org_id: str,
    metric: str,
    *,
    project_id: str | None = None,
) -> int:
    """Get current usage count for a metric in the current period."""
    period = _current_period(metric)
    if project_id:
        result = await db.execute(
            select(UsageRecord.count).where(
                UsageRecord.org_id == org_id,
                UsageRecord.project_id == project_id,
                UsageRecord.metric == metric,
                UsageRecord.period == period,
            )
        )
        row = result.scalar_one_or_none()
        return row or 0

    result = await db.execute(
        select(func.coalesce(func.sum(UsageRecord.count), 0)).where(
            UsageRecord.org_id == org_id,
            UsageRecord.project_id.is_(None),
            UsageRecord.metric == metric,
            UsageRecord.period == period,
        )
    )
    row = result.scalar()
    return row or 0
