"""FastAPI dependency injection: auth, database, stores."""

import hmac
import logging

import httpx
from fastapi import Depends, Header, HTTPException, Request

from config import settings

logger = logging.getLogger(__name__)

ROLE_ORDER = {
    "viewer": 0,
    "contributor": 1,
    "editor": 2,
    "admin": 3,
    "owner": 4,
}

ROLE_ALIASES = {
    "guest": "viewer",
    "read_only": "viewer",
    "readonly": "viewer",
    "org:viewer": "viewer",
    "commenter": "contributor",
    "member": "editor",
    "org:member": "editor",
    "maintainer": "editor",
    "org:editor": "editor",
    "administrator": "admin",
    "org:admin": "admin",
    "billing_admin": "admin",
    "org:owner": "owner",
}


def normalize_role(value: str | None, default: str = "viewer") -> str:
    """Normalize app/Clerk role labels into CSIP's small role hierarchy."""
    raw = (value or default or "viewer").strip().lower()
    role = ROLE_ALIASES.get(raw, raw)
    if role not in ROLE_ORDER:
        logger.warning("Unknown auth role %r; falling back to viewer", value)
        return "viewer"
    return role


def _metadata_role(metadata: object) -> str | None:
    if not isinstance(metadata, dict):
        return None
    for key in ("csip_role", "role", "org_role"):
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def _role_from_clerk_payload(payload: dict) -> str:
    for key in ("csip_role", "org_role", "role"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return normalize_role(value, settings.default_auth_role)

    for key in ("public_metadata", "private_metadata", "metadata"):
        value = _metadata_role(payload.get(key))
        if value:
            return normalize_role(value, settings.default_auth_role)

    return normalize_role(settings.default_auth_role, "viewer")


def _has_role(role: str, minimum_role: str) -> bool:
    return ROLE_ORDER[normalize_role(role)] >= ROLE_ORDER[normalize_role(minimum_role)]


def _tag_rate_limit_subject(request: Request, subject: dict, auth_type: str) -> None:
    request.state.csip_rate_limit_subject = (
        f"{auth_type}:{subject.get('org_id', 'unknown')}:{subject.get('user_id', 'unknown')}"
    )


def _build_clerk_request(request: Request) -> httpx.Request:
    return httpx.Request(
        method=request.method,
        url=str(request.url),
        headers=dict(request.headers.items()),
    )


def _verify_clerk_request(request: Request) -> dict:
    from clerk_backend_api import Clerk
    from clerk_backend_api.security.types import AuthenticateRequestOptions

    if not settings.clerk_secret_key:
        raise HTTPException(status_code=401, detail="Clerk authentication is not configured")

    options_kwargs = {}
    if settings.clerk_authorized_parties_list:
        options_kwargs["authorized_parties"] = settings.clerk_authorized_parties_list
    if settings.clerk_audience:
        options_kwargs["audience"] = settings.clerk_audience

    clerk = Clerk(bearer_auth=settings.clerk_secret_key)
    request_state = clerk.authenticate_request(
        _build_clerk_request(request),
        AuthenticateRequestOptions(**options_kwargs),
    )

    if not request_state.is_signed_in:
        reason = getattr(request_state, "reason", "unknown")
        logger.warning("Clerk request rejected: %s", reason)
        raise HTTPException(status_code=401, detail="Invalid or missing Clerk session")

    payload = request_state.payload or {}
    user_id = payload.get("sub") or payload.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid or missing Clerk session")

    org_id = payload.get("org_id") or f"user_{user_id}"
    return {"org_id": org_id, "user_id": user_id, "role": _role_from_clerk_payload(payload)}


def _resolve_api_token_subject() -> dict | None:
    if not settings.api_token:
        return None

    if not settings.api_token_org_id:
        logger.warning(
            "CSIP_API_TOKEN is configured but CSIP_API_TOKEN_ORG_ID is missing; "
            "X-API-Key authentication is disabled until org context is set."
        )
        return None

    user_id = settings.api_token_user_id or "api"
    return {
        "org_id": settings.api_token_org_id,
        "user_id": user_id,
        "role": normalize_role(settings.api_token_role, "owner"),
    }


async def verify_auth(
    request: Request,
    authorization: str | None = Header(None),
    x_api_key: str | None = Header(None, alias="X-API-Key"),
):
    """Verify request authentication via Bearer token or API key.

    In production with Clerk, the frontend sends a Bearer JWT.
    For API-only access, an X-API-Key header is accepted.
    Returns the org_id extracted from the token or a default.
    """
    if settings.local_auth:
        from api.routes_local import current_account
        account = await current_account(request)
        subject = {"user_id": account.id, "org_id": account.org_id, "role": account.role}
        _tag_rate_limit_subject(request, subject, "local")
        return subject
    api_token_subject = _resolve_api_token_subject()
    if api_token_subject and hmac.compare_digest(x_api_key or "", settings.api_token or ""):
        _tag_rate_limit_subject(request, api_token_subject, "api")
        return api_token_subject

    if authorization and authorization.startswith("Bearer ") and settings.clerk_secret_key:
        subject = _verify_clerk_request(request)
        _tag_rate_limit_subject(request, subject, "clerk")
        return subject

    if settings.allow_anonymous_auth:
        # NOTE: All anonymous users share the "default" tenant. Data created by
        # one anonymous session is visible to every other anonymous session.
        # This is acceptable for local/dev use; disable allow_anonymous_auth in production.
        subject = {
            "org_id": "default",
            "user_id": "anonymous",
            "role": normalize_role(settings.anonymous_role, "owner"),
        }
        _tag_rate_limit_subject(request, subject, "anonymous")
        return subject

    raise HTTPException(status_code=401, detail="Invalid or missing credentials")


async def get_current_org(auth: dict = Depends(verify_auth)) -> str:
    return auth["org_id"]


async def get_current_user(auth: dict = Depends(verify_auth)) -> str:
    return auth["user_id"]


async def get_current_actor(auth: dict = Depends(verify_auth)) -> dict:
    return {
        "org_id": auth["org_id"],
        "user_id": auth["user_id"],
        "role": normalize_role(auth.get("role"), settings.default_auth_role),
    }


async def require_generation_provider(db):
    from services.generation import active_choice

    if await active_choice(db) == "off":
        raise HTTPException(503, "AI generation is off. Ask the workspace owner to choose a provider in Settings.")


def require_role(minimum_role: str):
    async def _dependency(actor: dict = Depends(get_current_actor)) -> dict:
        role = normalize_role(actor.get("role"), settings.default_auth_role)
        if not _has_role(role, minimum_role):
            raise HTTPException(
                status_code=403,
                detail=f"{minimum_role} role required",
            )
        actor["role"] = role
        return actor

    return _dependency
