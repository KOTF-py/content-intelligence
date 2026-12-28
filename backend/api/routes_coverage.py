"""Coverage analysis routes."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_current_actor
from api.project_access import require_project_access
from api.schemas import CoverageAnalyzeResponse, CoverageHeatmapResponse
from api.task_registry import queue_tracked_task, reject_duplicate_active_task
from billing.deps import record_accepted_task_usage, require_quota
from rate_limit import limiter
from storage.postgres import get_db
from tasks.analysis_tasks import analyze_project_coverage

router = APIRouter(prefix="/coverage", tags=["coverage"])


@router.post("/{project_id}/analyze", response_model=CoverageAnalyzeResponse)
@limiter.limit("5/minute")
async def analyze_coverage(
    request: Request,
    project_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
    _plan: dict = Depends(require_quota("api_calls_per_day")),
):
    """Run full coverage analysis on a project's topic ontology."""
    org_id = actor["org_id"]
    await require_project_access(project_id, actor, db, minimum_role="editor")
    await reject_duplicate_active_task(
        db,
        org_id=org_id,
        project_id=project_id,
        task_type="analyze_coverage",
        resource_type="project",
        resource_id=project_id,
        display_name="Coverage analysis",
    )

    task_run = await queue_tracked_task(
        db,
        analyze_project_coverage,
        org_id=org_id,
        project_id=project_id,
        initiated_by_user_id=actor["user_id"],
        task_type="analyze_coverage",
        source_route=f"POST /api/v1/coverage/{project_id}/analyze",
        args=[project_id],
        resource_type="project",
        resource_id=project_id,
    )
    await record_accepted_task_usage(db, task_run, org_id, "api_calls_per_day", project_id=project_id)
    return {"task_id": task_run.task_id, "topics_analyzed": 0, "results": []}


@router.get("/{project_id}/heatmap", response_model=CoverageHeatmapResponse)
async def coverage_heatmap(
    project_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Get coverage data formatted for heatmap visualization."""
    await require_project_access(project_id, actor, db, minimum_role="viewer")

    from models.ontology import TopicNode
    result = await db.execute(
        select(TopicNode).where(TopicNode.project_id == project_id).order_by(TopicNode.depth)
    )
    nodes = result.scalars().all()

    heatmap_data = []
    for node in nodes:
        heatmap_data.append({
            "id": node.id,
            "name": node.name,
            "depth": node.depth,
            "parent_id": node.parent_id,
            "coverage_score": node.coverage_score,
            "scored": bool((node.extra_data or {}).get("coverage_scored") or node.coverage_score or node.content_count),
            "content_count": node.content_count,
        })

    return {"data": heatmap_data, "total_topics": len(nodes)}
