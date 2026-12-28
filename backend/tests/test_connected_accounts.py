import asyncio
import uuid
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import pytest_asyncio
from cryptography.fernet import Fernet
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api.deps import get_current_actor
from api.routes_marketing import router
from config import settings
from models import audit, billing, competitor, gap, ontology, strategy, task_run  # noqa: F401
from models.domain import Base, Domain, Project, ProjectMember
from models.marketing import MarketingFlow, MarketingLink
from services import marketing_sync as sync
from storage.postgres import get_db
from utils.time import utc_now

SITE = "https://relay.example"
PROJECT = str(uuid.uuid4())
URL = "/marketing/" + PROJECT
ADMIN = {"user_id": "operator", "org_id": "team", "role": "admin"}


def test_only_valid_origins_are_offered(monkeypatch):
    monkeypatch.setattr(settings, "wordpress_origins", f"http://invalid.example,{SITE}, {SITE}/")
    assert sync.sites() == [SITE]


def provider(req):
    host, path = req.url.host, req.url.path
    if host == "oauth2.googleapis.com":
        form = parse_qs(req.content.decode())
        if "code" in form:
            assert len(form["code_verifier"][0]) > 43
        else:
            assert form["refresh_token"] == ["refresh-fixture"]
        data = {
            "access_token": "access-fixture",
            "refresh_token": "refresh-fixture",
            "scope": " ".join(sync.SCOPES.values()),
        }
    elif host == "analyticsadmin.googleapis.com" and path.endswith("/dataStreams"):
        assert req.headers["authorization"] == "Bearer access-fixture"
        data = {"dataStreams": [{"type": "WEB_DATA_STREAM", "webStreamData": {"defaultUri": SITE + "/"}}]}
    elif host == "analyticsadmin.googleapis.com":
        data = {
            "accountSummaries": [
                {
                    "displayName": "Workspace",
                    "propertySummaries": [
                        {"property": "properties/123", "displayName": "Website"}
                    ],
                }
            ]
        }
    elif host == "analyticsdata.googleapis.com":
        data = {
            "dimensionHeaders": [{"name": "landingPage"}],
            "metricHeaders": [
                {"name": v}
                for v in ("sessions", "engagedSessions", "sessionKeyEventRate")
            ],
            "rowCount": 1,
            "rows": [
                {
                    "dimensionValues": [{"value": "/guide"}],
                    "metricValues": [
                        {"value": "200"},
                        {"value": "100"},
                        {"value": "0.05"},
                    ],
                }
            ],
        }
    elif host == "www.googleapis.com":
        if req.method == "GET":
            data = {
                "siteEntry": [{"siteUrl": SITE + "/", "permissionLevel": "siteOwner"}]
            }
        else:
            assert req.headers["authorization"] == "Bearer access-fixture"
            data = {
                "rows": [
                    {
                        "keys": ["migration", SITE + "/guide"],
                        "clicks": 2,
                        "impressions": 100,
                        "position": 7,
                    }
                ]
            }
    else:
        assert host == "relay.example" and req.headers["authorization"].startswith(
            "Basic "
        )
        if path.endswith("/me"):
            return httpx.Response(200, json={"id": 1})
        posts = path.endswith("/posts")
        return httpx.Response(
            200,
            headers={"X-WP-TotalPages": str(int(posts))},
            json=[{"link": SITE + "/guide", "modified_gmt": "2026-03-20T12:15:00"}]
            if posts
            else [],
        )
    return httpx.Response(200, json=data)


@pytest_asyncio.fixture
async def project(tmp_path, monkeypatch):
    engine = create_async_engine(
        "sqlite+aiosqlite:///" + (tmp_path / "test.sqlite").as_posix()
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda c: Base.metadata.create_all(
                c,
                tables=[
                    Project.__table__,
                    Domain.__table__,
                    ProjectMember.__table__,
                    MarketingFlow.__table__,
                    MarketingLink.__table__,
                ],
            )
        )
    async with factory() as db:
        db.add(Project(id=PROJECT, name="Example", org_id="team"))
        await db.commit()
    for name, value in [
        ("connector_key", Fernet.generate_key().decode()),
        ("google_client_id", "fixture"),
        ("google_client_secret", "test-only"),
        ("google_redirect_uri", "http://localhost:3012/search"),
        ("wordpress_origins", SITE),
    ]:
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(
        sync,
        "client",
        lambda **kw: httpx.Client(transport=httpx.MockTransport(provider), **kw),
    )
    app = FastAPI()
    app.include_router(router)

    async def session():
        async with factory() as db:
            yield db

    actor = ADMIN.copy()
    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_current_actor] = lambda: actor
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://csip"
    ) as api:
        yield api, factory, actor
    await engine.dispose()


async def google(api, provider):
    endpoint = URL + "/" + provider
    start = (await api.post(endpoint + "/start", json={})).json()
    args = parse_qs(urlsplit(start["url"]).query)
    assert args["access_type"] == ["offline"] and args["scope"] == [
        sync.SCOPES[provider]
    ]
    assert "code_challenge" in args and "test-only" not in start["url"]
    body = {"state": start["state"], "code": "fixture"}
    result = await api.post(endpoint + "/exchange", json=body)
    assert result.status_code == 200 and "refresh-fixture" not in result.text
    assert (await api.post(endpoint + "/exchange", json=body)).status_code == 400
    choices = result.json()
    return {
        "target": next(iter(choices["choices"])),
        "site": SITE,
        "ticket": choices["ticket"],
    }


@pytest.mark.asyncio
async def test_cleanup_without_provider_sync(project, monkeypatch):
    api, factory, _ = project
    monkeypatch.setattr(settings, "connector_scheduler", False)
    first = await google(api, "gsc")
    second = await google(api, "ga4")
    async with factory() as db:
        expired = await db.get(MarketingFlow, first["ticket"])
        expired.expires = utc_now() - timedelta(minutes=1)
        await db.commit()

    async def no_sync(*args):
        pytest.fail("A disabled scheduler must not contact a provider")

    async def stop_after_cycle(seconds):
        raise asyncio.CancelledError

    monkeypatch.setattr(sync, "sync_one", no_sync)
    monkeypatch.setattr(asyncio, "sleep", stop_after_cycle)
    with pytest.raises(asyncio.CancelledError):
        await sync.run_scheduler(factory)
    async with factory() as db:
        assert await db.get(MarketingFlow, first["ticket"]) is None
        assert await db.get(MarketingFlow, second["ticket"]) is not None


@pytest.mark.asyncio
async def test_connected_report_and_daily_schedule(project):
    api, factory, _ = project
    for p in ("ga4", "gsc"):
        result = await api.post(f"{URL}/{p}/connect", json=await google(api, p))
        assert result.status_code == 200
    wp = {"site": SITE, "username": "reader", "password": "private-fixture"}
    assert (await api.post(URL + "/wordpress/connect", json=wp)).status_code == 200
    async with factory() as db:
        fields = (await db.execute(select(MarketingLink.credential))).scalars().all()
        assert len(fields) == 3 and all("fixture" not in value for value in fields)
    for _ in range(3):
        assert await sync.sync_one(factory)
    assert not await sync.sync_one(factory)
    result = await api.get(URL)
    assert "fixture" not in result.text and "credential" not in result.text
    links = result.json()["links"]
    assert "migration" in links["gsc"]["data"]
    assert links["ga4"]["data"]["pages"][0]["sessions"] == 200
    assert links["wordpress"]["data"][0]["modified"] == "2026-03-20"
    now = utc_now()
    for item in links.values():
        assert item["synced"] and item["next"] > (now + timedelta(hours=23)).isoformat()
    async with factory() as db:
        link = await db.get(MarketingLink, (PROJECT, "ga4"))
        link.next_sync = now - timedelta(seconds=1)
        await db.commit()
    assert await sync.sync_one(factory)
    assert (await api.get(URL)).json()["links"]["ga4"]["synced"] > links["ga4"][
        "synced"
    ]


@pytest.mark.asyncio
async def test_actor_permissions_and_oauth_binding(project):
    api, _, actor = project
    flow = (await api.post(URL + "/gsc/start", json={})).json()
    actor["user_id"] = "other"
    assert (
        await api.post(
            URL + "/gsc/exchange", json={"state": flow["state"], "code": "x"}
        )
    ).status_code == 400
    actor["role"] = "viewer"
    assert (await api.post(URL + "/ga4/start", json={})).status_code == 403
    assert not (await api.get(URL)).json()["admin"]
    actor["org_id"] = "other"
    assert (await api.get(URL)).status_code == 404
    actor.update(ADMIN)
    actor["user_id"] = "anonymous"
    assert (await api.get(URL)).status_code == 403


@pytest.mark.asyncio
async def test_wordpress_origin_and_google_selection(project):
    api, _, _ = project
    wp = {
        "site": "https://other.invalid",
        "username": "reader",
        "password": "private-fixture",
    }
    result = await api.post(URL + "/wordpress/connect", json=wp)
    assert result.status_code == 400 and "private-fixture" not in result.text
    auth = await google(api, "ga4")
    auth["target"] = "987"
    assert (await api.post(URL + "/ga4/connect", json=auth)).status_code == 400


@pytest.mark.asyncio
async def test_controls_and_last_good_snapshot(project, monkeypatch):
    api, factory, _ = project
    path = URL + "/gsc/"
    await api.post(path + "connect", json=await google(api, "gsc"))
    await sync.sync_one(factory)
    await api.post(path + "pause")
    assert not await sync.sync_one(factory)
    await api.post(path + "resume")

    def unavailable(link):
        raise httpx.ReadTimeout("private-fixture")

    monkeypatch.setattr(sync, "fetch", unavailable)
    await sync.sync_one(factory)
    report = await api.get(URL)
    row = report.json()["links"]["gsc"]
    assert (
        row["error"] == sync.RETRY
        and "migration" in row["data"]
        and "private-fixture" not in report.text
    )
    assert not await sync.sync_one(factory)

    def denied(link):
        raise PermissionError

    monkeypatch.setattr(sync, "fetch", denied)
    await api.post(path + "refresh")
    await sync.sync_one(factory)
    assert not (await api.get(URL)).json()["links"]["gsc"]["enabled"]
    assert (await api.post(path + "resume")).status_code == 409
    assert (await api.post(path + "disconnect")).status_code == 200
    assert not (await api.get(URL)).json()["links"]


@pytest.mark.asyncio
async def test_disconnect_fences_inflight_results(project, monkeypatch):
    api, factory, _ = project
    path = URL + "/gsc/"
    await api.post(path + "connect", json=await google(api, "gsc"))
    started, release = asyncio.Event(), asyncio.Event()
    real = asyncio.to_thread

    async def waiting(fn, *args):
        if fn is sync.fetch:
            started.set()
            await release.wait()
        return await real(fn, *args)

    monkeypatch.setattr(asyncio, "to_thread", waiting)
    task = asyncio.create_task(sync.sync_one(factory))
    await asyncio.wait_for(started.wait(), 5)
    assert not await sync.sync_one(factory)
    await api.post(path + "disconnect")
    release.set()
    await task
    assert not (await api.get(URL)).json()["links"]


@pytest.mark.asyncio
async def test_ga4_preview_mismatch_and_atomic_replacement(project, monkeypatch):
    api, factory, actor = project
    path = URL + "/ga4/"
    auth = await google(api, "ga4")
    actor["user_id"] = "another"
    assert (await api.post(path + "streams", json=auth)).status_code == 400
    actor.update(ADMIN)
    assert (await api.post(path + "streams", json=auth)).json() == {"sites": [SITE]}
    assert (await api.post(path + "connect", json={**auth, "site": "https://www.relay.example"})).status_code == 422
    assert not (await api.get(URL)).json()["links"]
    assert (await api.post(path + "connect", json=await google(api, "ga4"))).status_code == 200
    assert await sync.sync_one(factory)
    old = (await api.get(URL)).json()["links"]["ga4"]
    assert old["data"]["propertyName"] == "Website"
    assert old["streamMismatch"] is False
    assert "Workspace" not in str(old)
    replace = {"replace": old["target"], "previousSite": old["site"]}
    bad = {**await google(api, "ga4"), **replace, "site": "https://other.example"}
    assert (await api.post(path + "connect", json=bad)).status_code == 422
    assert (await api.get(URL)).json()["links"]["ga4"] == old
    valid = {**await google(api, "ga4"), **replace}
    assert (await api.post(path + "connect", json=valid)).status_code == 200
    assert (await api.get(URL)).json()["links"]["ga4"]["synced"] > old["synced"]
    monkeypatch.setattr(sync, "web_origins", lambda *_: [])
    await api.post(path + "refresh")
    assert await sync.sync_one(factory)
    stale = (await api.get(URL)).json()["links"]["ga4"]
    assert stale["streamMismatch"] is True
    assert stale["reconnect"] and not stale["enabled"] and stale["data"] == old["data"]
    assert (await api.post(path + "resume")).status_code == 409
