"""Celery tasks for SEO enrichment."""

import logging

from tasks.celery_app import celery_app, run_async_task

logger = logging.getLogger(__name__)


@celery_app.task(name="tasks.seo_tasks.enrich_project_seo")
def enrich_project_seo(project_id: str):
    """Background SEO enrichment for all gaps in a project."""
    from agents.seo_agent import enrich_gaps_with_seo
    from storage.postgres import AsyncSessionLocal

    async def _run():
        async with AsyncSessionLocal() as db:
            return await enrich_gaps_with_seo(project_id, db)

    result = run_async_task(_run)
    logger.info("SEO enrichment complete for project %s: %s", project_id, result)
    return result
