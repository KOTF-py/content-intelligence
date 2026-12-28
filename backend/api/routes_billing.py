"""Billing routes — plan status, Stripe checkout, customer portal, webhooks."""

import logging
from urllib.parse import urlparse

import stripe
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import AnyHttpUrl, BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_current_actor, require_role
from api.project_access import require_project_access
from api.schemas import (
    BillingStatusResponse,
    CheckoutSessionResponse,
    PortalSessionResponse,
    StripeWebhookResponse,
)
from billing.deps import get_effective_plan
from billing.stripe_client import create_checkout_session, create_portal_session
from billing.usage import get_current_usage
from billing.webhooks import handle_stripe_event
from config import settings
from storage.postgres import get_db

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/billing", tags=["billing"])


def _require_stripe_billing():
    if settings.billing_mode != "stripe":
        raise HTTPException(400, "Stripe billing is not enabled")


class CheckoutRequest(BaseModel):
    plan: str  # "pro" or "enterprise"
    success_url: AnyHttpUrl
    cancel_url: AnyHttpUrl
    project_id: str | None = None


class PortalRequest(BaseModel):
    return_url: AnyHttpUrl
    project_id: str | None = None


def _origin(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(400, "Billing redirect URL must be HTTP(S)")
    if parsed.username or parsed.password:
        raise HTTPException(400, "Billing redirect URL cannot include credentials")
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def _validate_billing_redirect_url(value: AnyHttpUrl, field_name: str) -> str:
    url = str(value)
    allowed_origins = {_origin(origin) for origin in settings.cors_origin_list}
    if not allowed_origins:
        raise HTTPException(400, "Billing redirect origins are not configured")

    redirect_origin = _origin(url)
    if redirect_origin not in allowed_origins:
        raise HTTPException(
            400,
            f"{field_name} origin is not allowed for billing redirects",
        )
    return url


async def _require_project_gateway_enabled(
    db: AsyncSession,
    org_id: str,
    actor: dict,
    project_id: str | None,
) -> dict | None:
    """Enforce project-level gateway removal before creating Stripe sessions."""
    if not project_id:
        return None

    await require_project_access(project_id, actor, db, minimum_role="admin")
    plan = await get_effective_plan(db, org_id, project_id=project_id)
    if not plan["payment_gateway_enabled"]:
        raise HTTPException(400, "Payment gateway is disabled for this project")
    return plan


@router.get("/status", response_model=BillingStatusResponse)
async def billing_status(
    project_id: str | None = None,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    """Current plan, limits, and usage."""
    org_id = actor["org_id"]
    if project_id:
        await require_project_access(project_id, actor, db, minimum_role="viewer")

    org_plan = await get_effective_plan(db, org_id, project_id=project_id)
    usage_project_id = project_id if org_plan["billing_scope"] == "project" else None
    usage = {
        "api_calls_today": await get_current_usage(
            db, org_id, "api_calls_per_day", project_id=usage_project_id
        ),
        "pages_this_month": await get_current_usage(
            db, org_id, "pages_per_month", project_id=usage_project_id
        ),
    }
    sub = org_plan["subscription"]
    return {
        "billing_enabled": org_plan["billing_mode"] != "disabled",
        "billing_mode": org_plan["billing_mode"],
        "configured_billing_mode": settings.billing_mode,
        "billing_scope": org_plan["billing_scope"],
        "usage_scope": org_plan["billing_scope"],
        "payment_gateway_enabled": org_plan["payment_gateway_enabled"],
        "project_id": org_plan.get("project_id"),
        "project_override": org_plan.get("project_override"),
        "plan": org_plan["plan"],
        "limits": org_plan["limits"],
        "usage": usage,
        "subscription": {
            "status": sub.status,
            "billing_source": sub.billing_source,
            "contract_label": sub.contract_label,
            "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
            "cancel_at_period_end": sub.cancel_at_period_end,
        } if sub else None,
    }


@router.post("/checkout", response_model=CheckoutSessionResponse)
async def create_checkout(
    body: CheckoutRequest,
    actor: dict = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """Create Stripe Checkout session, return URL to redirect to."""
    _require_stripe_billing()
    org_id = actor["org_id"]
    await _require_project_gateway_enabled(db, org_id, actor, body.project_id)
    success_url = _validate_billing_redirect_url(body.success_url, "success_url")
    cancel_url = _validate_billing_redirect_url(body.cancel_url, "cancel_url")

    price_map = {
        "pro": settings.stripe_price_id_pro,
        "enterprise": settings.stripe_price_id_enterprise,
    }
    price_id = price_map.get(body.plan)
    if not price_id:
        raise HTTPException(400, f"Invalid plan: {body.plan}")

    url = await create_checkout_session(
        db,
        org_id,
        price_id,
        success_url,
        cancel_url,
        project_id=body.project_id,
    )
    await db.commit()
    return {"checkout_url": url}


@router.post("/portal", response_model=PortalSessionResponse)
async def customer_portal(
    body: PortalRequest,
    actor: dict = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """Create Stripe Customer Portal session, return URL."""
    _require_stripe_billing()
    org_id = actor["org_id"]
    await _require_project_gateway_enabled(db, org_id, actor, body.project_id)
    return_url = _validate_billing_redirect_url(body.return_url, "return_url")

    url = await create_portal_session(db, org_id, return_url)
    await db.commit()
    return {"portal_url": url}


@router.post("/webhooks", response_model=StripeWebhookResponse)
async def stripe_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    """Stripe webhook receiver. Verified via signature, not auth token."""
    _require_stripe_billing()

    payload = await request.body()
    sig = request.headers.get("stripe-signature")
    try:
        event = stripe.Webhook.construct_event(
            payload, sig, settings.stripe_webhook_secret
        )
    except (ValueError, stripe.error.SignatureVerificationError):
        raise HTTPException(400, "Invalid webhook signature")

    await handle_stripe_event(event, db)
    await db.commit()
    return {"received": True}
