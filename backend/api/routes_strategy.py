"""Strategy recommendation routes."""

import re
import uuid
from difflib import SequenceMatcher
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from api.deps import get_current_actor, require_generation_provider
from api.project_access import require_project_access
from api.schemas import (
    RecommendationCommentCreate,
    RecommendationEventListResponse,
    RecommendationEventOut,
    RecommendationOut,
    RecommendationStatusResponse,
    StrategyGenerateResponse,
    StrategyRunComparisonOut,
    StrategyRunOut,
)
from api.task_registry import queue_tracked_task
from billing.deps import record_accepted_task_usage, require_quota
from models.strategy import (
    StrategyRecommendation,
    StrategyRecommendationEvent,
    StrategyRun,
)
from rate_limit import limiter
from services.audit_events import record_project_audit_event
from services.notifications import add_notification
from services.strategy_runs import (
    acquire_strategy_generation_lock,
    latest_active_strategy_run,
    mark_stale_strategy_runs,
)
from storage.postgres import get_db
from tasks.analysis_tasks import generate_strategy_task
from utils.time import utc_now

router = APIRouter(prefix="/strategy", tags=["strategy"])

RECOMMENDATION_STATUS_NOTE_MAX_LENGTH = 4000


def _normalize_review_note(note: str | None) -> str:
    if note is None:
        return ""
    normalized = note.strip()
    if len(normalized) > RECOMMENDATION_STATUS_NOTE_MAX_LENGTH:
        raise HTTPException(
            400,
            f"Review note must be {RECOMMENDATION_STATUS_NOTE_MAX_LENGTH} characters or fewer",
        )
    if any(ord(char) < 32 and char not in "\n\r\t" for char in normalized):
        raise HTTPException(400, "Review note cannot contain control characters")
    return normalized


def _recommendation_event_response(event: StrategyRecommendationEvent) -> dict:
    return {
        "id": event.id,
        "project_id": event.project_id,
        "recommendation_id": event.recommendation_id,
        "actor_user_id": event.actor_user_id,
        "event_type": event.event_type,
        "body": event.body or "",
        "event_metadata": event.event_metadata or {},
        "created_at": event.created_at.isoformat() if event.created_at else None,
    }


def _safe_str_attr(obj, attr: str) -> str | None:
    value = getattr(obj, attr, None)
    return value if isinstance(value, str) and value.strip() else None


def _recommendation_audit_metadata(
    rec: StrategyRecommendation,
    *,
    project_name: str | None = None,
    review_event: StrategyRecommendationEvent,
    previous_status: str | None = None,
    current_status: str | None = None,
) -> dict:
    metadata = {
        "project_name": project_name,
        "recommendation_id": rec.id,
        "recommendation_title": _safe_str_attr(rec, "title"),
        "strategy_run_id": _safe_str_attr(rec, "strategy_run_id"),
        "review_event_id": review_event.id,
        "review_event_type": review_event.event_type,
    }
    if previous_status is not None or current_status is not None:
        metadata["previous"] = {"status": previous_status}
        metadata["current"] = {"status": current_status}
    return metadata


def _record_recommendation_event(
    db: AsyncSession,
    *,
    project_id: str,
    recommendation_id: str,
    actor_user_id: str | None,
    event_type: str,
    body: str = "",
    metadata: dict | None = None,
) -> StrategyRecommendationEvent:
    event = StrategyRecommendationEvent(
        id=str(uuid.uuid4()),
        project_id=project_id,
        recommendation_id=recommendation_id,
        actor_user_id=actor_user_id,
        event_type=event_type,
        body=body,
        event_metadata=metadata or {},
    )
    db.add(event)
    return event


async def _load_recommendation(
    db: AsyncSession,
    project_id: str,
    rec_id: str,
) -> StrategyRecommendation:
    result = await db.execute(
        select(StrategyRecommendation).options(selectinload(StrategyRecommendation.strategy_run)).where(
            StrategyRecommendation.id == rec_id,
            StrategyRecommendation.project_id == project_id,
        )
    )
    rec = result.scalar_one_or_none()
    if not rec:
        raise HTTPException(404, "Recommendation not found")
    return rec


def _strategy_run_initiator_user_id(rec: StrategyRecommendation) -> str | None:
    run = getattr(rec, "strategy_run", None)
    initiator = getattr(run, "initiated_by_user_id", None) if run is not None else None
    return initiator if isinstance(initiator, str) and initiator.strip() else None


def _notify_strategy_review(
    db: AsyncSession,
    *,
    org_id: str,
    project_id: str,
    rec: StrategyRecommendation,
    actor_user_id: str,
    event: StrategyRecommendationEvent,
    notification_type: str,
    title: str,
    body: str,
    metadata: dict | None = None,
) -> None:
    recipient = _strategy_run_initiator_user_id(rec)
    if not recipient:
        return
    add_notification(
        db,
        org_id=org_id,
        project_id=project_id,
        user_id=recipient,
        actor_user_id=actor_user_id,
        notification_type=notification_type,
        title=title,
        body=body,
        resource_type="strategy_recommendation",
        resource_id=rec.id,
        event_id=event.id,
        metadata={
            "recommendation_id": rec.id,
            "strategy_run_id": rec.strategy_run_id,
            "event_type": event.event_type,
            **(metadata or {}),
        },
    )


def _recommendation_response(r: StrategyRecommendation) -> dict:
    gap_ids = _recommendation_gap_ids(r)
    evidence_quality = getattr(r, "evidence_quality", None)
    if not isinstance(evidence_quality, dict):
        evidence_quality = {}
    return {
        "id": r.id,
        "title": r.title,
        "description": r.description,
        "strategy_run_id": r.strategy_run_id,
        "priority": r.priority,
        "category": r.category,
        "effort_estimate": r.effort_estimate,
        "impact_estimate": r.impact_estimate,
        "reasoning": r.reasoning,
        "gap_ids": gap_ids,
        "evidence_items": r.evidence_items or [],
        "evidence_quality": evidence_quality,
        "status": r.status,
        "status_updated_by_user_id": r.status_updated_by_user_id,
        "status_updated_at": r.status_updated_at.isoformat() if r.status_updated_at else None,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def _dedupe_gap_ids(gap_ids: list[str]) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for gap_id in gap_ids:
        if not isinstance(gap_id, str) or not gap_id or gap_id in seen:
            continue
        deduped.append(gap_id)
        seen.add(gap_id)
    return deduped


def _recommendation_gap_ids(r: StrategyRecommendation) -> list[str]:
    gap_links = getattr(r, "gap_links", None)
    if isinstance(gap_links, list):
        linked_gap_ids = [
            getattr(link, "gap_id", None)
            for link in gap_links
            if isinstance(getattr(link, "gap_id", None), str)
        ]
        if linked_gap_ids:
            return _dedupe_gap_ids(linked_gap_ids)

    legacy_gap_ids = getattr(r, "gap_ids", None)
    if isinstance(legacy_gap_ids, list):
        return _dedupe_gap_ids(legacy_gap_ids)
    return []


def _strategy_run_response(run: StrategyRun) -> StrategyRunOut:
    sitemap_snapshot = getattr(run, "sitemap_comparison_snapshot", None)
    if not isinstance(sitemap_snapshot, dict):
        sitemap_snapshot = {}
    return StrategyRunOut(
        id=run.id,
        task_id=run.task_id,
        status=run.status,
        initiated_by_user_id=run.initiated_by_user_id,
        llm_provider=run.llm_provider,
        llm_model=run.llm_model,
        prompt_version=run.prompt_version,
        input_counts=run.input_counts or {},
        source_timestamps=run.source_timestamps or {},
        llm_attempts=run.llm_attempts or [],
        sitemap_comparison_snapshot=sitemap_snapshot,
        recommendation_count=run.recommendation_count or 0,
        summary=run.summary,
        error=run.error,
        queued_at=run.queued_at,
        started_at=run.started_at,
        completed_at=run.completed_at,
        updated_at=run.updated_at,
    )


async def _latest_recommendation_run_id(db: AsyncSession, project_id: str) -> str | None:
    result = await db.execute(
        select(StrategyRun.id)
        .where(
            StrategyRun.project_id == project_id,
            StrategyRun.status == "completed",
            StrategyRun.recommendation_count > 0,
        )
        .order_by(
            StrategyRun.completed_at.desc().nullslast(),
            StrategyRun.queued_at.desc().nullslast(),
        )
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _load_strategy_run(
    db: AsyncSession,
    project_id: str,
    run_id: str,
) -> StrategyRun:
    result = await db.execute(
        select(StrategyRun).where(
            StrategyRun.id == run_id,
            StrategyRun.project_id == project_id,
        )
    )
    run = result.scalar_one_or_none()
    if not run:
        raise HTTPException(404, "Strategy run not found")
    return run


async def _load_run_recommendations(
    db: AsyncSession,
    project_id: str,
    run_id: str,
) -> list[StrategyRecommendation]:
    result = await db.execute(
        select(StrategyRecommendation)
        .options(selectinload(StrategyRecommendation.gap_links))
        .where(
            StrategyRecommendation.project_id == project_id,
            StrategyRecommendation.strategy_run_id == run_id,
        )
        .order_by(StrategyRecommendation.priority.desc())
    )
    return result.scalars().all()


def _compare_text(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def _evidence_signature(rec: StrategyRecommendation) -> str:
    pieces: list[str] = []
    for item in (rec.evidence_items or [])[:4]:
        if not isinstance(item, dict):
            continue
        pieces.append(
            "|".join(
                _compare_text(str(item.get(key) or ""))
                for key in ("source_type", "source_id", "url", "label", "metric")
            )
        )
    return " ".join(piece for piece in pieces if piece.strip())


def _recommendation_similarity(base: StrategyRecommendation, compare: StrategyRecommendation) -> float:
    base_title = _compare_text(base.title)
    compare_title = _compare_text(compare.title)
    if base_title and base_title == compare_title:
        return 1.0
    title_score = SequenceMatcher(None, base_title, compare_title).ratio()
    base_evidence = _evidence_signature(base)
    compare_evidence = _evidence_signature(compare)
    evidence_score = (
        SequenceMatcher(None, base_evidence, compare_evidence).ratio()
        if base_evidence and compare_evidence
        else 0.0
    )
    category_bonus = 0.05 if (base.category or "") == (compare.category or "") else 0.0
    return min((title_score * 0.75) + (evidence_score * 0.20) + category_bonus, 1.0)


def _recommendation_changes(
    base: StrategyRecommendation,
    compare: StrategyRecommendation,
) -> tuple[list[str], float | None]:
    changes: list[str] = []
    if _compare_text(base.title) != _compare_text(compare.title):
        changes.append("title")
    for field in ("category", "effort_estimate", "impact_estimate", "status"):
        if (getattr(base, field) or "") != (getattr(compare, field) or ""):
            changes.append(field)

    base_priority = float(base.priority or 0)
    compare_priority = float(compare.priority or 0)
    priority_delta = round(compare_priority - base_priority, 4)
    if abs(priority_delta) >= 0.05:
        changes.append("priority")

    if _compare_text(base.reasoning) != _compare_text(compare.reasoning):
        changes.append("reasoning")
    if _evidence_signature(base) != _evidence_signature(compare):
        changes.append("evidence")

    return changes, priority_delta


def _comparison_key(base: StrategyRecommendation | None, compare: StrategyRecommendation | None) -> str:
    rec = compare or base
    if not rec:
        return "recommendation"
    normalized_title = _compare_text(rec.title).replace(" ", "-")
    return normalized_title[:80] or rec.id


def _comparison_item(
    *,
    base: StrategyRecommendation | None = None,
    compare: StrategyRecommendation | None = None,
    match_score: float | None = None,
    changes: list[str] | None = None,
    priority_delta: float | None = None,
) -> dict:
    return {
        "key": _comparison_key(base, compare),
        "match_score": round(match_score, 4) if match_score is not None else None,
        "priority_delta": priority_delta,
        "changes": changes or [],
        "base": _recommendation_response(base) if base else None,
        "compare": _recommendation_response(compare) if compare else None,
    }


def _compare_recommendation_sets(
    base_recs: list[StrategyRecommendation],
    compare_recs: list[StrategyRecommendation],
) -> dict:
    candidate_matches: list[tuple[float, int, int]] = []
    for base_index, base in enumerate(base_recs):
        for compare_index, compare in enumerate(compare_recs):
            score = _recommendation_similarity(base, compare)
            if score >= 0.72:
                candidate_matches.append((score, base_index, compare_index))

    matched_base: set[int] = set()
    matched_compare: set[int] = set()
    pairs: list[tuple[float, StrategyRecommendation, StrategyRecommendation]] = []
    for score, base_index, compare_index in sorted(candidate_matches, reverse=True):
        if base_index in matched_base or compare_index in matched_compare:
            continue
        matched_base.add(base_index)
        matched_compare.add(compare_index)
        pairs.append((score, base_recs[base_index], compare_recs[compare_index]))

    changed = []
    unchanged = []
    for score, base, compare in pairs:
        changes, priority_delta = _recommendation_changes(base, compare)
        item = _comparison_item(
            base=base,
            compare=compare,
            match_score=score,
            changes=changes,
            priority_delta=priority_delta,
        )
        if changes:
            changed.append(item)
        else:
            unchanged.append(item)

    added = [
        _comparison_item(compare=rec)
        for index, rec in enumerate(compare_recs)
        if index not in matched_compare
    ]
    removed = [
        _comparison_item(base=rec)
        for index, rec in enumerate(base_recs)
        if index not in matched_base
    ]

    return {
        "summary": {
            "base_total": len(base_recs),
            "compare_total": len(compare_recs),
            "added": len(added),
            "removed": len(removed),
            "changed": len(changed),
            "unchanged": len(unchanged),
        },
        "added": added,
        "removed": removed,
        "changed": changed,
        "unchanged": unchanged,
    }


@router.post("/{project_id}/generate", response_model=StrategyGenerateResponse)
@limiter.limit("3/minute")
async def generate_strategy_route(
    request: Request,
    project_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
    _plan: dict = Depends(require_quota("api_calls_per_day")),
):
    """Generate content strategy recommendations from all available data."""
    org_id = actor["org_id"]
    user_id = actor["user_id"]
    await require_project_access(project_id, actor, db, minimum_role="editor")
    await require_generation_provider(db)
    await acquire_strategy_generation_lock(db, project_id)
    await mark_stale_strategy_runs(db, project_id)
    active_run = await latest_active_strategy_run(db, project_id)
    if active_run:
        raise HTTPException(
            409,
            f"Strategy generation already {active_run.status} for run {active_run.id}",
        )

    strategy_run = StrategyRun(
        id=str(uuid.uuid4()),
        project_id=project_id,
        status="queued",
        initiated_by_user_id=user_id,
    )
    db.add(strategy_run)
    await db.commit()

    try:
        task_run = await queue_tracked_task(
            db,
            generate_strategy_task,
            org_id=org_id,
            project_id=project_id,
            initiated_by_user_id=user_id,
            task_type="generate_strategy",
            source_route=f"POST /api/v1/strategy/{project_id}/generate",
            args=[project_id, strategy_run.id, user_id],
            resource_type="strategy_run",
            resource_id=strategy_run.id,
            metadata={"strategy_run_id": strategy_run.id},
        )
    except HTTPException:
        failed_at = utc_now()
        strategy_run.status = "failed"
        strategy_run.completed_at = failed_at
        strategy_run.updated_at = failed_at
        strategy_run.error = "Failed to queue strategy task"
        await db.commit()
        raise

    strategy_run.task_id = task_run.task_id
    await db.commit()
    await record_accepted_task_usage(db, task_run, org_id, "api_calls_per_day", project_id=project_id)
    return {
        "task_id": task_run.task_id,
        "strategy_run_id": strategy_run.id,
        "recommendations": [],
        "summary": "Strategy generation started in background.",
    }


@router.get("/{project_id}/runs", response_model=list[StrategyRunOut])
async def list_strategy_runs(
    project_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    await require_project_access(project_id, actor, db, minimum_role="viewer")

    result = await db.execute(
        select(StrategyRun)
        .where(StrategyRun.project_id == project_id)
        .order_by(StrategyRun.queued_at.desc().nullslast())
        .limit(limit)
    )
    return [_strategy_run_response(run) for run in result.scalars().all()]


@router.get("/{project_id}/runs/compare", response_model=StrategyRunComparisonOut)
async def compare_strategy_runs(
    project_id: str,
    base_run_id: str,
    compare_run_id: str,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    await require_project_access(project_id, actor, db, minimum_role="viewer")
    if base_run_id == compare_run_id:
        raise HTTPException(400, "Choose two different strategy runs to compare")

    base_run = await _load_strategy_run(db, project_id, base_run_id)
    compare_run = await _load_strategy_run(db, project_id, compare_run_id)
    base_recs = await _load_run_recommendations(db, project_id, base_run.id)
    compare_recs = await _load_run_recommendations(db, project_id, compare_run.id)
    comparison = _compare_recommendation_sets(base_recs, compare_recs)
    return {
        "base_run": _strategy_run_response(base_run),
        "compare_run": _strategy_run_response(compare_run),
        **comparison,
    }


@router.get("/{project_id}/recommendations", response_model=list[RecommendationOut])
async def list_recommendations(
    project_id: str,
    strategy_run_id: str | None = None,
    recommendation_id: str | None = Query(default=None, max_length=255),
    scope: Literal["all", "latest"] = "all",
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    await require_project_access(project_id, actor, db, minimum_role="viewer")
    exact_recommendation_id = recommendation_id.strip() if recommendation_id else ""

    query = (
        select(StrategyRecommendation)
        .options(selectinload(StrategyRecommendation.gap_links))
        .where(StrategyRecommendation.project_id == project_id)
    )
    if strategy_run_id:
        query = query.where(StrategyRecommendation.strategy_run_id == strategy_run_id)
    elif scope == "latest":
        latest_run_id = await _latest_recommendation_run_id(db, project_id)
        if not latest_run_id:
            return []
        query = query.where(StrategyRecommendation.strategy_run_id == latest_run_id)
    if exact_recommendation_id:
        query = query.where(StrategyRecommendation.id == exact_recommendation_id)

    result = await db.execute(query.order_by(StrategyRecommendation.priority.desc()))
    recs = result.scalars().all()
    return [_recommendation_response(r) for r in recs]


@router.get(
    "/{project_id}/recommendations/{rec_id}/events",
    response_model=RecommendationEventListResponse,
)
async def list_recommendation_events(
    project_id: str,
    rec_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    await require_project_access(project_id, actor, db, minimum_role="viewer")

    await _load_recommendation(db, project_id, rec_id)
    filters = (
        StrategyRecommendationEvent.project_id == project_id,
        StrategyRecommendationEvent.recommendation_id == rec_id,
    )
    total_result = await db.execute(select(func.count(StrategyRecommendationEvent.id)).where(*filters))
    result = await db.execute(
        select(StrategyRecommendationEvent)
        .where(*filters)
        .order_by(StrategyRecommendationEvent.created_at.desc().nullslast())
        .offset(skip)
        .limit(limit)
    )
    events = result.scalars().all()
    return {
        "events": [_recommendation_event_response(event) for event in events],
        "total": int(total_result.scalar() or 0),
    }


@router.post(
    "/{project_id}/recommendations/{rec_id}/comments",
    response_model=RecommendationEventOut,
)
async def add_recommendation_comment(
    project_id: str,
    rec_id: str,
    body: RecommendationCommentCreate,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    access = await require_project_access(project_id, actor, db, minimum_role="contributor")

    rec = await _load_recommendation(db, project_id, rec_id)
    comment_body = body.body

    event = _record_recommendation_event(
        db,
        project_id=project_id,
        recommendation_id=rec_id,
        actor_user_id=actor["user_id"],
        event_type="comment",
        body=comment_body,
    )
    _notify_strategy_review(
        db,
        org_id=actor["org_id"],
        project_id=project_id,
        rec=rec,
        actor_user_id=actor["user_id"],
        event=event,
        notification_type="strategy_recommendation_comment",
        title=f"Strategy recommendation note: {rec.title}",
        body=comment_body,
    )
    record_project_audit_event(
        db,
        org_id=access.project.org_id,
        project_id=project_id,
        actor_user_id=actor["user_id"],
        event_type="strategy_recommendation_review_comment",
        metadata=_recommendation_audit_metadata(
            rec,
            project_name=access.project.name,
            review_event=event,
        ),
    )
    await db.commit()
    return _recommendation_event_response(event)


@router.patch("/{project_id}/recommendations/{rec_id}", response_model=RecommendationStatusResponse)
async def update_recommendation_status(
    project_id: str, rec_id: str,
    status: Literal["proposed", "accepted", "in_progress", "completed", "dismissed"] = "in_progress",
    note: str | None = Query(default=None, max_length=RECOMMENDATION_STATUS_NOTE_MAX_LENGTH),
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    access = await require_project_access(project_id, actor, db, minimum_role="editor")

    rec = await _load_recommendation(db, project_id, rec_id)
    previous_status = rec.status or "proposed"
    note_body = _normalize_review_note(note)
    if previous_status == status:
        if note_body:
            event = _record_recommendation_event(
                db,
                project_id=project_id,
                recommendation_id=rec.id,
                actor_user_id=actor["user_id"],
                event_type="comment",
                body=note_body,
            )
            _notify_strategy_review(
                db,
                org_id=actor["org_id"],
                project_id=project_id,
                rec=rec,
                actor_user_id=actor["user_id"],
                event=event,
                notification_type="strategy_recommendation_comment",
                title=f"Strategy recommendation note: {rec.title}",
                body=note_body,
            )
            record_project_audit_event(
                db,
                org_id=access.project.org_id,
                project_id=project_id,
                actor_user_id=actor["user_id"],
                event_type="strategy_recommendation_review_comment",
                metadata=_recommendation_audit_metadata(
                    rec,
                    project_name=access.project.name,
                    review_event=event,
                ),
            )
            await db.commit()
        return {
            "id": rec.id,
            "status": previous_status,
            "status_updated_by_user_id": rec.status_updated_by_user_id,
            "status_updated_at": rec.status_updated_at.isoformat() if rec.status_updated_at else None,
        }

    rec.status = status
    rec.status_updated_by_user_id = actor["user_id"]
    rec.status_updated_at = utc_now()
    event = _record_recommendation_event(
        db,
        project_id=project_id,
        recommendation_id=rec.id,
        actor_user_id=actor["user_id"],
        event_type="status_change",
        body=note_body,
        metadata={"from": previous_status, "to": status},
    )
    _notify_strategy_review(
        db,
        org_id=actor["org_id"],
        project_id=project_id,
        rec=rec,
        actor_user_id=actor["user_id"],
        event=event,
        notification_type="strategy_recommendation_status_changed",
        title=f"Strategy recommendation {status.replace('_', ' ')}: {rec.title}",
        body=note_body or f"Status changed from {previous_status} to {status}.",
        metadata={"from": previous_status, "to": status},
    )
    record_project_audit_event(
        db,
        org_id=access.project.org_id,
        project_id=project_id,
        actor_user_id=actor["user_id"],
        event_type="strategy_recommendation_status_changed",
        metadata=_recommendation_audit_metadata(
            rec,
            project_name=access.project.name,
            review_event=event,
            previous_status=previous_status,
            current_status=status,
        ),
    )
    await db.commit()
    return {
        "id": rec.id,
        "status": rec.status,
        "status_updated_by_user_id": rec.status_updated_by_user_id,
        "status_updated_at": rec.status_updated_at.isoformat() if rec.status_updated_at else None,
    }
