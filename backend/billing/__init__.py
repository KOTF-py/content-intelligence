"""CSIP billing module — optional Stripe integration."""

from config import settings


def billing_enabled() -> bool:
    return settings.billing_enabled


def billing_mode() -> str:
    return settings.billing_mode
