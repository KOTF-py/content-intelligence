import os
from unittest.mock import AsyncMock, MagicMock

import pytest

os.environ.setdefault("CSIP_OPENAI_API_KEY", "test")

from api.deps import normalize_role
from api.project_access import ensure_project_access


def test_normalize_role_maps_clerk_org_roles():
    assert normalize_role("org:admin") == "admin"
    assert normalize_role("org:member") == "editor"
    assert normalize_role("org:viewer") == "viewer"


def test_normalize_role_rejects_unknown_values():
    assert normalize_role("superuser") == "viewer"


def test_normalize_role_uses_default_for_missing_value():
    assert normalize_role(None, "owner") == "owner"


def _scalar_result(value):
    result = MagicMock()
    result.scalar.return_value = value
    return result


def _scalar_one_or_none_result(value):
    result = MagicMock()
    result.scalar_one_or_none.return_value = value
    return result


def _project():
    project = MagicMock()
    project.id = "project-1"
    project.org_id = "org-1"
    return project


@pytest.mark.asyncio
async def test_project_access_falls_back_to_org_role_without_roster():
    db = AsyncMock()
    db.execute = AsyncMock(return_value=_scalar_result(0))
    access = await ensure_project_access(
        _project(),
        {"org_id": "org-1", "user_id": "user-1", "role": "editor"},
        db,
        minimum_role="editor",
    )

    assert access.role == "editor"
    assert access.roster_enforced is False


@pytest.mark.asyncio
async def test_project_access_rejects_non_member_when_roster_exists():
    db = AsyncMock()
    db.execute = AsyncMock(side_effect=[
        _scalar_result(1),
        _scalar_one_or_none_result(None),
    ])

    with pytest.raises(Exception) as exc_info:
        await ensure_project_access(
            _project(),
            {"org_id": "org-1", "user_id": "outsider", "role": "viewer"},
            db,
            minimum_role="viewer",
        )

    assert getattr(exc_info.value, "status_code", None) == 403
    assert "membership" in exc_info.value.detail


@pytest.mark.asyncio
async def test_project_access_uses_member_role_when_roster_exists():
    member = MagicMock()
    member.id = "member-1"
    member.role = "editor"
    db = AsyncMock()
    db.execute = AsyncMock(side_effect=[
        _scalar_result(1),
        _scalar_one_or_none_result(member),
    ])
    actor = {"org_id": "org-1", "user_id": "user-1", "role": "viewer"}

    access = await ensure_project_access(_project(), actor, db, minimum_role="editor")

    assert access.role == "editor"
    assert access.member is member
    assert access.roster_enforced is True
    assert actor["project_role"] == "editor"
