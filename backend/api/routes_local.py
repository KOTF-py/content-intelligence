"""Built-in authentication for one private workspace. No public registration."""

import asyncio
import hashlib
import hmac
import json
import re
import secrets
from datetime import timedelta
from uuid import uuid4

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pwdlib import PasswordHash
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from config import settings
from models.domain import Domain, Project
from models.local_auth import LocalAccount, LocalSession
from rate_limit import limiter
from services import generation
from services.marketing_data import origin
from storage.postgres import AsyncSessionLocal
from utils.time import utc_now
from utils.url import canonical_site_url

router = APIRouter(prefix="/account", tags=["Workspace"])
passwords = PasswordHash.recommended()
slots = asyncio.Semaphore(2)
LIFETIME = 12 * 3600


def digest(value: str):
    return hashlib.sha256(value.encode()).hexdigest()


def cookie_name():
    return (
        "__Host-csip" if settings.public_origin.startswith("https:") else "csip_local"
    )


async def current_account(request: Request):
    token = request.cookies.get(cookie_name())
    if token and len(token) < 128:
        async with AsyncSessionLocal() as db:
            account = await db.scalar(
                select(LocalAccount)
                .join(LocalSession)
                .where(
                    LocalSession.digest == digest(token),
                    LocalSession.expires > utc_now(),
                    LocalAccount.password_hash.is_not(None),
                )
            )
            if account:
                return account
    raise HTTPException(401, "Please sign in again.")


async def fields(request):
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415, "Expected a JSON form.")
    try:
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > 8192:
                raise HTTPException(413, "Form too large.")
            body.extend(part)
        data = json.loads(body)
        if not isinstance(data, dict) or not all(
            isinstance(s, str) for s in data.values()
        ):
            raise ValueError
        return data
    except (ValueError, RecursionError):
        raise HTTPException(400, "Invalid form.") from None


def email_for(data):
    email = data.get("email", "").strip().lower()
    if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(400, "Enter a valid email address.")
    return email


async def profile(account, db=None):
    choice = (
        generation.resolve(account.generation)
        if account.role == "owner"
        else await generation.active_choice(db)
    )
    return {
        "email": account.email,
        "role": account.role,
        "workspace": account.workspace,
        "ai": choice != "off",
        "generation": choice,
        "cloud": generation.cloud_ready(),
        "local_embeddings": generation.local_embeddings(),
    }


async def require_owner(request):
    if (await current_account(request)).role != "owner":
        raise HTTPException(403, "Only the owner can change generation settings.")


@router.get("/models")
@limiter.limit("30/minute")
async def models(request: Request, response: Response):
    await require_owner(request)
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return {"models": await generation.local_models()}
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(
            503,
            "Cannot reach Ollama. Start Ollama on the server running Content Intelligence and refresh the list.",
        ) from None


@router.post("/generation")
@limiter.limit("10/minute")
async def configure_generation(request: Request, response: Response):
    await require_owner(request)
    data = await fields(request)
    choice = data.get("choice", "")
    if generation.resolve(choice) != choice:
        raise HTTPException(400, "That generation option is unavailable.")
    if choice.startswith("ollama:"):
        try:
            async with asyncio.timeout(settings.llm_request_timeout_seconds):
                model = choice[7:]
                if model not in await generation.local_models():
                    raise ValueError
                result = await generation.local_chat(
                    model,
                    "Return a JSON object with a single key named status.",
                    'Return exactly {"status":"ready"}',
                    64,
                )
                if json.loads(result) != {"status": "ready"}:
                    raise ValueError
        except (
            httpx.HTTPError,
            TimeoutError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
        ):
            raise HTTPException(
                503,
                "Local model test failed. Check Ollama and choose a local chat model that supports JSON. Nothing changed.",
            ) from None
    async with AsyncSessionLocal() as db:
        owner = await db.get(LocalAccount, "owner", with_for_update=True)
        owner.generation = choice
        await db.commit()
        response.headers["Cache-Control"] = "private, no-store"
        return {"account": await profile(owner)}


@router.get("")
async def status(request: Request, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return {"account": await profile(await current_account(request))}
    except HTTPException as error:
        if error.status_code != 401:
            raise
    async with AsyncSessionLocal() as db:
        return {"setup": await db.get(LocalAccount, "owner") is None}


async def new_hash(password):
    if not 15 <= len(password) <= 256 or len(password.strip()) < 15:
        raise HTTPException(400, "Use a passphrase of 15 to 256 characters.")
    async with slots:
        return await asyncio.to_thread(passwords.hash, password)


@router.post("/session")
@limiter.limit("12/minute")
async def start(request: Request, response: Response):
    data = await fields(request)
    action = data.get("action")
    email = email_for(data)
    password = data.get("password", "")
    code = digest(data.get("code", "").strip())
    now = utc_now()
    rejected = HTTPException(401, "Check your email, password or one-time code.")
    async with AsyncSessionLocal() as db:
        if action == "setup":
            if not hmac.compare_digest(code, settings.setup_digest) or await db.get(
                LocalAccount, "owner"
            ):
                raise rejected
            workspace = data.get("workspace", "").strip()
            if not 1 <= len(workspace) <= 120:
                raise HTTPException(400, "Enter a workspace name.")
            site = data.get("site", "").strip()
            try:
                site = (
                    origin(site if "://" in site else "https://" + site) if site else ""
                )
            except ValueError:
                raise HTTPException(
                    400, "Use a domain such as example.com without a path."
                ) from None
            account = LocalAccount(
                id="owner",
                org_id="local-" + uuid4().hex,
                email=email,
                workspace=workspace,
                password_hash=await new_hash(password),
                role="owner",
            )
            project = Project(
                id=str(uuid4()),
                org_id=account.org_id,
                name=workspace,
                description="First content review",
            )
            db.add_all([account, project])
            if site:
                db.add(Domain(project_id=project.id, url=canonical_site_url(site)))
        elif action in ("login", "accept"):
            account = await db.scalar(
                select(LocalAccount)
                .where(LocalAccount.email == email)
                .with_for_update()
            )
            if action == "accept":
                if (
                    not account
                    or not account.invite_until
                    or account.invite_until <= now
                    or not hmac.compare_digest(account.invitation or "", code)
                ):
                    raise rejected
                account.password_hash = await new_hash(password)
                account.invitation = account.invite_until = None
            else:
                async with slots:
                    if not account or not account.password_hash:
                        await asyncio.to_thread(passwords.hash, "invalid")
                        raise rejected
                    if not await asyncio.to_thread(
                        passwords.verify, password, account.password_hash
                    ):
                        raise rejected
        else:
            raise HTTPException(400, "Choose a sign-in method.")
        token = secrets.token_urlsafe(32)
        try:
            await db.flush()
            await db.execute(delete(LocalSession).where(LocalSession.expires <= now))
            db.add(
                LocalSession(
                    digest=digest(token),
                    account_id=account.id,
                    expires=now + timedelta(seconds=LIFETIME),
                )
            )
            await db.commit()
        except IntegrityError:
            await db.rollback()
            raise HTTPException(
                409, "The workspace changed. Reload to sign in."
            ) from None
        response.set_cookie(
            cookie_name(),
            token,
            httponly=True,
            secure=settings.public_origin.startswith("https:"),
            samesite="lax",
            path="/",
            max_age=LIFETIME,
        )
        response.headers["Cache-Control"] = "private, no-store"
        return {"account": await profile(account, db)}


@router.post("/logout")
async def logout(request: Request, response: Response):
    async with AsyncSessionLocal() as db:
        await db.execute(
            delete(LocalSession).where(
                LocalSession.digest == digest(request.cookies.get(cookie_name(), ""))
            )
        )
        await db.commit()
    response.delete_cookie(
        cookie_name(),
        path="/",
        secure=settings.public_origin.startswith("https:"),
        httponly=True,
        samesite="lax",
    )
    return {"ok": True}


@router.post("/password")
@limiter.limit("6/minute")
async def password_change(request: Request, response: Response):
    subject = await current_account(request)
    data = await fields(request)
    async with AsyncSessionLocal() as db:
        account = await db.get(LocalAccount, subject.id, with_for_update=True)
        async with slots:
            if (
                not account
                or not account.password_hash
                or not await asyncio.to_thread(
                    passwords.verify, data.get("current", ""), account.password_hash
                )
            ):
                raise HTTPException(401, "Current password is incorrect.")
        account.password_hash = await new_hash(data.get("password", ""))
        await db.execute(
            delete(LocalSession).where(LocalSession.account_id == account.id)
        )
        await db.commit()
    return await logout(request, response)


@router.get("/team")
async def team(request: Request, response: Response):
    if (await current_account(request)).role != "owner":
        raise HTTPException(403, "Owner access required.")
    response.headers["Cache-Control"] = "private, no-store"
    async with AsyncSessionLocal() as db:
        members = (
            await db.scalars(select(LocalAccount).where(LocalAccount.role != "owner"))
        ).all()
        return [
            {
                "email": m.email,
                "role": m.role,
                "state": "Active"
                if m.password_hash
                else "Invited"
                if m.invite_until and m.invite_until > utc_now()
                else "Inactive",
            }
            for m in members
        ]


@router.post("/team")
async def update_team(request: Request, response: Response):
    owner = await current_account(request)
    if owner.role != "owner":
        raise HTTPException(403, "Owner access required.")
    data = await fields(request)
    email = email_for(data)
    role = data.get("role", "viewer")
    action = data.get("action")
    if (
        email == owner.email
        or role not in ("viewer", "editor", "admin")
        or action not in ("invite", "disable")
    ):
        raise HTTPException(400, "Choose a team member and a valid role.")
    response.headers["Cache-Control"] = "private, no-store"
    async with AsyncSessionLocal() as db:
        member = await db.scalar(
            select(LocalAccount).where(LocalAccount.email == email).with_for_update()
        )
        code = None
        if action == "disable":
            if not member:
                raise HTTPException(404, "Unknown member.")
            await db.execute(
                delete(LocalSession).where(LocalSession.account_id == member.id)
            )
            member.password_hash = member.invitation = member.invite_until = None
        else:
            if member and member.password_hash:
                raise HTTPException(
                    409, "Disable this account before inviting it again."
                )
            if not member:
                member = LocalAccount(
                    email=email,
                    org_id=owner.org_id,
                    workspace=owner.workspace,
                    id=uuid4().hex,
                )
                db.add(member)
            member.role = role
            code = secrets.token_urlsafe(24)
            member.invitation = digest(code)
            member.invite_until = utc_now() + timedelta(hours=24)
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            raise HTTPException(409, "Team changed. Refresh and retry.") from None
        return {"code": code}
