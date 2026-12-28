"""FastAPI dependencies for plan enforcement."""

from fastapi import Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_current_org
from billing.plans import PLAN_LIMITS
from billing.usage import get_current_usage, increment_usage
from config import settings
from models.billing import Subscription
from models.domain import Project
from models.task_run import TaskRun
from storage.postgres import get_db
from utils.time import utc_now

BILLING_MODES = {"disabled", "internal_contract", "stripe"}


async def _get_subscription(db: AsyncSession, org_id: str) -> Subscription | None:
    result = await db.execute(select(Subscription).where(Subscription.org_id == org_id))
    return result.scalar_one_or_none()


def _normalize_project_override(value: str | None) -> str | None:
    if not value:
        return None
    if value not in BILLING_MODES:
        return None
    return value


def _normalize_plan(value: str | None) -> str | None:
    if not value:
        return None
    if value not in PLAN_LIMITS:
        return None
    return value


def _resolve_plan(
    billing_mode: str,
    subscription: Subscription | None,
    *,
    plan_override: str | None = None,
    inherit_subscription: bool = True,
) -> str:
    if billing_mode == "disabled":
        return "enterprise"
    explicit_plan = _normalize_plan(plan_override)
    if explicit_plan:
        return explicit_plan
    if billing_mode == "internal_contract":
        if inherit_subscription and subscription and subscription.status in ("active", "trialing"):
            return subscription.plan
        return settings.internal_contract_default_plan
    if subscription and subscription.status in ("active", "trialing"):
        return subscription.plan
    return "free"


def _plan_payload(
    *,
    billing_mode: str,
    plan: str,
    subscription: Subscription | None,
    billing_scope: str,
    project_id: str | None = None,
    project_override: dict | None = None,
) -> dict:
    return {
        "billing_mode": billing_mode,
        "billing_scope": billing_scope,
        "payment_gateway_enabled": billing_mode == "stripe",
        "plan": plan,
        "limits": PLAN_LIMITS.get(plan, PLAN_LIMITS["free"]),
        "subscription": subscription,
        "project_id": project_id,
        "project_override": project_override,
    }


async def get_org_plan(
    org_id: str = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Return current plan info. Unlimited when billing is disabled."""
    return await get_effective_plan(db, org_id)


async def get_effective_plan(
    db: AsyncSession,
    org_id: str,
    *,
    project_id: str | None = None,
) -> dict:
    """Return the billing plan after applying an optional project override."""
    if not project_id:
        subscription = None if settings.billing_mode == "disabled" else await _get_subscription(db, org_id)
        plan = _resolve_plan(settings.billing_mode, subscription, inherit_subscription=True)
        return _plan_payload(
            billing_mode=settings.billing_mode,
            plan=plan,
            subscription=subscription,
            billing_scope="organization",
        )

    result = await db.execute(select(Project).where(Project.id == project_id, Project.org_id == org_id))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(404, "Project not found")

    project_mode = _normalize_project_override(project.billing_mode_override)
    if project_mode == "stripe" and settings.billing_mode != "stripe":
        # A project cannot enable Stripe when the deployment has no Stripe
        # checkout, portal, or webhook routes enabled. Treat legacy rows as
        # inherited deployment billing until an admin clears or changes them.
        project_mode = None
    subscription = (
        await _get_subscription(db, org_id)
        if project_mode == "stripe" or (not project_mode and settings.billing_mode != "disabled")
        else None
    )
    if not project_mode:
        plan = _resolve_plan(settings.billing_mode, subscription, inherit_subscription=True)
        return _plan_payload(
            billing_mode=settings.billing_mode,
            plan=plan,
            subscription=subscription,
            billing_scope="organization",
            project_id=project_id,
        )

    plan = _resolve_plan(
        project_mode,
        subscription,
        plan_override=project.billing_plan_override,
        inherit_subscription=project_mode == "stripe",
    )
    return _plan_payload(
        billing_mode=project_mode,
        plan=plan,
        subscription=subscription if project_mode == "stripe" else None,
        billing_scope="project",
        project_id=project_id,
        project_override={
            "billing_mode_override": project_mode,
            "billing_plan_override": (
                None
                if project_mode == "disabled"
                else _normalize_plan(project.billing_plan_override)
            ),
            "notes": project.billing_override_notes,
            "updated_by_user_id": project.billing_override_updated_by_user_id,
            "updated_at": (
                project.billing_override_updated_at.isoformat()
                if project.billing_override_updated_at
                else None
            ),
        },
    )


async def check_quota(
    db: AsyncSession,
    org_id: str,
    metric: str,
    *,
    delta: int = 1,
    project_id: str | None = None,
) -> dict:
    """Check a quota against the effective org or project billing plan."""
    org_plan = await get_effective_plan(
        db,
        org_id,
        project_id=None if metric == "max_projects" else project_id,
    )
    limit = org_plan["limits"].get(metric)
    if limit is None:
        return org_plan

    if metric == "max_projects":
        result = await db.execute(
            select(func.count()).select_from(Project).where(Project.org_id == org_id)
        )
        current = result.scalar() or 0
    else:
        usage_project_id = project_id if org_plan["billing_scope"] == "project" else None
        current = await get_current_usage(db, org_id, metric, project_id=usage_project_id)

    if current + delta > limit:
        raise HTTPException(
            status_code=429,
            detail=f"Plan limit reached for {metric}. Current: {current}, limit: {limit}. Upgrade your plan.",
        )
    return org_plan


async def record_billable_usage(
    db: AsyncSession,
    org_id: str,
    metric: str,
    *,
    delta: int = 1,
    project_id: str | None = None,
) -> dict:
    """Record usage for metered billing modes, preserving project scope."""
    if delta <= 0:
        return {"recorded": False, "reason": "non_positive_delta"}

    org_plan = await get_effective_plan(db, org_id, project_id=project_id)
    if org_plan["billing_mode"] == "disabled":
        return {
            "recorded": False,
            "reason": "billing_disabled",
            "project_id": None,
            "resource_project_id": project_id,
            "plan": org_plan,
        }

    usage_project_id = project_id if org_plan["billing_scope"] == "project" else None
    await increment_usage(
        db,
        org_id,
        metric,
        delta=delta,
        project_id=usage_project_id,
    )
    return {
        "recorded": True,
        "metric": metric,
        "delta": delta,
        "project_id": usage_project_id,
        "resource_project_id": project_id,
        "plan": org_plan,
    }


def _accepted_task_usage_metadata(
    result: dict,
    *,
    metric: str,
    delta: int,
    project_id: str | None,
    recorded_at: str,
) -> dict:
    plan = result.get("plan") if isinstance(result, dict) else None
    metadata = {
        "recorded": bool(result.get("recorded")) if isinstance(result, dict) else False,
        "metric": metric,
        "delta": delta,
        "project_id": project_id,
        "usage_project_id": (
            result.get("project_id")
            if isinstance(result, dict)
            else None
        ),
        "resource_project_id": (
            result.get("resource_project_id")
            if isinstance(result, dict)
            else project_id
        ),
        "recorded_at": recorded_at,
    }
    reason = result.get("reason") if isinstance(result, dict) else None
    if reason:
        metadata["reason"] = reason
    if isinstance(plan, dict):
        metadata["billing_mode"] = plan.get("billing_mode")
        metadata["billing_scope"] = plan.get("billing_scope")
        metadata["plan"] = plan.get("plan")
    return metadata


async def record_accepted_task_usage(
    db: AsyncSession,
    task_run: TaskRun,
    org_id: str,
    metric: str,
    *,
    delta: int = 1,
    project_id: str | None = None,
) -> dict:
    """Best-effort metering after a background task was durably accepted."""
    try:
        result = await record_billable_usage(
            db,
            org_id,
            metric,
            delta=delta,
            project_id=project_id,
        )
        recorded_at = utc_now()
        task_run.task_metadata = {
            **dict(task_run.task_metadata or {}),
            "usage_recording": _accepted_task_usage_metadata(
                result,
                metric=metric,
                delta=delta,
                project_id=project_id,
                recorded_at=recorded_at.isoformat(),
            ),
        }
        task_run.updated_at = recorded_at
        await db.commit()
        return result
    except Exception as exc:  # noqa: BLE001  Rollback before translating billing failures
        await db.rollback()
        failed_at = utc_now()
        try:
            task_run.task_metadata = {
                **dict(task_run.task_metadata or {}),
                "usage_recording": {
                    "recorded": False,
                    "metric": metric,
                    "delta": delta,
                    "project_id": project_id,
                    "usage_project_id": None,
                    "resource_project_id": project_id,
                    "reason": "usage_recording_failed",
                    "error": type(exc).__name__,
                    "failed_at": failed_at.isoformat(),
                },
            }
            task_run.updated_at = failed_at
            await db.commit()
        except Exception:  # noqa: BLE001  Rollback before translating billing failures
            await db.rollback()
        return {
            "recorded": False,
            "reason": "usage_recording_failed",
            "error": type(exc).__name__,
            "metric": metric,
            "delta": delta,
            "project_id": project_id,
        }


def require_quota(metric: str, delta: int = 1):
    """Factory returning a dependency that checks quota before allowing the request."""

    async def _check(
        request: Request,
        org_id: str = Depends(get_current_org),
        db: AsyncSession = Depends(get_db),
    ):
        project_id = request.path_params.get("project_id")
        return await check_quota(
            db,
            org_id,
            metric,
            delta=delta,
            project_id=project_id if isinstance(project_id, str) else None,
        )

    return _check
