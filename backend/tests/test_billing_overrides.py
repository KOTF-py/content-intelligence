import os
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

os.environ.setdefault("CSIP_OPENAI_API_KEY", "test")

from billing import deps


class ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value

    def scalar(self):
        return self.value


def _project(**overrides):
    values = {
        "id": "project-1",
        "org_id": "org-1",
        "billing_mode_override": None,
        "billing_plan_override": None,
        "billing_override_notes": None,
        "billing_override_updated_by_user_id": None,
        "billing_override_updated_at": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.mark.asyncio
async def test_effective_plan_uses_disabled_project_override(monkeypatch):
    monkeypatch.setattr(deps.settings, "billing_mode", "stripe")
    project = _project(
        billing_mode_override="disabled",
        billing_plan_override="pro",
    )
    db = AsyncMock()
    db.execute = AsyncMock(return_value=ScalarResult(project))

    plan = await deps.get_effective_plan(db, "org-1", project_id="project-1")

    assert plan["billing_mode"] == "disabled"
    assert plan["billing_scope"] == "project"
    assert plan["payment_gateway_enabled"] is False
    assert plan["plan"] == "enterprise"
    assert plan["limits"]["api_calls_per_day"] is None
    assert plan["project_override"]["billing_plan_override"] is None
    assert db.execute.await_count == 1


@pytest.mark.asyncio
async def test_effective_plan_uses_internal_contract_project_plan(monkeypatch):
    monkeypatch.setattr(deps.settings, "billing_mode", "stripe")
    project = _project(
        billing_mode_override="internal_contract",
        billing_plan_override="pro",
        billing_override_notes="Annual invoice",
        billing_override_updated_by_user_id="admin-1",
        billing_override_updated_at=datetime(2026, 6, 4, 12, 0),
    )
    db = AsyncMock()
    db.execute = AsyncMock(return_value=ScalarResult(project))

    plan = await deps.get_effective_plan(db, "org-1", project_id="project-1")

    assert plan["billing_mode"] == "internal_contract"
    assert plan["billing_scope"] == "project"
    assert plan["payment_gateway_enabled"] is False
    assert plan["plan"] == "pro"
    assert plan["limits"]["api_calls_per_day"] == 500
    assert plan["project_override"]["notes"] == "Annual invoice"
    assert plan["project_override"]["updated_by_user_id"] == "admin-1"


@pytest.mark.asyncio
async def test_effective_plan_ignores_legacy_stripe_override_when_deployment_is_not_stripe(monkeypatch):
    monkeypatch.setattr(deps.settings, "billing_mode", "disabled")
    project = _project(
        billing_mode_override="stripe",
        billing_plan_override="pro",
    )
    db = AsyncMock()
    db.execute = AsyncMock(return_value=ScalarResult(project))

    plan = await deps.get_effective_plan(db, "org-1", project_id="project-1")

    assert plan["billing_mode"] == "disabled"
    assert plan["billing_scope"] == "organization"
    assert plan["payment_gateway_enabled"] is False
    assert plan["project_override"] is None
    assert plan["plan"] == "enterprise"


@pytest.mark.asyncio
async def test_check_quota_skips_usage_for_unlimited_project_override(monkeypatch):
    monkeypatch.setattr(deps.settings, "billing_mode", "stripe")

    async def fail_usage(*_args, **_kwargs):
        raise AssertionError("unlimited project override should not read usage")

    monkeypatch.setattr(deps, "get_current_usage", fail_usage)
    db = AsyncMock()
    db.execute = AsyncMock(return_value=ScalarResult(_project(billing_mode_override="disabled")))

    plan = await deps.check_quota(
        db,
        "org-1",
        "api_calls_per_day",
        project_id="project-1",
    )

    assert plan["billing_mode"] == "disabled"


@pytest.mark.asyncio
async def test_check_quota_rejects_over_limit_project_inherited_plan(monkeypatch):
    monkeypatch.setattr(deps.settings, "billing_mode", "stripe")

    async def current_usage(*_args, **_kwargs):
        return 50

    subscription = SimpleNamespace(status="active", plan="free")
    db = AsyncMock()
    db.execute = AsyncMock(side_effect=[
        ScalarResult(_project()),
        ScalarResult(subscription),
    ])
    monkeypatch.setattr(deps, "get_current_usage", current_usage)

    with pytest.raises(HTTPException) as exc:
        await deps.check_quota(
            db,
            "org-1",
            "api_calls_per_day",
            delta=1,
            project_id="project-1",
        )

    assert exc.value.status_code == 429
