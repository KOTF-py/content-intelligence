import os
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

os.environ.setdefault("CSIP_OPENAI_API_KEY", "test")

from billing import deps, usage
from models.billing import UsageRecord


class ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar(self):
        return self.value

    def scalar_one_or_none(self):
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


def test_usage_record_model_declares_partial_unique_upsert_indexes():
    indexes = {index.name: index for index in UsageRecord.__table__.indexes}

    org_index = indexes["uq_usage_org_metric_period"]
    project_index = indexes["uq_usage_org_project_metric_period"]

    assert org_index.unique is True
    assert [column.name for column in org_index.columns] == ["org_id", "metric", "period"]
    assert str(org_index.dialect_options["postgresql"]["where"]) == "usage_records.project_id IS NULL"

    assert project_index.unique is True
    assert [column.name for column in project_index.columns] == ["org_id", "project_id", "metric", "period"]
    assert str(project_index.dialect_options["postgresql"]["where"]) == "usage_records.project_id IS NOT NULL"


@pytest.mark.asyncio
async def test_increment_usage_writes_org_scoped_upsert():
    db = AsyncMock()

    await usage.increment_usage(db, "org-1", "api_calls_per_day")

    statement = str(db.execute.await_args.args[0])
    params = db.execute.await_args.args[1]
    assert "ON CONFLICT (org_id, metric, period) WHERE project_id IS NULL" in statement
    assert "project_id" not in params
    assert params["delta"] == 1


@pytest.mark.asyncio
async def test_increment_usage_writes_project_scoped_upsert():
    db = AsyncMock()

    await usage.increment_usage(
        db,
        "org-1",
        "api_calls_per_day",
        project_id="project-1",
    )

    statement = str(db.execute.await_args.args[0])
    params = db.execute.await_args.args[1]
    assert "project_id" in statement
    assert "ON CONFLICT (org_id, project_id, metric, period)" in statement
    assert params["project_id"] == "project-1"
    assert params["delta"] == 1


@pytest.mark.asyncio
async def test_get_current_usage_reads_org_scoped_usage_when_project_not_specified():
    db = AsyncMock()
    db.execute = AsyncMock(return_value=ScalarResult(12))

    current = await usage.get_current_usage(db, "org-1", "pages_per_month")

    assert current == 12
    query = str(db.execute.await_args.args[0])
    assert "sum" in query.lower()
    assert "usage_records.project_id IS NULL" in query


@pytest.mark.asyncio
async def test_get_current_usage_reads_one_project_when_project_specified():
    db = AsyncMock()
    db.execute = AsyncMock(return_value=ScalarResult(7))

    current = await usage.get_current_usage(
        db,
        "org-1",
        "pages_per_month",
        project_id="project-1",
    )

    assert current == 7
    query = str(db.execute.await_args.args[0])
    assert "project_id" in query.lower()


@pytest.mark.asyncio
async def test_record_billable_usage_skips_disabled_project_override(monkeypatch):
    monkeypatch.setattr(deps.settings, "billing_mode", "stripe")

    async def fail_increment(*_args, **_kwargs):
        raise AssertionError("disabled project override should not increment usage")

    monkeypatch.setattr(deps, "increment_usage", fail_increment)
    db = AsyncMock()
    db.execute = AsyncMock(return_value=ScalarResult(_project(billing_mode_override="disabled")))

    result = await deps.record_billable_usage(
        db,
        "org-1",
        "api_calls_per_day",
        project_id="project-1",
    )

    assert result["recorded"] is False
    assert result["reason"] == "billing_disabled"
    assert result["project_id"] is None
    assert result["resource_project_id"] == "project-1"


@pytest.mark.asyncio
async def test_record_billable_usage_keeps_inherited_project_usage_org_scoped(monkeypatch):
    monkeypatch.setattr(deps.settings, "billing_mode", "stripe")
    subscription = SimpleNamespace(status="active", plan="pro")
    db = AsyncMock()
    db.execute = AsyncMock(side_effect=[
        ScalarResult(_project()),
        ScalarResult(subscription),
    ])
    increment_calls = []

    async def record_increment(*args, **kwargs):
        increment_calls.append((args, kwargs))

    monkeypatch.setattr(deps, "increment_usage", record_increment)

    result = await deps.record_billable_usage(
        db,
        "org-1",
        "api_calls_per_day",
        project_id="project-1",
    )

    assert result["recorded"] is True
    assert result["project_id"] is None
    assert result["resource_project_id"] == "project-1"
    assert result["plan"]["billing_scope"] == "organization"
    assert len(increment_calls) == 1
    assert increment_calls[0][0][1:] == ("org-1", "api_calls_per_day")
    assert increment_calls[0][1] == {"delta": 1, "project_id": None}


@pytest.mark.asyncio
async def test_record_billable_usage_keeps_project_override_usage_project_scoped(monkeypatch):
    monkeypatch.setattr(deps.settings, "billing_mode", "stripe")
    db = AsyncMock()
    db.execute = AsyncMock(return_value=ScalarResult(
        _project(billing_mode_override="internal_contract", billing_plan_override="pro")
    ))
    increment_calls = []

    async def record_increment(*args, **kwargs):
        increment_calls.append((args, kwargs))

    monkeypatch.setattr(deps, "increment_usage", record_increment)

    result = await deps.record_billable_usage(
        db,
        "org-1",
        "api_calls_per_day",
        project_id="project-1",
    )

    assert result["recorded"] is True
    assert result["project_id"] == "project-1"
    assert result["resource_project_id"] == "project-1"
    assert result["plan"]["billing_scope"] == "project"
    assert len(increment_calls) == 1
    assert increment_calls[0][0][1:] == ("org-1", "api_calls_per_day")
    assert increment_calls[0][1] == {"delta": 1, "project_id": "project-1"}


@pytest.mark.asyncio
async def test_record_accepted_task_usage_records_compact_metadata(monkeypatch):
    async def fake_record_usage(*_args, **_kwargs):
        return {
            "recorded": True,
            "metric": "api_calls_per_day",
            "delta": 1,
            "project_id": "project-1",
            "resource_project_id": "project-1",
            "plan": {
                "billing_mode": "stripe",
                "billing_scope": "project",
                "plan": "pro",
                "subscription": object(),
            },
        }

    monkeypatch.setattr(deps, "record_billable_usage", fake_record_usage)
    db = AsyncMock()
    task_run = SimpleNamespace(task_metadata={"dispatch_state": "broker_dispatched"}, updated_at=None)

    result = await deps.record_accepted_task_usage(
        db,
        task_run,
        "org-1",
        "api_calls_per_day",
        project_id="project-1",
    )

    assert result["recorded"] is True
    assert task_run.task_metadata["dispatch_state"] == "broker_dispatched"
    assert task_run.task_metadata["usage_recording"]["recorded"] is True
    assert task_run.task_metadata["usage_recording"]["project_id"] == "project-1"
    assert task_run.task_metadata["usage_recording"]["usage_project_id"] == "project-1"
    assert task_run.task_metadata["usage_recording"]["resource_project_id"] == "project-1"
    assert task_run.task_metadata["usage_recording"]["billing_mode"] == "stripe"
    assert task_run.task_metadata["usage_recording"]["billing_scope"] == "project"
    assert task_run.task_metadata["usage_recording"]["plan"] == "pro"
    assert "subscription" not in task_run.task_metadata["usage_recording"]
    assert task_run.updated_at is not None
    db.commit.assert_awaited_once()
    db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_record_accepted_task_usage_metadata_distinguishes_org_usage_scope(monkeypatch):
    async def fake_record_usage(*_args, **_kwargs):
        return {
            "recorded": True,
            "metric": "api_calls_per_day",
            "delta": 1,
            "project_id": None,
            "resource_project_id": "project-1",
            "plan": {
                "billing_mode": "stripe",
                "billing_scope": "organization",
                "plan": "pro",
            },
        }

    monkeypatch.setattr(deps, "record_billable_usage", fake_record_usage)
    db = AsyncMock()
    task_run = SimpleNamespace(task_metadata={}, updated_at=None)

    result = await deps.record_accepted_task_usage(
        db,
        task_run,
        "org-1",
        "api_calls_per_day",
        project_id="project-1",
    )

    assert result["recorded"] is True
    usage_metadata = task_run.task_metadata["usage_recording"]
    assert usage_metadata["project_id"] == "project-1"
    assert usage_metadata["usage_project_id"] is None
    assert usage_metadata["resource_project_id"] == "project-1"
    assert usage_metadata["billing_scope"] == "organization"
    assert usage_metadata["billing_mode"] == "stripe"
    db.commit.assert_awaited_once()
    db.rollback.assert_not_awaited()


@pytest.mark.asyncio
async def test_record_accepted_task_usage_keeps_accepted_task_on_metering_failure(monkeypatch):
    async def fail_record_usage(*_args, **_kwargs):
        raise RuntimeError("database password leaked in driver error")

    monkeypatch.setattr(deps, "record_billable_usage", fail_record_usage)
    db = AsyncMock()
    task_run = SimpleNamespace(task_metadata={"dispatch_state": "broker_dispatched"}, updated_at=None)

    result = await deps.record_accepted_task_usage(
        db,
        task_run,
        "org-1",
        "api_calls_per_day",
        project_id="project-1",
    )

    assert result == {
        "recorded": False,
        "reason": "usage_recording_failed",
        "error": "RuntimeError",
        "metric": "api_calls_per_day",
        "delta": 1,
        "project_id": "project-1",
    }
    assert task_run.task_metadata["usage_recording"]["recorded"] is False
    assert task_run.task_metadata["usage_recording"]["project_id"] == "project-1"
    assert task_run.task_metadata["usage_recording"]["usage_project_id"] is None
    assert task_run.task_metadata["usage_recording"]["resource_project_id"] == "project-1"
    assert task_run.task_metadata["usage_recording"]["error"] == "RuntimeError"
    assert "password" not in task_run.task_metadata["usage_recording"].get("error", "")
    assert task_run.updated_at is not None
    db.rollback.assert_awaited_once()
    db.commit.assert_awaited_once()
