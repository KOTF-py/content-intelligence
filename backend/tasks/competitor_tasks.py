"""Celery tasks for competitor analysis."""

import logging

from tasks.celery_app import celery_app, run_async_task

logger = logging.getLogger(__name__)


@celery_app.task(name="tasks.competitor_tasks.analyze_competitor_task")
def analyze_competitor_task(
    competitor_id: str,
    project_id: str,
    initiated_by_user_id: str | None = None,
):
    from agents.competitor_agent import analyze_competitor
    from storage.postgres import AsyncSessionLocal

    async def _run():
        async with AsyncSessionLocal() as db:
            return await analyze_competitor(
                competitor_id,
                project_id,
                db,
                initiated_by_user_id=initiated_by_user_id,
            )

    result = run_async_task(_run)
    logger.info("Competitor analysis complete: %s", result)
    return result
