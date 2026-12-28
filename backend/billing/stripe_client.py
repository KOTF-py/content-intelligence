"""Thin Stripe client wrapper."""

import logging

import stripe
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models.billing import Subscription

logger = logging.getLogger(__name__)


def _init_stripe():
    stripe.api_key = settings.stripe_secret_key


async def get_or_create_customer(db: AsyncSession, org_id: str) -> str:
    """Return Stripe customer ID for an org, creating one if needed."""
    _init_stripe()
    result = await db.execute(
        select(Subscription.stripe_customer_id).where(Subscription.org_id == org_id)
    )
    customer_id = result.scalar_one_or_none()
    if customer_id:
        return customer_id

    customer = stripe.Customer.create(metadata={"org_id": org_id})
    sub = Subscription(
        org_id=org_id,
        stripe_customer_id=customer.id,
        billing_source="stripe",
        plan="free",
        status="active",
    )
    db.add(sub)
    await db.flush()
    return customer.id


async def create_checkout_session(
    db: AsyncSession,
    org_id: str,
    price_id: str,
    success_url: str,
    cancel_url: str,
    project_id: str | None = None,
) -> str:
    """Create a Stripe Checkout session and return the URL."""
    _init_stripe()
    customer_id = await get_or_create_customer(db, org_id)
    metadata = {"org_id": org_id}
    if project_id:
        metadata["project_id"] = project_id
    session = stripe.checkout.Session.create(
        customer=customer_id,
        mode="subscription",
        line_items=[{"price": price_id, "quantity": 1}],
        success_url=success_url,
        cancel_url=cancel_url,
        metadata=metadata,
        allow_promotion_codes=True,
    )
    return session.url


async def create_portal_session(db: AsyncSession, org_id: str, return_url: str) -> str:
    """Create a Stripe Customer Portal session and return the URL."""
    _init_stripe()
    customer_id = await get_or_create_customer(db, org_id)
    session = stripe.billing_portal.Session.create(
        customer=customer_id,
        return_url=return_url,
    )
    return session.url
