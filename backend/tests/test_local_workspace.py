"""Exercise cookie auth, bootstrap and revocation without a hosted identity service."""

import hashlib
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api import routes_local
from api.deps import get_current_actor, require_generation_provider
from config import settings
from models import (  # noqa: F401
    audit,
    billing,
    competitor,
    gap,
    marketing,
    ontology,
    strategy,
    task_run,
)
from models.domain import Base, Domain, Project
from models.local_auth import LocalAccount, LocalSession
from rate_limit import limiter
from services import generation
from utils import llm_client

BASE = "https://workspace.example"
PASSWORD = "A private test phrase 8394"
DATA = {
    "email": "owner@example.org",
    "workspace": "Editorial",
    "site": "example.org",
    "password": PASSWORD,
    "action": "setup",
    "code": "example-install",
}


@pytest_asyncio.fixture
async def workspace(tmp_path, monkeypatch):
    engine = create_async_engine(
        "sqlite+aiosqlite:///" + (tmp_path / "local.db").as_posix()
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda c: Base.metadata.create_all(
                c,
                tables=[
                    m.__table__ for m in (LocalAccount, LocalSession, Project, Domain)
                ],
            )
        )
    monkeypatch.setattr(routes_local, "AsyncSessionLocal", factory)
    monkeypatch.setattr("storage.postgres.AsyncSessionLocal", factory)
    monkeypatch.setattr(settings, "public_origin", BASE)
    monkeypatch.setattr(
        settings, "setup_digest", hashlib.sha256(DATA["code"].encode()).hexdigest()
    )
    monkeypatch.setattr(settings, "local_auth", True)
    monkeypatch.setattr(limiter, "enabled", False)
    app = FastAPI()
    app.include_router(routes_local.router)

    @app.get("/me")
    async def me(actor: dict = Depends(get_current_actor)):
        return actor

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=BASE
    ) as client:
        yield client, factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_bootstrap_and_logout(workspace):
    client, factory = workspace
    assert (await client.get("/me")).status_code == 401
    assert (await client.get("/account")).json() == {"setup": True}
    for invalid in [
        {"code": "other"},
        {"site": "https://a.com/path"},
        {"password": "short"},
    ]:
        assert (
            await client.post("/account/session", json=DATA | invalid)
        ).status_code >= 400
    result = await client.post("/account/session", json=DATA)
    assert result.status_code == 200
    assert PASSWORD not in result.text
    cookie = result.headers["set-cookie"].lower()
    assert all(
        x in cookie for x in ["httponly", "secure", "samesite=lax", "__host-csip"]
    )
    token = client.cookies.get("__Host-csip")
    assert (await client.get("/me")).json()["role"] == "owner"
    assert (await client.post("/account/session", json=DATA)).status_code == 401
    async with factory() as db:
        user = await db.get(LocalAccount, "owner")
        assert user.password_hash.startswith("$argon2id$")
        assert await db.get(LocalSession, routes_local.digest(token))
        assert not await db.get(LocalSession, token)
        assert (await db.scalar(select(Project))).org_id == user.org_id
        assert (await db.scalar(select(Domain))).url.startswith("https://example.org")
    await client.post("/account/logout")
    client.cookies.set("__Host-csip", token)
    assert (await client.get("/me")).status_code == 401


@pytest.mark.asyncio
async def test_membership_revokes_existing_sessions(workspace):
    client, _ = workspace
    await client.post("/account/session", json=DATA)
    owner = client.cookies.get("__Host-csip")
    invite = {
        "email": uuid4().hex + "@example.org",
        "role": "viewer",
        "action": "invite",
    }
    assert (
        await client.post("/account/team", json=invite | {"role": "owner"})
    ).status_code == 400
    code = (await client.post("/account/team", json=invite)).json()["code"]
    client.cookies.clear()
    accept = invite | {"action": "accept", "code": code, "password": PASSWORD}
    assert (await client.post("/account/session", json=accept)).status_code == 200
    assert (await client.post("/account/session", json=accept)).status_code == 401
    assert (await client.get("/me")).json()["role"] == "viewer"
    assert (await client.get("/account/models")).status_code == 403
    assert (
        await client.post("/account/generation", json={"choice": "off"})
    ).status_code == 403
    assert (await client.get("/account/team")).status_code == 403
    member = client.cookies.get("__Host-csip")
    client.cookies.clear()
    client.cookies.set("__Host-csip", owner)
    assert (
        await client.post("/account/team", json=invite | {"action": "disable"})
    ).status_code == 200
    client.cookies.clear()
    client.cookies.set("__Host-csip", member)
    assert (await client.get("/me")).status_code == 401
    assert (
        await client.post("/account/session", json=accept | {"action": "login"})
    ).status_code == 401


@pytest.mark.asyncio
async def test_password_change_ends_sessions(workspace):
    client, _ = workspace
    await client.post("/account/session", json=DATA)
    login = DATA | {"action": "login"}
    assert (await client.post("/account/session", json=login)).status_code == 200
    assert (
        await client.post(
            "/account/password",
            json={"current": PASSWORD, "password": PASSWORD + "new"},
        )
    ).status_code == 200
    assert (await client.get("/me")).status_code == 401
    assert (await client.post("/account/session", json=login)).status_code == 401
    assert (
        await client.post(
            "/account/session", json=login | {"password": PASSWORD + "new"}
        )
    ).status_code == 200


@pytest.mark.asyncio
async def test_disabled_generation_does_not_queue_work(workspace, monkeypatch):
    client, factory = workspace
    await client.post("/account/session", json=DATA)
    monkeypatch.setattr(settings, "local_auth", True)
    monkeypatch.setattr(settings, "openai_api_key", None)
    monkeypatch.setattr(settings, "anthropic_api_key", None)
    with pytest.raises(HTTPException) as error:
        async with factory() as db:
            await require_generation_provider(db)
    assert error.value.status_code == 503
    monkeypatch.setattr(settings, "openai_api_key", "test-only")
    async with factory() as db:
        await require_generation_provider(db)


@pytest.mark.asyncio
async def test_local_generation_is_persistent_and_never_uses_cloud(
    workspace, monkeypatch
):
    client, factory = workspace
    monkeypatch.setattr(settings, "openai_api_key", "test-only")
    monkeypatch.setattr(settings, "allow_anthropic_fallback_llm", True)
    monkeypatch.setattr(settings, "anthropic_api_key", "test-only")

    async def cloud(*args, **kwargs):
        pytest.fail("Cloud provider should never run")

    async def models():
        return ["example:4b"]

    async def chat(model, system, prompt, max_tokens):
        assert model == "example:4b"
        return '{"status":"ready"}' if max_tokens == 64 else '{"summary":"private"}'

    monkeypatch.setattr(generation, "local_models", models)
    monkeypatch.setattr(generation, "local_chat", chat)
    monkeypatch.setattr(llm_client, "_call_openai", cloud)
    monkeypatch.setattr(llm_client, "_call_anthropic", cloud)
    assert (await client.get("/account/models")).status_code == 401
    await client.post("/account/session", json=DATA)
    url = "/account/generation"
    for bad in ["ollama:example:cloud", "ollama:http://external:4b", "fake", ""]:
        assert (await client.post(url, json={"choice": bad})).status_code == 400
    assert (
        await client.post(url, json={"choice": "ollama:missing:1b"})
    ).status_code == 503
    assert await generation.active_choice() == "cloud"
    choice = {"choice": "ollama:example:4b"}
    response = await client.post(url, json=choice)
    assert response.status_code == 200 and "test-only" not in response.text
    assert (await client.get("/account")).json()["account"]["generation"] == choice[
        "choice"
    ]
    async with factory() as db:
        await require_generation_provider(db)
    outcome = await llm_client.call_llm_with_attempts("test", "example", model="gpt-4o")
    assert outcome.provider == "ollama" and outcome.model == "example:4b"
    assert outcome.data == {"summary": "private"}

    async def broken(*args):
        raise ValueError("private response")

    monkeypatch.setattr(generation, "local_chat", broken)
    outcome = await llm_client.call_llm_with_attempts("test", "example")
    assert outcome.data is None and len(outcome.attempts) == 1
    assert outcome.attempts[0]["provider"] == "ollama"
    assert (await client.post(url, json={"choice": "off"})).status_code == 200
    assert await llm_client.call_llm("test", "example") is None
    response = await client.post(url, json=choice)
    assert response.status_code == 503 and "private response" not in response.text
    assert await generation.active_choice() == "off"
    monkeypatch.setattr(settings, "embedding_model", "text-embedding-3-small")
    assert (await client.post(url, json=choice)).status_code == 400


@pytest.mark.asyncio
async def test_ollama_rejects_remote_alias_before_sending_prompt(monkeypatch):
    def remote(req):
        assert req.url.path == "/api/show"
        assert b"private input" not in req.content
        return httpx.Response(
            200,
            json={
                "remote_host": "https://example.org",
                "model_info": {"name": "local"},
                "capabilities": ["completion"],
            },
        )

    monkeypatch.setattr(
        generation,
        "client",
        lambda: httpx.AsyncClient(
            base_url="http://127.0.0.1:11434", transport=httpx.MockTransport(remote)
        ),
    )
    with pytest.raises(ValueError, match="local completion"):
        await generation.local_chat("alias:latest", "test", "private input", 64)
