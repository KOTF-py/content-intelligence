"""Background task status polling."""


from celery.result import AsyncResult
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_current_actor
from api.project_access import require_project_access, role_allows
from api.schemas import TaskReconcileResponse, TaskRunListResponse, TaskRunOut
from api.task_registry import queue_tracked_task, reconcile_stale_task_runs
from billing.deps import record_accepted_task_usage
from config import settings
from models.strategy import StrategyRun
from models.task_run import TaskRun
from services.strategy_runs import (
    acquire_strategy_generation_lock,
    latest_active_strategy_run,
    mark_stale_strategy_runs,
)
from storage.postgres import get_db
from tasks.analysis_tasks import (
    analyze_project_coverage,
    generate_ontology_task,
    generate_strategy_task,
)
from tasks.celery_app import _json_safe_task_value, celery_app
from tasks.competitor_tasks import analyze_competitor_task
from tasks.retention_tasks import cleanup_expired_documents_task
from tasks.seo_tasks import enrich_project_seo
from utils.time import utc_now

router = APIRouter(prefix="/tasks", tags=["tasks"])

RETRYABLE_STATES = {"FAILURE", "REVOKED"}
TERMINAL_STATES = {"SUCCESS", "FAILURE", "REVOKED"}
RETRYABLE_TASKS = {
    "analyze_coverage": analyze_project_coverage,
    "generate_ontology": generate_ontology_task,
    "enrich_seo": enrich_project_seo,
    "analyze_competitor": analyze_competitor_task,
    "generate_strategy": generate_strategy_task,
    "retention_cleanup": cleanup_expired_documents_task,
}


def _require_org_role(actor: dict, minimum_role: str) -> None:
    if not role_allows(actor.get("role"), minimum_role):
        raise HTTPException(403, f"{minimum_role} role required")


async def _require_task_access(
    task_run: TaskRun,
    actor: dict,
    db: AsyncSession,
    *,
    minimum_role: str,
) -> None:
    if task_run.project_id:
        await require_project_access(task_run.project_id, actor, db, minimum_role=minimum_role)
        return
    _require_org_role(actor, minimum_role)


def _persisted_task_result(task_run: TaskRun) -> object:
    metadata = task_run.task_metadata or {}
    if not isinstance(metadata, dict):
        return None
    return metadata.get("last_result")


def _task_run_payload(
    task_run: TaskRun,
    result: object = None,
    status: str | None = None,
    *,
    include_persisted_result: bool = False,
) -> dict:
    response_result = result
    if response_result is None and include_persisted_result:
        response_result = _persisted_task_result(task_run)
    return {
        "task_id": task_run.task_id,
        "status": status or task_run.status,
        "result": response_result,
        "task_type": task_run.task_type,
        "project_id": task_run.project_id,
        "resource_type": task_run.resource_type,
        "resource_id": task_run.resource_id,
        "initiated_by_user_id": task_run.initiated_by_user_id,
        "queued_at": task_run.queued_at.isoformat() if task_run.queued_at else None,
        "updated_at": task_run.updated_at.isoformat() if task_run.updated_at else None,
        "completed_at": task_run.completed_at.isoformat() if task_run.completed_at else None,
        "error": task_run.error,
    }


def _effective_poll_status(durable_status: str, celery_status: str) -> str:
    """Prefer durable terminal state over stale non-terminal broker metadata."""
    if durable_status in TERMINAL_STATES and celery_status not in TERMINAL_STATES:
        return durable_status
    if celery_status == "PENDING" and durable_status != "PENDING":
        return durable_status
    return celery_status


def _retry_dispatch_args(task_run: TaskRun, actor_user_id: str) -> tuple[list, dict]:
    metadata = task_run.task_metadata or {}
    args = metadata.get("dispatch_args")
    kwargs = metadata.get("dispatch_kwargs")
    safe_kwargs = kwargs if isinstance(kwargs, dict) else {}

    if task_run.task_type in {"analyze_coverage", "generate_ontology", "enrich_seo"} and task_run.project_id:
        return [task_run.project_id], safe_kwargs
    if task_run.task_type == "analyze_competitor" and task_run.resource_id and task_run.project_id:
        return [task_run.resource_id, task_run.project_id, actor_user_id], safe_kwargs
    if task_run.task_type == "generate_strategy" and task_run.resource_id and task_run.project_id:
        return [task_run.project_id, task_run.resource_id, actor_user_id], safe_kwargs
    if task_run.task_type == "retention_cleanup" and task_run.project_id:
        limit = metadata.get("limit")
        if (
            (not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 1000)
            and isinstance(args, list)
            and len(args) >= 4
        ):
            limit = args[3]
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 1000:
            limit = 100
        return [task_run.project_id, task_run.org_id, actor_user_id, limit], safe_kwargs

    if isinstance(args, list):
        return args, safe_kwargs

    raise HTTPException(400, "Task does not have enough metadata to retry")


async def _reserve_strategy_retry_run(
    db: AsyncSession,
    *,
    task_run: TaskRun,
    actor_user_id: str,
) -> StrategyRun | None:
    if task_run.task_type != "generate_strategy" or not task_run.project_id or not task_run.resource_id:
        return None

    await acquire_strategy_generation_lock(db, task_run.project_id)
    await mark_stale_strategy_runs(db, task_run.project_id)
    active_run = await latest_active_strategy_run(
        db,
        task_run.project_id,
        exclude_run_id=task_run.resource_id,
    )
    if active_run:
        raise HTTPException(
            409,
            f"Strategy generation already {active_run.status} for run {active_run.id}",
        )

    strategy_result = await db.execute(
        select(StrategyRun).where(
            StrategyRun.id == task_run.resource_id,
            StrategyRun.project_id == task_run.project_id,
        )
    )
    strategy_run = strategy_result.scalar_one_or_none()
    if not strategy_run:
        strategy_run = StrategyRun(
            id=task_run.resource_id,
            project_id=task_run.project_id,
            status="queued",
            initiated_by_user_id=actor_user_id,
        )
        db.add(strategy_run)
    else:
        if strategy_run.status in {"queued", "running"}:
            raise HTTPException(
                409,
                f"Strategy generation already {strategy_run.status} for run {strategy_run.id}",
            )

        strategy_run.status = "queued"
        strategy_run.error = None
        strategy_run.completed_at = None
        strategy_run.updated_at = utc_now()
    await db.commit()
    return strategy_run


@router.get("", response_model=TaskRunListResponse)
async def list_task_runs(
    project_id: str | None = None,
    status: str | None = None,
    task_type: str | None = None,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """List durable background task runs for the current organization."""
    org_id = actor["org_id"]
    if project_id:
        await require_project_access(project_id, actor, db, minimum_role="viewer")
    else:
        _require_org_role(actor, "admin")

    await reconcile_stale_task_runs(db, org_id=org_id, project_id=project_id)

    filters = [TaskRun.org_id == org_id]
    if project_id:
        filters.append(TaskRun.project_id == project_id)
    if status:
        filters.append(TaskRun.status == status)
    if task_type:
        filters.append(TaskRun.task_type == task_type)

    total_result = await db.execute(
        select(func.count()).select_from(TaskRun).where(*filters)
    )
    total = int(total_result.scalar() or 0)

    result = await db.execute(
        select(TaskRun)
        .where(*filters)
        .order_by(TaskRun.queued_at.desc().nullslast())
        .offset(skip)
        .limit(limit)
    )
    task_runs = result.scalars().all()
    return {
        "tasks": [
            _task_run_payload(task_run, include_persisted_result=True)
            for task_run in task_runs
        ],
        "total": total,
    }


@router.post("/reconcile-stale", response_model=TaskReconcileResponse)
async def reconcile_stale_tasks(
    project_id: str | None = None,
    include_pending: bool = False,
    limit: int = Query(default=100, ge=1, le=500),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Mark abandoned task registry rows as retryable after heartbeat expiry."""
    if project_id:
        await require_project_access(project_id, actor, db, minimum_role="admin")
    else:
        _require_org_role(actor, "admin")

    result = await reconcile_stale_task_runs(
        db,
        org_id=actor["org_id"],
        project_id=project_id,
        include_pending=include_pending,
        limit=limit,
    )
    return {
        **result,
        "status": "ok",
        "stale_after_minutes": settings.task_run_stale_after_minutes,
        "include_pending": include_pending,
    }


@router.get("/{task_id}", response_model=TaskRunOut)
async def get_task_status(
    task_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Poll background task status."""
    org_id = actor["org_id"]
    task_result = await db.execute(
        select(TaskRun).where(TaskRun.task_id == task_id, TaskRun.org_id == org_id)
    )
    task_run = task_result.scalar_one_or_none()
    if not task_run:
        raise HTTPException(404, "Task not found")
    await _require_task_access(task_run, actor, db, minimum_role="viewer")
    await reconcile_stale_task_runs(db, org_id=org_id, task_id=task_id, limit=1)

    result = AsyncResult(task_id, app=celery_app)
    status = _effective_poll_status(task_run.status, result.status)
    response = _task_run_payload(
        task_run,
        result=_persisted_task_result(task_run) if task_run.status == "SUCCESS" else None,
        status=status,
    )
    if result.ready():
        completed_at = utc_now()
        if result.successful():
            safe_result = _json_safe_task_value(result.result)
            response["status"] = "SUCCESS"
            response["result"] = safe_result
            task_run.status = "SUCCESS"
            metadata = dict(task_run.task_metadata or {})
            metadata["last_result"] = safe_result
            metadata["last_result_recorded_at"] = completed_at.isoformat()
            task_run.task_metadata = metadata
        else:
            response["status"] = result.status or "FAILURE"
            response["result"] = str(result.result)
            task_run.status = response["status"]
            task_run.error = str(result.result)[:4000]
        task_run.completed_at = task_run.completed_at or completed_at
        task_run.updated_at = completed_at
        response["updated_at"] = task_run.updated_at.isoformat() if task_run.updated_at else None
        response["completed_at"] = task_run.completed_at.isoformat() if task_run.completed_at else None
        response["error"] = task_run.error
        await db.commit()
    return response


@router.post("/{task_id}/retry", response_model=TaskRunOut)
async def retry_task_run(
    task_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Retry a failed or revoked tracked background task."""
    org_id = actor["org_id"]
    result = await db.execute(select(TaskRun).where(TaskRun.task_id == task_id, TaskRun.org_id == org_id))
    task_run = result.scalar_one_or_none()
    if not task_run:
        raise HTTPException(404, "Task not found")
    await _require_task_access(task_run, actor, db, minimum_role="editor")

    await reconcile_stale_task_runs(db, org_id=org_id, task_id=task_id, limit=1)
    result = await db.execute(select(TaskRun).where(TaskRun.task_id == task_id, TaskRun.org_id == org_id))
    task_run = result.scalar_one_or_none()
    if not task_run:
        raise HTTPException(404, "Task not found")

    if task_run.task_type == "crawl_domain":
        raise HTTPException(400, "Use the crawl-run retry endpoint for crawl tasks")
    if task_run.task_type not in RETRYABLE_TASKS:
        raise HTTPException(400, "Task type cannot be retried")
    if task_run.status not in RETRYABLE_STATES:
        raise HTTPException(409, f"Only failed or revoked tasks can be retried; current status is {task_run.status}")

    args, kwargs = _retry_dispatch_args(task_run, actor["user_id"])
    strategy_run = await _reserve_strategy_retry_run(
        db,
        task_run=task_run,
        actor_user_id=actor["user_id"],
    )

    try:
        retried = await queue_tracked_task(
            db,
            RETRYABLE_TASKS[task_run.task_type],
            org_id=org_id,
            project_id=task_run.project_id,
            initiated_by_user_id=actor["user_id"],
            task_type=task_run.task_type,
            source_route=f"POST /api/v1/tasks/{task_id}/retry",
            args=args,
            kwargs=kwargs,
            resource_type=task_run.resource_type,
            resource_id=task_run.resource_id,
            metadata={
                "retry_of_task_id": task_run.task_id,
                "retry_of_task_run_id": task_run.id,
            },
        )
    except HTTPException:
        if strategy_run:
            failed_at = utc_now()
            strategy_run.status = "failed"
            strategy_run.completed_at = failed_at
            strategy_run.updated_at = failed_at
            strategy_run.error = "Failed to queue strategy retry task"
            await db.commit()
        raise

    if strategy_run:
        strategy_run.task_id = retried.task_id
        await db.commit()

    await record_accepted_task_usage(
        db,
        retried,
        org_id,
        "api_calls_per_day",
        project_id=task_run.project_id,
    )
    return _task_run_payload(retried)
