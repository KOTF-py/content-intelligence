"""Stripe webhook event handler."""

import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models.billing import Subscription

logger = logging.getLogger(__name__)

# Map Stripe Price IDs to plan names (populated from settings at call time)
def _price_to_plan(price_id: str) -> str:
    if price_id == settings.stripe_price_id_pro:
        return "pro"
    if price_id == settings.stripe_price_id_enterprise:
        return "enterprise"
    return "free"


async def handle_stripe_event(event: dict, db: AsyncSession):
    """Process a verified Stripe webhook event."""
    event_type = event["type"]
    data = event["data"]["object"]

    if event_type == "checkout.session.completed":
        await _handle_checkout_completed(data, db)
    elif event_type in ("customer.subscription.created", "customer.subscription.updated"):
        await _handle_subscription_updated(data, db)
    elif event_type == "customer.subscription.deleted":
        await _handle_subscription_deleted(data, db)
    elif event_type == "invoice.payment_failed":
        await _handle_payment_failed(data, db)
    else:
        logger.debug("Ignoring Stripe event: %s", event_type)


async def _handle_checkout_completed(data: dict, db: AsyncSession):
    """Checkout completed — subscription is now active."""
    customer_id = data.get("customer")
    org_id = data.get("metadata", {}).get("org_id")
    if not customer_id or not org_id:
        logger.warning("Checkout completed without customer or org_id metadata")
        return

    result = await db.execute(
        select(Subscription).where(Subscription.org_id == org_id)
    )
    sub = result.scalar_one_or_none()
    if not sub:
        sub = Subscription(org_id=org_id, stripe_customer_id=customer_id, billing_source="stripe")
        db.add(sub)

    sub.stripe_customer_id = customer_id
    sub.billing_source = "stripe"
    sub.status = "active"


async def _handle_subscription_updated(data: dict, db: AsyncSession):
    """Subscription created or updated — sync plan and status."""
    customer_id = data.get("customer")
    if not customer_id:
        return

    result = await db.execute(
        select(Subscription).where(Subscription.stripe_customer_id == customer_id)
    )
    sub = result.scalar_one_or_none()
    if not sub:
        logger.warning("Subscription updated for unknown customer: %s", customer_id)
        return

    sub.stripe_subscription_id = data.get("id")
    sub.billing_source = "stripe"
    sub.status = data.get("status", sub.status)
    sub.cancel_at_period_end = data.get("cancel_at_period_end", False)

    period_start = data.get("current_period_start")
    period_end = data.get("current_period_end")
    if period_start:
        sub.current_period_start = datetime.fromtimestamp(period_start, tz=UTC)
    if period_end:
        sub.current_period_end = datetime.fromtimestamp(period_end, tz=UTC)

    # Determine plan from price ID
    items = data.get("items", {}).get("data", [])
    if items:
        price_id = items[0].get("price", {}).get("id", "")
        sub.plan = _price_to_plan(price_id)


async def _handle_subscription_deleted(data: dict, db: AsyncSession):
    """Subscription canceled."""
    customer_id = data.get("customer")
    if not customer_id:
        return

    result = await db.execute(
        select(Subscription).where(Subscription.stripe_customer_id == customer_id)
    )
    sub = result.scalar_one_or_none()
    if sub:
        sub.plan = "free"
        sub.status = "canceled"


async def _handle_payment_failed(data: dict, db: AsyncSession):
    """Payment failed — mark as past_due."""
    customer_id = data.get("customer")
    if not customer_id:
        return

    result = await db.execute(
        select(Subscription).where(Subscription.stripe_customer_id == customer_id)
    )
    sub = result.scalar_one_or_none()
    if sub:
        sub.status = "past_due"
