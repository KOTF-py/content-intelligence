"""Project-bound marketing accounts. No credentials in API responses or URLs."""

import asyncio
import secrets
from datetime import timedelta
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_current_actor
from api.project_access import require_project_access, role_allows
from config import settings
from models.domain import Domain
from models.marketing import MarketingFlow, MarketingLink
from services import marketing_sync as sync
from services.marketing_data import origin
from storage.postgres import get_db
from utils.time import utc_now

router = APIRouter(prefix="/marketing", tags=["marketing"])
Provider = Literal["gsc", "ga4", "wordpress"]


def stamp(value):
    return value.isoformat() + "Z" if value else None


def require_identity(actor):
    if actor["user_id"] == "anonymous":
        raise HTTPException(403, "Sign in to use connected accounts.")


@router.get("/{project_id}")
async def status(
    project_id: UUID,
    response: Response,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    require_identity(actor)
    project = str(project_id)
    access = await require_project_access(project, actor, db)
    admin = role_allows(access.role, "admin")
    response.headers["Cache-Control"] = "private, no-store"
    rows = (
        await db.execute(
            select(MarketingLink).where(MarketingLink.project_id == project)
        )
    ).scalars()
    domains = (await db.execute(select(Domain.url).where(Domain.project_id == project))).scalars()
    project_sites = sorted({"https://" + urlsplit(url).hostname for url in domains if urlsplit(url).hostname})
    links = {}
    for link in rows:
        links[link.provider] = {
            "target": link.target,
            "site": link.site,
            "enabled": link.enabled,
            "error": link.error,
            "reconnect": link.error in (sync.RECONNECT, sync.MISMATCH),
            "streamMismatch": link.provider == "ga4" and link.error == sync.MISMATCH,
            "syncing": bool(link.lease and link.next_sync > utc_now()),
            "synced": stamp(link.synced_at),
            "next": stamp(link.next_sync) if link.enabled and not link.lease else None,
            "data": link.snapshot,
        }
    return {
        "admin": admin,
        "projectSites": project_sites,
        "google": sync.google_ready(),
        "sites": sync.sites() if admin and sync.key_ready() else [],
        "scheduler": bool(settings.connector_scheduler and sync.key_ready()),
        "links": links,
    }


async def payload(request):
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415, "JSON required.")
    try:
        if len(await request.body()) > 16384:
            raise HTTPException(413, "Request too large.")
        data = await request.json()
        if not isinstance(data, dict) or not all(
            isinstance(v, str) for v in data.values()
        ):
            raise ValueError
        return data
    except (ValueError, RecursionError):
        raise HTTPException(400, "Invalid connection request.") from None


def pending(project, provider, actor, value):
    ticket = secrets.token_urlsafe(32)
    return MarketingFlow(
        id=ticket,
        project_id=project,
        provider=provider,
        actor=actor,
        expires=utc_now() + timedelta(minutes=10),
        sealed=sync.seal([ticket, project, provider, actor], value),
    )


async def consume(db, ticket, project, provider, actor):
    result = await db.execute(
        delete(MarketingFlow)
        .where(
            MarketingFlow.id == ticket,
            MarketingFlow.project_id == project,
            MarketingFlow.actor == actor,
            MarketingFlow.provider == provider,
            MarketingFlow.expires > utc_now(),
        )
        .returning(MarketingFlow.sealed)
    )
    sealed = result.scalar_one_or_none()
    await db.commit()
    if not sealed:
        raise HTTPException(400, "This connection request expired. Start again.")
    return sync.unseal([ticket, project, provider, actor], sealed)


@router.post("/{project_id}/{provider}/{action}")
async def change(
    project_id: UUID,
    provider: Provider,
    action: Literal[
        "start", "exchange", "streams", "connect", "refresh", "pause", "resume", "disconnect"
    ],
    request: Request,
    response: Response,
    actor: dict = Depends(get_current_actor),
    db: AsyncSession = Depends(get_db),
):
    require_identity(actor)
    project, user = str(project_id), actor["user_id"]
    await require_project_access(project, actor, db, minimum_role="admin")
    response.headers["Cache-Control"] = "private, no-store"
    if action in ("pause", "resume", "refresh", "disconnect"):
        link = await db.get(MarketingLink, (project, provider), with_for_update=True)
        if not link:
            raise HTTPException(404, "Account is not connected.")
        if action == "disconnect":
            await db.delete(link)
            await db.execute(
                delete(MarketingFlow).where(
                    MarketingFlow.project_id == project,
                    MarketingFlow.provider == provider,
                )
            )
        elif action == "pause":
            link.enabled = False
            link.lease = None
        else:
            if link.error in (sync.RECONNECT, sync.MISMATCH):
                raise HTTPException(409, link.error)
            if link.lease and link.next_sync > utc_now():
                raise HTTPException(409, "A sync is already running.")
            link.enabled, link.next_sync, link.lease, link.error = (
                True,
                utc_now(),
                None,
                None,
            )
        await db.commit()
        return {"ok": True}

    if not sync.key_ready() or (provider != "wordpress" and not sync.google_ready()):
        raise HTTPException(503, "Configure the private connector settings first.")
    data = await payload(request)
    try:
        if provider == "wordpress":
            if action != "connect":
                raise HTTPException(400, "Use a WordPress application password.")
            site = target = origin(data["site"])
            auth = {
                "username": data["username"].strip(),
                "password": data["password"].strip(),
            }
            if not all(auth.values()) or ":" in auth["username"]:
                raise ValueError
            await db.commit()
            await asyncio.to_thread(sync.check_wordpress, site, **auth)
        elif action == "streams":
            if provider != "ga4":
                raise ValueError
            ticket = data["ticket"]
            flow = await db.get(MarketingFlow, ticket)
            if (not flow or flow.expires <= utc_now() or flow.project_id != project
                    or flow.actor != user or flow.provider != provider):
                raise HTTPException(400, "Property selection expired. Start again.")
            fields = sync.unseal([ticket, project, provider, user], flow.sealed)
            if data["target"] not in fields["choices"]:
                raise ValueError
            await db.commit()
            sites = await asyncio.to_thread(sync.preview_streams, data["target"], fields["refresh"])
            return {"sites": sites}
        elif action == "start":
            verifier = secrets.token_urlsafe(64)
            flow = pending(project, provider, user, {"verifier": verifier})
            db.add(flow)
            await db.commit()
            return {
                "url": sync.authorization_url(provider, flow.id, verifier),
                "state": flow.id,
            }
        elif action == "exchange":
            fields = await consume(db, data["state"], project, provider, user)
            result = await asyncio.to_thread(
                sync.exchange, provider, data["code"], fields["verifier"]
            )
            flow = pending(project, provider, user, result)
            db.add(flow)
            await db.commit()
            return {"ticket": flow.id, "choices": result["choices"]}
        else:
            fields = await consume(db, data["ticket"], project, provider, user)
            target = data["target"]
            if target not in fields["choices"]:
                raise ValueError
            site = origin(data["site"]) if provider == "ga4" else ""
            auth = {"refresh": fields["refresh"]}
            if provider == "ga4":
                auth["propertyName"] = fields.get("propertyNames", {}).get(target, "")
        candidate = MarketingLink(
            project_id=project, provider=provider, target=target, site=site, next_sync=utc_now()
        )
        candidate.credential = sync.seal(sync.binding(candidate), auth)
        replace = "replace" in data
        if replace and provider == "wordpress":
            raise ValueError
        if (
            provider == "ga4"
            and not replace
            and site not in await asyncio.to_thread(sync.preview_streams, target, auth["refresh"])
        ):
            raise sync.StreamMismatch
        if replace:
            # Never discard the previous connection before its replacement returns a valid report.
            candidate.snapshot, candidate.credential = await asyncio.to_thread(sync.fetch, candidate)
            candidate.synced_at = utc_now()
            candidate.next_sync = candidate.synced_at + timedelta(days=1)
        await require_project_access(project, actor, db, minimum_role="admin")
        link = await db.get(MarketingLink, (project, provider), with_for_update=True)
        if replace:
            if not link or link.target != data["replace"] or link.site != data.get("previousSite"):
                raise HTTPException(409, "Connection changed. Refresh the project.")
            link.target, link.site = target, site
            link.enabled, link.error, link.lease, link.failures = True, None, None, 0
            link.credential, link.snapshot = candidate.credential, candidate.snapshot
            link.next_sync, link.synced_at = candidate.next_sync, candidate.synced_at
        elif link:
            raise HTTPException(409, "Connection changed. Refresh the project.")
        else:
            db.add(candidate)
        await db.commit()
        return {"ok": True}
    except sync.StreamMismatch:
        raise HTTPException(422, sync.MISMATCH) from None
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Connection changed. Refresh the project.") from None
    except (
        ValueError,
        InvalidToken,
        KeyError,
        TypeError,
        AttributeError,
        PermissionError,
        httpx.HTTPError,
    ):
        raise HTTPException(
            400,
            "Could not verify access. Check the property, account permissions and site.",
        ) from None
