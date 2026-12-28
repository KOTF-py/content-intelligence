"""Celery application setup."""

import asyncio
import logging
from contextlib import suppress
from datetime import date, datetime
from typing import Any

from celery import Celery, current_task
from celery.signals import task_postrun, task_prerun

from config import settings
from utils.logging_config import configure_logging
from utils.time import utc_now

configure_logging(debug=settings.debug, log_format=settings.log_format, log_level=settings.log_level)
logger = logging.getLogger(__name__)

_MAX_RESULT_STRING = 4000
_MAX_RESULT_ITEMS = 100
_TERMINAL_TASK_RUN_STATES = {"SUCCESS", "FAILURE", "REVOKED"}
_MAX_IGNORED_STATUS_UPDATES = 20

celery_app = Celery(
    "csip",
    broker=settings.redis_url,
    backend=settings.redis_url,
)


def _json_safe_task_value(value: Any, *, depth: int = 0) -> Any:
    """Return a bounded JSON-compatible value for durable task metadata."""
    if depth > 6:
        return str(value)[:_MAX_RESULT_STRING]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:_MAX_RESULT_STRING]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        items = list(value.items())
        result = {
            str(key): _json_safe_task_value(item, depth=depth + 1)
            for key, item in items[:_MAX_RESULT_ITEMS]
        }
        if len(items) > _MAX_RESULT_ITEMS:
            result["_truncated_items"] = len(items) - _MAX_RESULT_ITEMS
        return result
    if isinstance(value, (list, tuple, set)):
        items = list(value)
        result = [_json_safe_task_value(item, depth=depth + 1) for item in items[:_MAX_RESULT_ITEMS]]
        if len(items) > _MAX_RESULT_ITEMS:
            result.append({"_truncated_items": len(items) - _MAX_RESULT_ITEMS})
        return result
    return str(value)[:_MAX_RESULT_STRING]


async def _update_task_run_async(
    task_id: str | None,
    status: str,
    error: str | None = None,
    result_payload: Any = None,
) -> None:
    if not task_id:
        return

    from sqlalchemy import select

    from models.task_run import TaskRun
    from storage.postgres import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        result = await db.execute(select(TaskRun).where(TaskRun.task_id == task_id))
        task_run = result.scalar_one_or_none()
        if not task_run:
            return
        current_status = task_run.status
        updated_at = utc_now()
        if current_status in _TERMINAL_TASK_RUN_STATES and status != current_status:
            metadata = dict(task_run.task_metadata or {})
            ignored_update = {
                "ignored_status": status,
                "existing_status": current_status,
                "recorded_at": updated_at.isoformat(),
            }
            if error:
                ignored_update["error"] = error[:4000]
            ignored_updates = metadata.get("ignored_celery_status_updates")
            if not isinstance(ignored_updates, list):
                ignored_updates = []
            ignored_updates.append(ignored_update)
            metadata["ignored_celery_status_updates"] = ignored_updates[-_MAX_IGNORED_STATUS_UPDATES:]
            metadata["last_ignored_celery_status_update"] = ignored_update
            task_run.task_metadata = metadata
            task_run.updated_at = updated_at
            await db.commit()
            return
        task_run.status = status
        task_run.updated_at = updated_at
        if error:
            task_run.error = error[:4000]
        if status in _TERMINAL_TASK_RUN_STATES:
            task_run.completed_at = updated_at
        if status == "SUCCESS":
            metadata = dict(task_run.task_metadata or {})
            metadata["last_result"] = _json_safe_task_value(result_payload)
            metadata["last_result_recorded_at"] = (
                task_run.completed_at.isoformat() if task_run.completed_at else updated_at.isoformat()
            )
            task_run.task_metadata = metadata
        await db.commit()


def _update_task_run(
    task_id: str | None,
    status: str,
    error: str | None = None,
    result_payload: Any = None,
) -> None:
    async def _run():
        from storage.postgres import engine

        try:
            await _update_task_run_async(task_id, status, error, result_payload)
        finally:
            await engine.dispose()

    try:
        asyncio.run(_run())
    except Exception:
        logger.exception("Failed to update task_runs status for Celery task %s", task_id)


@task_prerun.connect
def _mark_task_started(task_id=None, **_kwargs):
    _update_task_run(task_id, "STARTED")


@task_postrun.connect
def _mark_task_finished(task_id=None, state=None, retval=None, **_kwargs):
    final_state = state or "SUCCESS"
    error = None
    if final_state == "FAILURE" and retval:
        error = str(retval)
    _update_task_run(task_id, final_state, error=error, result_payload=retval if final_state == "SUCCESS" else None)


async def _task_run_heartbeat(task_id: str):
    interval = max(settings.task_run_heartbeat_seconds, 1)
    while True:
        await asyncio.sleep(interval)
        try:
            await _update_task_run_async(task_id, "STARTED")
        except Exception:
            logger.exception("Failed to write task heartbeat for Celery task %s", task_id)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_default_delivery_mode="persistent",
    timezone="UTC",
    task_acks_late=True,
    task_acks_on_failure_or_timeout=True,
    task_reject_on_worker_lost=True,
    task_track_started=True,
    worker_prefetch_multiplier=1,
    worker_cancel_long_running_tasks_on_connection_loss=True,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": settings.celery_visibility_timeout_seconds},
    result_backend_transport_options={"visibility_timeout": settings.celery_visibility_timeout_seconds},
    task_routes={
        "tasks.crawl_tasks.*": {"queue": "crawl"},
        "tasks.seo_tasks.*": {"queue": "seo"},
        "tasks.analysis_tasks.*": {"queue": "analysis"},
        "tasks.competitor_tasks.*": {"queue": "default"},
        "tasks.retention_tasks.*": {"queue": "default"},
    },
)

def run_async_task(coro_factory):
    """Run an async coroutine inside a Celery task and dispose the SQLAlchemy
    engine afterwards.

    Each Celery task creates a fresh event loop via ``asyncio.run``. The
    module-level ``engine`` in ``storage.postgres`` would otherwise hold
    asyncpg connections bound to the previous (now-closed) loop, causing
    subsequent tasks to fail with ``RuntimeError: Event loop is closed`` /
    ``'NoneType' object has no attribute 'send'``. Disposing the engine in
    the same loop forces a fresh connection pool on the next task.
    """
    async def _wrapped():
        from storage.postgres import engine
        task_id = getattr(getattr(current_task, "request", None), "id", None)
        heartbeat = None
        if task_id:
            heartbeat = asyncio.create_task(_task_run_heartbeat(task_id))
        try:
            return await coro_factory()
        finally:
            if heartbeat:
                heartbeat.cancel()
                with suppress(asyncio.CancelledError):
                    await heartbeat
            await engine.dispose()

    return asyncio.run(_wrapped())


# Celery's autodiscover_tasks looks for ``tasks/tasks.py`` inside named
# packages (it doesn't enumerate arbitrary module names). Our task modules
# are ``tasks/{crawl,seo,analysis,competitor}_tasks.py``, so we import them
# explicitly to register all @celery_app.task functions with the app at
# worker startup.
from tasks import (  # noqa: F401
    analysis_tasks,
    competitor_tasks,
    crawl_tasks,
    retention_tasks,
    seo_tasks,
)
