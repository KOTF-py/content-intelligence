"""Celery tasks for content analysis."""

import logging

from tasks.celery_app import celery_app, run_async_task

logger = logging.getLogger(__name__)


@celery_app.task(name="tasks.analysis_tasks.analyze_project_coverage")
def analyze_project_coverage(project_id: str):
    from agents.coverage_scorer import score_project_coverage
    from storage.postgres import AsyncSessionLocal

    async def _run():
        async with AsyncSessionLocal() as db:
            return await score_project_coverage(project_id, db)

    result = run_async_task(_run)
    logger.info("Coverage analysis complete for project %s: %d topics scored", project_id, len(result))
    return {"topics_scored": len(result)}


@celery_app.task(name="tasks.analysis_tasks.generate_ontology_task")
def generate_ontology_task(project_id: str):
    from agents.analysis_agent import generate_ontology
    from storage.postgres import AsyncSessionLocal

    async def _run():
        async with AsyncSessionLocal() as db:
            return await generate_ontology(project_id, db)

    result = run_async_task(_run)
    logger.info("Ontology generation complete for project %s", project_id)
    return {"topics_created": len(result)}


@celery_app.task(name="tasks.analysis_tasks.generate_strategy_task")
def generate_strategy_task(
    project_id: str,
    strategy_run_id: str | None = None,
    initiated_by_user_id: str | None = None,
):
    from agents.orchestrator import generate_strategy
    from storage.postgres import AsyncSessionLocal

    async def _run():
        async with AsyncSessionLocal() as db:
            return await generate_strategy(
                project_id,
                db,
                strategy_run_id=strategy_run_id,
                initiated_by_user_id=initiated_by_user_id,
            )

    result = run_async_task(_run)
    logger.info("Strategy generation complete for project %s", project_id)
    return result
