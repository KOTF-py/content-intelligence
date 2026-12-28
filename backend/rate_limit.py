"""Rate limiter instance and keying helpers shared across route modules."""

import hashlib
import hmac

from slowapi import Limiter
from slowapi.util import get_remote_address

from config import settings


def _token_fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]


def csip_rate_limit_key(request) -> str:
    """Prefer authenticated CSIP subject keys, with IP fallback.

    SlowAPI checks route limits after FastAPI dependencies run, so verified auth
    dependencies can set ``request.state.csip_rate_limit_subject``. Header-only
    fallbacks keep limits scoped before auth failures and avoid external Clerk
    calls inside the limiter key function.
    """
    state_subject = getattr(getattr(request, "state", None), "csip_rate_limit_subject", None)
    if state_subject:
        return state_subject

    x_api_key = request.headers.get("x-api-key") or ""
    if (
        settings.api_token
        and settings.api_token_org_id
        and hmac.compare_digest(x_api_key, settings.api_token)
    ):
        return f"api:{settings.api_token_org_id}:{settings.api_token_user_id or 'api'}"

    authorization = request.headers.get("authorization") or ""
    if authorization.startswith("Bearer "):
        token = authorization.removeprefix("Bearer ").strip()
        if token:
            return f"bearer:{_token_fingerprint(token)}"

    if settings.allow_anonymous_auth:
        return f"anonymous:default:{settings.anonymous_role}"

    remote = get_remote_address(request) or "unknown"
    return f"ip:{remote}"


def rate_limit_storage_health() -> dict:
    """Return a credential-safe readiness summary for the limiter backend."""
    if not settings.rate_limit_enabled:
        return {
            "ready": True,
            "critical": False,
            "status": "disabled",
            "value": {"enabled": False, "storage": "disabled"},
        }

    if not settings.rate_limit_storage_url:
        return {
            "ready": True,
            "critical": False,
            "status": "local_process",
            "detail": "Using process-local in-memory counters",
            "value": {"enabled": True, "storage": "memory"},
        }

    scheme = settings.rate_limit_storage_url.split(":", 1)[0]
    try:
        ready = bool(limiter._storage.check())
    except Exception as exc:  # noqa: BLE001  Report rate limit provider availability
        return {
            "ready": False,
            "critical": True,
            "status": "unavailable",
            "detail": type(exc).__name__,
            "value": {"enabled": True, "storage": scheme},
        }

    return {
        "ready": ready,
        "critical": True,
        "status": "ready" if ready else "unavailable",
        "detail": None if ready else "Limiter storage health check failed",
        "value": {"enabled": True, "storage": scheme},
    }


limiter = Limiter(
    key_func=csip_rate_limit_key,
    storage_uri=settings.rate_limit_storage_url or None,
    key_prefix=settings.rate_limit_key_prefix,
    enabled=settings.rate_limit_enabled,
)
