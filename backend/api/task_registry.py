"""Helpers for durable, tenant-scoped background task registration."""

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models.task_run import TaskRun
from utils.time import utc_now

ACTIVE_TASK_RUN_STATES = {"STARTED", "RETRY"}
PENDING_TASK_RUN_STATE = "PENDING"
ACTIVE_OR_PENDING_TASK_RUN_STATES = ACTIVE_TASK_RUN_STATES | {PENDING_TASK_RUN_STATE}
STALE_TASK_RUN_STATUS = "REVOKED"
DISPATCH_STATE_REGISTRY_CREATED = "registry_created"
DISPATCH_STATE_ATTEMPTING = "broker_dispatch_attempting"
DISPATCH_STATE_DISPATCHED = "broker_dispatched"
DISPATCH_STATE_FAILED = "broker_dispatch_failed"


def _metadata_dict(task_run: TaskRun) -> dict[str, Any]:
    return dict(task_run.task_metadata or {})


def _pending_dispatch_attempted(metadata: dict[str, Any]) -> bool:
    attempted_at = metadata.get("dispatch_attempted_at")
    dispatched_at = metadata.get("broker_dispatched_at")
    return bool(attempted_at or dispatched_at)


def _pending_broker_dispatched(metadata: dict[str, Any]) -> bool:
    return bool(
        metadata.get("broker_dispatched_at")
        or metadata.get("dispatch_state") == DISPATCH_STATE_DISPATCHED
    )


def _stale_reconcile_reason(
    *,
    task_run: TaskRun,
    metadata: dict[str, Any],
    minutes: int,
    include_pending: bool,
) -> str:
    if task_run.status == PENDING_TASK_RUN_STATE:
        if _pending_broker_dispatched(metadata):
            return (
                f"Pending task was explicitly marked stale after broker queue loss "
                f"or dispatch uncertainty for more than {minutes} minutes."
            )
        if _pending_dispatch_attempted(metadata):
            return (
                f"Task dispatch was marked attempting, but no broker-dispatched marker "
                f"was recorded for more than {minutes} minutes; marked stale for retry."
            )
        if include_pending:
            return (
                f"Pending task was explicitly marked stale after broker queue loss "
                f"or dispatch uncertainty for more than {minutes} minutes."
            )
        return (
            f"Task dispatch was never attempted for more than {minutes} minutes; "
            "marked stale for retry."
        )
    return f"No task heartbeat recorded for more than {minutes} minutes; marked stale for retry."


async def queue_tracked_task(
    db: AsyncSession,
    celery_task: Any,
    *,
    org_id: str,
    project_id: str | None,
    initiated_by_user_id: str,
    task_type: str,
    source_route: str,
    args: Sequence[Any] = (),
    kwargs: dict[str, Any] | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> TaskRun:
    """Create a task registry row, then dispatch Celery with that task id."""
    task_id = str(uuid.uuid4())
    created_at = utc_now()
    task_metadata = {
        **(metadata or {}),
        "dispatch_args": list(args),
        "dispatch_kwargs": kwargs or {},
        "dispatch_state": DISPATCH_STATE_REGISTRY_CREATED,
        "registry_created_at": created_at.isoformat(),
    }
    task_run = TaskRun(
        id=str(uuid.uuid4()),
        task_id=task_id,
        org_id=org_id,
        project_id=project_id,
        task_type=task_type,
        source_route=source_route,
        celery_name=getattr(celery_task, "name", None),
        resource_type=resource_type,
        resource_id=resource_id,
        initiated_by_user_id=initiated_by_user_id,
        task_metadata=task_metadata,
        status="PENDING",
        queued_at=created_at,
        updated_at=created_at,
    )
    db.add(task_run)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            409,
            "A background task is already queued or running for this resource",
        ) from exc

    attempted_at = utc_now()
    task_run.task_metadata = {
        **_metadata_dict(task_run),
        "dispatch_state": DISPATCH_STATE_ATTEMPTING,
        "dispatch_attempted_at": attempted_at.isoformat(),
    }
    task_run.updated_at = attempted_at
    await db.commit()

    try:
        celery_task.apply_async(args=list(args), kwargs=kwargs or {}, task_id=task_id)
    except Exception as exc:
        failed_at = utc_now()
        task_run.status = "FAILURE"
        task_run.error = f"Failed to queue task: {type(exc).__name__}"
        task_run.completed_at = failed_at
        task_run.updated_at = failed_at
        task_run.task_metadata = {
            **_metadata_dict(task_run),
            "dispatch_state": DISPATCH_STATE_FAILED,
            "broker_dispatch_failed_at": failed_at.isoformat(),
            "broker_dispatch_error": type(exc).__name__,
        }
        await db.commit()
        raise HTTPException(503, "Failed to queue background task") from exc

    dispatched_at = utc_now()
    task_run.task_metadata = {
        **_metadata_dict(task_run),
        "dispatch_state": DISPATCH_STATE_DISPATCHED,
        "broker_dispatched_at": dispatched_at.isoformat(),
    }
    task_run.updated_at = dispatched_at
    await db.commit()
    return task_run


async def latest_active_task_run(
    db: AsyncSession,
    *,
    org_id: str,
    task_type: str,
    project_id: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
) -> TaskRun | None:
    """Return the latest queued/running task for one logical resource."""
    query = select(TaskRun).where(
        TaskRun.org_id == org_id,
        TaskRun.task_type == task_type,
        TaskRun.status.in_(ACTIVE_OR_PENDING_TASK_RUN_STATES),
    )
    if project_id is not None:
        query = query.where(TaskRun.project_id == project_id)
    if resource_type is not None:
        query = query.where(TaskRun.resource_type == resource_type)
    if resource_id is not None:
        query = query.where(TaskRun.resource_id == resource_id)

    result = await db.execute(
        query.order_by(
            TaskRun.updated_at.desc().nullslast(),
            TaskRun.queued_at.desc().nullslast(),
        ).limit(1)
    )
    return result.scalar_one_or_none()


async def reject_duplicate_active_task(
    db: AsyncSession,
    *,
    org_id: str,
    task_type: str,
    project_id: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    display_name: str | None = None,
    reconcile_stale: bool = True,
) -> None:
    """Fail fast when the same expensive workflow is already active."""
    if reconcile_stale:
        await reconcile_stale_task_runs(
            db,
            org_id=org_id,
            project_id=project_id,
            task_type=task_type,
            resource_type=resource_type,
            resource_id=resource_id,
        )

    active_task = await latest_active_task_run(
        db,
        org_id=org_id,
        task_type=task_type,
        project_id=project_id,
        resource_type=resource_type,
        resource_id=resource_id,
    )
    if active_task:
        name = display_name or task_type.replace("_", " ")
        status = (active_task.status or "active").lower()
        raise HTTPException(
            409,
            f"{name} is already {status} for task {active_task.task_id}",
        )


async def reconcile_stale_task_runs(
    db: AsyncSession,
    *,
    org_id: str | None = None,
    project_id: str | None = None,
    task_id: str | None = None,
    task_type: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    now: datetime | None = None,
    stale_after_minutes: int | None = None,
    limit: int = 100,
    include_pending: bool = False,
) -> dict[str, Any]:
    """Mark abandoned active task rows retryable after their heartbeat expires."""
    effective_now = now or utc_now()
    minutes = max(stale_after_minutes or settings.task_run_stale_after_minutes, 1)
    cutoff = effective_now - timedelta(minutes=minutes)
    stale_updated_at = or_(TaskRun.updated_at.is_(None), TaskRun.updated_at < cutoff)
    active_filter = and_(
        TaskRun.status.in_(ACTIVE_TASK_RUN_STATES),
        stale_updated_at,
    )
    pending_filter = and_(
        TaskRun.status == PENDING_TASK_RUN_STATE,
        stale_updated_at,
    )
    if include_pending:
        candidate_filter = or_(active_filter, pending_filter)
    else:
        candidate_filter = or_(
            active_filter,
            and_(
                pending_filter,
                or_(
                    TaskRun.task_metadata.is_(None),
                    and_(
                        TaskRun.task_metadata["broker_dispatched_at"].as_string().is_(None),
                        or_(
                            TaskRun.task_metadata["dispatch_state"].as_string().is_(None),
                            TaskRun.task_metadata["dispatch_state"].as_string() != DISPATCH_STATE_DISPATCHED,
                        ),
                    ),
                ),
            ),
        )

    query = select(TaskRun).where(candidate_filter)
    if org_id:
        query = query.where(TaskRun.org_id == org_id)
    if project_id:
        query = query.where(TaskRun.project_id == project_id)
    if task_id:
        query = query.where(TaskRun.task_id == task_id)
    if task_type:
        query = query.where(TaskRun.task_type == task_type)
    if resource_type:
        query = query.where(TaskRun.resource_type == resource_type)
    if resource_id:
        query = query.where(TaskRun.resource_id == resource_id)

    result = await db.execute(
        query.order_by(TaskRun.updated_at.asc().nullsfirst()).limit(min(max(limit, 1), 500))
    )
    stale_tasks = list(result.scalars().all())
    if not stale_tasks:
        return {"reconciled": 0, "task_ids": []}

    stale_task_ids: list[str] = []
    stale_strategy_run_ids: list[str] = []
    stale_strategy_run_reasons: dict[str, str] = {}
    stale_crawl_ingest_ids: list[str] = []
    stale_crawl_reasons: dict[str, str] = {}

    for task_run in stale_tasks:
        metadata = _metadata_dict(task_run)
        if (
            task_run.status == PENDING_TASK_RUN_STATE
            and _pending_broker_dispatched(metadata)
            and not include_pending
        ):
            continue
        reason = _stale_reconcile_reason(
            task_run=task_run,
            metadata=metadata,
            minutes=minutes,
            include_pending=include_pending,
        )
        stale_task_ids.append(task_run.task_id)
        task_run.status = STALE_TASK_RUN_STATUS
        task_run.error = task_run.error or reason
        task_run.completed_at = task_run.completed_at or effective_now
        task_run.updated_at = effective_now
        metadata["stale_reconciled_at"] = effective_now.isoformat()
        metadata["stale_reconcile_reason"] = reason
        task_run.task_metadata = metadata

        if task_run.task_type == "generate_strategy" and task_run.resource_id:
            stale_strategy_run_ids.append(task_run.resource_id)
            stale_strategy_run_reasons[task_run.resource_id] = reason
        if task_run.task_type == "crawl_domain":
            ingest_job_id = metadata.get("ingest_job_id")
            if isinstance(ingest_job_id, str) and ingest_job_id:
                stale_crawl_ingest_ids.append(ingest_job_id)
                stale_crawl_reasons[ingest_job_id] = reason

    if not stale_task_ids:
        return {"reconciled": 0, "task_ids": []}

    if stale_strategy_run_ids:
        from models.strategy import StrategyRun

        strategy_result = await db.execute(
            select(StrategyRun).where(
                StrategyRun.id.in_(stale_strategy_run_ids),
                StrategyRun.status.in_(("queued", "running")),
            )
        )
        for strategy_run in strategy_result.scalars().all():
            strategy_run.status = "failed"
            strategy_run.error = strategy_run.error or stale_strategy_run_reasons.get(
                strategy_run.id,
                f"No task heartbeat recorded for more than {minutes} minutes; marked stale for retry.",
            )
            strategy_run.completed_at = strategy_run.completed_at or effective_now
            strategy_run.updated_at = effective_now

    if stale_crawl_ingest_ids:
        from models.domain import CrawlRun, CrawlRunUrl, Domain

        crawl_result = await db.execute(
            select(CrawlRun).where(
                CrawlRun.ingest_job_id.in_(stale_crawl_ingest_ids),
                CrawlRun.status.in_(("queued", "running")),
            )
        )
        stale_crawl_runs = list(crawl_result.scalars().all())
        for crawl_run in stale_crawl_runs:
            crawl_run.status = "stale"
            crawl_run.stale_at = effective_now
            crawl_run.completed_at = crawl_run.completed_at or effective_now
            crawl_run.updated_at = effective_now
            crawl_run.last_error = crawl_run.last_error or stale_crawl_reasons.get(
                crawl_run.ingest_job_id,
                f"No task heartbeat recorded for more than {minutes} minutes; marked stale for retry.",
            )

        if stale_crawl_runs:
            url_result = await db.execute(
                select(CrawlRunUrl).where(
                    CrawlRunUrl.crawl_run_id.in_([run.id for run in stale_crawl_runs]),
                    CrawlRunUrl.status == "running",
                )
            )
            for url_record in url_result.scalars().all():
                url_record.status = "failed"
                url_record.completed_at = effective_now
                url_record.updated_at = effective_now
                url_record.last_error = url_record.last_error or "Parent task run was marked stale."

            domain_ids = {run.domain_id for run in stale_crawl_runs}
            if domain_ids:
                domain_result = await db.execute(select(Domain).where(Domain.id.in_(domain_ids)))
                for domain in domain_result.scalars().all():
                    if domain.crawl_status == "crawling":
                        domain.crawl_status = "failed"

    await db.commit()
    return {"reconciled": len(stale_task_ids), "task_ids": stale_task_ids}
