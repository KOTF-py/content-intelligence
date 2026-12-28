"""Celery tasks for crawling."""

import logging

from tasks.celery_app import celery_app, run_async_task

logger = logging.getLogger(__name__)


@celery_app.task(name="tasks.crawl_tasks.crawl_domain_task")
def crawl_domain_task(
    domain_id: str,
    initiated_by_user_id: str | None = None,
    ingest_job_id: str | None = None,
):
    """Background crawl task — runs the async crawl agent in a sync Celery worker."""
    from agents.crawl_agent import crawl_domain
    from storage.postgres import AsyncSessionLocal

    async def _run():
        async with AsyncSessionLocal() as db:
            return await crawl_domain(
                domain_id,
                db,
                initiated_by_user_id=initiated_by_user_id,
                ingest_job_id=ingest_job_id,
            )

    result = run_async_task(_run)
    logger.info("Crawl complete for domain %s: %s", domain_id, result)
    return result
