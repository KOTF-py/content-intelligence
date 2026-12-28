"""Shared strategy-run lifecycle helpers."""

from datetime import timedelta

from sqlalchemy import and_, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models.strategy import StrategyRun
from utils.time import utc_now

ACTIVE_STRATEGY_RUN_STATUSES = {"queued", "running"}


def strategy_generation_lock_key(project_id: str) -> str:
    return f"strategy-generate:{project_id}"


async def acquire_strategy_generation_lock(db: AsyncSession, project_id: str) -> None:
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
        {"lock_key": strategy_generation_lock_key(project_id)},
    )


async def mark_stale_strategy_runs(db: AsyncSession, project_id: str) -> int:
    minutes = max(settings.task_run_stale_after_minutes, 1)
    cutoff = utc_now() - timedelta(minutes=minutes)
    result = await db.execute(
        select(StrategyRun).where(
            StrategyRun.project_id == project_id,
            StrategyRun.status.in_(ACTIVE_STRATEGY_RUN_STATUSES),
            or_(
                StrategyRun.updated_at < cutoff,
                and_(
                    StrategyRun.updated_at.is_(None),
                    StrategyRun.queued_at < cutoff,
                ),
            ),
        )
    )
    stale_runs = result.scalars().all()
    if not stale_runs:
        return 0

    now = utc_now()
    for run in stale_runs:
        run.status = "failed"
        run.completed_at = run.completed_at or now
        run.updated_at = now
        run.error = (
            run.error
            or f"No strategy progress recorded for more than {minutes} minutes; marked failed for retry."
        )
    return len(stale_runs)


async def latest_active_strategy_run(
    db: AsyncSession,
    project_id: str,
    *,
    exclude_run_id: str | None = None,
) -> StrategyRun | None:
    query = select(StrategyRun).where(
        StrategyRun.project_id == project_id,
        StrategyRun.status.in_(ACTIVE_STRATEGY_RUN_STATUSES),
    )
    if exclude_run_id:
        query = query.where(StrategyRun.id != exclude_run_id)

    result = await db.execute(
        query.order_by(
            StrategyRun.updated_at.desc().nullslast(),
            StrategyRun.queued_at.desc().nullslast(),
        ).limit(1)
    )
    return result.scalar_one_or_none()
