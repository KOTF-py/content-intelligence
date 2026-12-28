"""Celery tasks for retention and knowledge-base maintenance."""

import logging

from tasks.celery_app import celery_app, run_async_task

logger = logging.getLogger(__name__)


@celery_app.task(name="tasks.retention_tasks.cleanup_expired_documents_task")
def cleanup_expired_documents_task(
    project_id: str,
    org_id: str,
    initiated_by_user_id: str | None = None,
    limit: int = 100,
):
    """Delete expired delete-after-review documents for one project."""
    from services.document_retention import cleanup_expired_documents
    from storage.postgres import AsyncSessionLocal

    async def _run():
        async with AsyncSessionLocal() as db:
            return await cleanup_expired_documents(
                db,
                org_id=org_id,
                project_id=project_id,
                actor_user_id=initiated_by_user_id,
                limit=limit,
                dry_run=False,
            )

    result = run_async_task(_run)
    logger.info(
        "Retention cleanup complete for project %s: %s deleted, %s failed",
        project_id,
        result.get("deleted", 0),
        result.get("failed", 0),
    )
    return result
