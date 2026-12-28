from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from api import routes_competitors
from models.audit import AuditEvent
from models.competitor import CompetitorDomain


def test_competitor_add_normalizes_url_and_name():
    body = routes_competitors.CompetitorAdd(
        url="https://competitor.example",
        name="  Competitor   Research  ",
        sitemap_url="https://competitor.example/custom-sitemap.xml",
    )

    assert str(body.url) == "https://competitor.example/"
    assert body.name == "Competitor Research"
    assert str(body.sitemap_url) == "https://competitor.example/custom-sitemap.xml"


@pytest.mark.parametrize(
    "payload",
    [
        {"url": "not-a-url"},
        {"url": "ftp://competitor.example"},
        {"url": "https://competitor.example", "name": "x" * 256},
        {"url": "https://competitor.example", "name": "bad\x00name"},
    ],
)
def test_competitor_add_rejects_invalid_or_unbounded_input(payload):
    with pytest.raises(ValidationError):
        routes_competitors.CompetitorAdd(**payload)


@pytest.mark.asyncio
async def test_add_competitor_persists_normalized_url_name_and_sitemap(monkeypatch):
    db = AsyncMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    execute_result = MagicMock()
    execute_result.scalar_one_or_none.return_value = None
    db.execute = AsyncMock(side_effect=[MagicMock(), execute_result])

    async def refresh(obj):
        obj.id = "competitor-1"

    db.refresh = AsyncMock(side_effect=refresh)
    require_access = AsyncMock()
    monkeypatch.setattr(routes_competitors, "require_project_access", require_access)

    result = await routes_competitors.add_competitor(
        project_id="project-1",
        body=routes_competitors.CompetitorAdd(
            url="https://competitor.example",
            name="  Competitor   Research  ",
            sitemap_url="https://competitor.example/custom-sitemap.xml",
        ),
        actor={"org_id": "org-1", "user_id": "user-1", "role": "editor"},
        db=db,
    )

    added_objects = [call.args[0] for call in db.add.call_args_list]
    competitor = next(obj for obj in added_objects if isinstance(obj, CompetitorDomain))
    audit_event = next(obj for obj in added_objects if isinstance(obj, AuditEvent))
    assert competitor.url == "https://competitor.example/"
    assert competitor.name == "Competitor Research"
    assert competitor.sitemap_url == "https://competitor.example/custom-sitemap.xml"
    assert audit_event.event_type == "competitor_domain_added"
    assert audit_event.org_id == "org-1"
    assert audit_event.project_id == "project-1"
    assert audit_event.actor_user_id == "user-1"
    assert audit_event.event_metadata["competitor_url"] == "https://competitor.example/"
    assert audit_event.event_metadata["competitor_name"] == "Competitor Research"
    assert audit_event.event_metadata["sitemap_url"] == "https://competitor.example/custom-sitemap.xml"
    lock_call = db.execute.await_args_list[0]
    assert "pg_advisory_xact_lock" in str(lock_call.args[0])
    assert lock_call.args[1]["lock_key"] == "site-config:competitor_domain:project-1:https://competitor.example/"
    assert result == {
        "id": "competitor-1",
        "url": "https://competitor.example/",
        "name": "Competitor Research",
        "sitemap_url": "https://competitor.example/custom-sitemap.xml",
    }
    require_access.assert_awaited_once_with(
        "project-1",
        {"org_id": "org-1", "user_id": "user-1", "role": "editor"},
        db,
        minimum_role="editor",
    )


@pytest.mark.asyncio
async def test_add_competitor_rejects_duplicate_canonical_site(monkeypatch):
    db = AsyncMock()
    db.add = MagicMock()
    existing = MagicMock()
    existing.url = "https://competitor.example/"
    execute_result = MagicMock()
    execute_result.scalar_one_or_none.return_value = existing
    db.execute = AsyncMock(side_effect=[MagicMock(), execute_result])
    require_access = AsyncMock()
    monkeypatch.setattr(routes_competitors, "require_project_access", require_access)

    with pytest.raises(routes_competitors.HTTPException) as exc:
        await routes_competitors.add_competitor(
            project_id="project-1",
            body=routes_competitors.CompetitorAdd(
                url="https://COMPETITOR.example/research?utm=1",
                name="Competitor Research",
            ),
            actor={"org_id": "org-1", "user_id": "user-1", "role": "editor"},
            db=db,
        )

    assert exc.value.status_code == 409
    assert exc.value.detail == "Competitor already exists for this project"
    lock_call = db.execute.await_args_list[0]
    assert lock_call.args[1]["lock_key"] == "site-config:competitor_domain:project-1:https://competitor.example/"
    db.add.assert_not_called()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_add_competitor_rejects_off_domain_sitemap(monkeypatch):
    db = AsyncMock()
    db.add = MagicMock()
    require_access = AsyncMock()
    monkeypatch.setattr(routes_competitors, "require_project_access", require_access)

    with pytest.raises(routes_competitors.HTTPException) as exc:
        await routes_competitors.add_competitor(
            project_id="project-1",
            body=routes_competitors.CompetitorAdd(
                url="https://competitor.example",
                sitemap_url="https://other.example/sitemap.xml",
            ),
            actor={"org_id": "org-1", "user_id": "user-1", "role": "editor"},
            db=db,
        )

    assert exc.value.status_code == 400
    assert "competitor domain" in exc.value.detail
    db.add.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("sitemap_url", "detail"),
    [
        ("https://user:pass@competitor.example/sitemap.xml", "must not include credentials"),
        ("https://competitor.example/sitemap.xml#section", "must not include a fragment"),
    ],
)
async def test_add_competitor_rejects_unsafe_configured_sitemap(
    monkeypatch,
    sitemap_url,
    detail,
):
    db = AsyncMock()
    db.add = MagicMock()
    db.execute = AsyncMock()
    require_access = AsyncMock()
    monkeypatch.setattr(routes_competitors, "require_project_access", require_access)

    with pytest.raises(routes_competitors.HTTPException) as exc:
        await routes_competitors.add_competitor(
            project_id="project-1",
            body=routes_competitors.CompetitorAdd(
                url="https://competitor.example",
                sitemap_url=sitemap_url,
            ),
            actor={"org_id": "org-1", "user_id": "user-1", "role": "editor"},
            db=db,
        )

    assert exc.value.status_code == 400
    assert exc.value.detail == f"Competitor sitemap URL {detail}"
    db.execute.assert_not_awaited()
    db.add.assert_not_called()


@pytest.mark.asyncio
async def test_update_competitor_can_set_and_clear_sitemap(monkeypatch):
    db = AsyncMock()
    db.add = MagicMock()
    competitor = MagicMock()
    competitor.id = "competitor-1"
    competitor.url = "https://competitor.example/"
    competitor.name = "Competitor"
    competitor.sitemap_url = None
    execute_result = MagicMock()
    execute_result.scalar_one_or_none.return_value = competitor
    db.execute = AsyncMock(return_value=execute_result)
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    require_access = AsyncMock()
    monkeypatch.setattr(routes_competitors, "require_project_access", require_access)

    result = await routes_competitors.update_competitor(
        project_id="project-1",
        competitor_id="competitor-1",
        body=routes_competitors.CompetitorUpdate(
            sitemap_url="https://competitor.example/sitemap.xml",
        ),
        actor={"org_id": "org-1", "user_id": "user-1", "role": "editor"},
        db=db,
    )

    assert competitor.sitemap_url == "https://competitor.example/sitemap.xml"
    assert result["sitemap_url"] == "https://competitor.example/sitemap.xml"
    audit_event = next(call.args[0] for call in db.add.call_args_list if isinstance(call.args[0], AuditEvent))
    assert audit_event.event_type == "competitor_domain_updated"
    assert audit_event.event_metadata["competitor_id"] == "competitor-1"
    assert audit_event.event_metadata["previous"]["sitemap_url"] is None
    assert audit_event.event_metadata["current"]["sitemap_url"] == "https://competitor.example/sitemap.xml"
    db.commit.assert_awaited_once()
    db.refresh.assert_awaited_once_with(competitor)

    competitor.sitemap_url = "https://competitor.example/sitemap.xml"
    db.add.reset_mock()
    db.commit.reset_mock()
    db.refresh.reset_mock()
    await routes_competitors.update_competitor(
        project_id="project-1",
        competitor_id="competitor-1",
        body=routes_competitors.CompetitorUpdate(sitemap_url=None),
        actor={"org_id": "org-1", "user_id": "user-1", "role": "editor"},
        db=db,
    )

    assert competitor.sitemap_url is None
    clear_audit_event = next(call.args[0] for call in db.add.call_args_list if isinstance(call.args[0], AuditEvent))
    assert clear_audit_event.event_type == "competitor_domain_updated"
    assert clear_audit_event.event_metadata["previous"]["sitemap_url"] == "https://competitor.example/sitemap.xml"
    assert clear_audit_event.event_metadata["current"]["sitemap_url"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("sitemap_url", "detail"),
    [
        ("https://user:pass@competitor.example/sitemap.xml", "must not include credentials"),
        ("https://competitor.example/sitemap.xml#section", "must not include a fragment"),
    ],
)
async def test_update_competitor_rejects_unsafe_configured_sitemap(
    monkeypatch,
    sitemap_url,
    detail,
):
    db = AsyncMock()
    db.add = MagicMock()
    competitor = MagicMock()
    competitor.id = "competitor-1"
    competitor.url = "https://competitor.example/"
    competitor.name = "Competitor"
    competitor.sitemap_url = None
    execute_result = MagicMock()
    execute_result.scalar_one_or_none.return_value = competitor
    db.execute = AsyncMock(return_value=execute_result)
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    require_access = AsyncMock()
    monkeypatch.setattr(routes_competitors, "require_project_access", require_access)

    with pytest.raises(routes_competitors.HTTPException) as exc:
        await routes_competitors.update_competitor(
            project_id="project-1",
            competitor_id="competitor-1",
            body=routes_competitors.CompetitorUpdate(sitemap_url=sitemap_url),
            actor={"org_id": "org-1", "user_id": "user-1", "role": "editor"},
            db=db,
        )

    assert exc.value.status_code == 400
    assert exc.value.detail == f"Competitor sitemap URL {detail}"
    assert competitor.sitemap_url is None
    db.add.assert_not_called()
    db.commit.assert_not_awaited()
    db.refresh.assert_not_awaited()


@pytest.mark.asyncio
async def test_update_competitor_noop_does_not_write_audit(monkeypatch):
    db = AsyncMock()
    db.add = MagicMock()
    competitor = MagicMock()
    competitor.id = "competitor-1"
    competitor.url = "https://competitor.example/"
    competitor.name = "Competitor Research"
    competitor.sitemap_url = "https://competitor.example/sitemap.xml"
    execute_result = MagicMock()
    execute_result.scalar_one_or_none.return_value = competitor
    db.execute = AsyncMock(return_value=execute_result)
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    require_access = AsyncMock()
    monkeypatch.setattr(routes_competitors, "require_project_access", require_access)

    result = await routes_competitors.update_competitor(
        project_id="project-1",
        competitor_id="competitor-1",
        body=routes_competitors.CompetitorUpdate(
            name="  Competitor   Research  ",
            sitemap_url="https://competitor.example/sitemap.xml",
        ),
        actor={"org_id": "org-1", "user_id": "user-1", "role": "editor"},
        db=db,
    )

    assert result == {
        "id": "competitor-1",
        "url": "https://competitor.example/",
        "name": "Competitor Research",
        "sitemap_url": "https://competitor.example/sitemap.xml",
    }
    db.add.assert_not_called()
    db.commit.assert_not_awaited()
    db.refresh.assert_not_awaited()
