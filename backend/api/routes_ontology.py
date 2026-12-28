"""Ontology routes — CRUD for topic trees and ontology generation."""


from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_current_actor, require_generation_provider
from api.project_access import require_project_access
from api.schemas import OntologyGenerateResponse, OntologyTreeResponse, TopicAddResponse
from api.task_registry import queue_tracked_task, reject_duplicate_active_task
from billing.deps import record_accepted_task_usage, require_quota
from models.ontology import TopicNode
from rate_limit import limiter
from storage.postgres import get_db
from tasks.analysis_tasks import generate_ontology_task

router = APIRouter(prefix="/ontology", tags=["ontology"])


class TopicNodeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    parent_id: str | None
    depth: int
    coverage_score: float
    content_count: int
    children: list["TopicNodeOut"] = Field(default_factory=list)


class TopicCreate(BaseModel):
    name: str
    parent_id: str | None = None


@router.post("/{project_id}/generate", response_model=OntologyGenerateResponse)
@limiter.limit("5/minute")
async def generate_topic_ontology(
    request: Request,
    project_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
    _plan: dict = Depends(require_quota("api_calls_per_day")),
):
    """Generate a topic ontology from ingested content using LLM."""
    org_id = actor["org_id"]
    await require_project_access(project_id, actor, db, minimum_role="editor")
    await require_generation_provider(db)
    await reject_duplicate_active_task(
        db,
        org_id=org_id,
        project_id=project_id,
        task_type="generate_ontology",
        resource_type="project",
        resource_id=project_id,
        display_name="Ontology generation",
    )

    task_run = await queue_tracked_task(
        db,
        generate_ontology_task,
        org_id=org_id,
        project_id=project_id,
        initiated_by_user_id=actor["user_id"],
        task_type="generate_ontology",
        source_route=f"POST /api/v1/ontology/{project_id}/generate",
        args=[project_id],
        resource_type="project",
        resource_id=project_id,
    )
    await record_accepted_task_usage(db, task_run, org_id, "api_calls_per_day", project_id=project_id)
    return {"task_id": task_run.task_id, "topics_created": 0, "topics": []}


def _count_topics(topics: list) -> int:
    count = len(topics)
    for t in topics:
        count += _count_topics(t.get("children", []))
    return count


@router.get("/{project_id}", response_model=OntologyTreeResponse)
async def get_ontology(
    project_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Get the topic ontology tree for a project."""
    await require_project_access(project_id, actor, db, minimum_role="viewer")

    result = await db.execute(
        select(TopicNode).where(TopicNode.project_id == project_id).order_by(TopicNode.depth)
    )
    nodes = result.scalars().all()

    node_map = {n.id: {
        "id": n.id, "name": n.name, "parent_id": n.parent_id,
        "depth": n.depth, "coverage_score": n.coverage_score,
        "content_count": n.content_count, "children": [],
    } for n in nodes}

    roots = []
    for n in nodes:
        entry = node_map[n.id]
        if n.parent_id and n.parent_id in node_map:
            node_map[n.parent_id]["children"].append(entry)
        else:
            roots.append(entry)

    return {"tree": roots, "total_nodes": len(nodes)}


@router.post("/{project_id}/topics", response_model=TopicAddResponse)
async def add_topic(
    project_id: str,
    body: TopicCreate,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    await require_project_access(project_id, actor, db, minimum_role="editor")

    depth = 0
    if body.parent_id:
        parent = await db.execute(select(TopicNode).where(TopicNode.id == body.parent_id))
        p = parent.scalar_one_or_none()
        if p:
            depth = p.depth + 1

    node = TopicNode(project_id=project_id, name=body.name, parent_id=body.parent_id, depth=depth)
    db.add(node)
    await db.commit()
    await db.refresh(node)
    return {"id": node.id, "name": node.name, "depth": node.depth}


@router.delete("/{project_id}/topics/{topic_id}", status_code=204)
async def delete_topic(
    project_id: str, topic_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    await require_project_access(project_id, actor, db, minimum_role="editor")

    result = await db.execute(
        select(TopicNode).where(TopicNode.id == topic_id, TopicNode.project_id == project_id)
    )
    node = result.scalar_one_or_none()
    if not node:
        raise HTTPException(404, "Topic not found")
    await db.delete(node)
    await db.commit()
