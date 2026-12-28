"""Tests for durable task registry recovery behavior."""

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from api import routes_tasks
from api.schemas import TaskReconcileResponse, TaskRunListResponse, TaskRunOut
from api.task_registry import (
    queue_tracked_task,
    reconcile_stale_task_runs,
    reject_duplicate_active_task,
)
from config import Settings
from models.strategy import StrategyRun
from models.task_run import TaskRun
from tasks.celery_app import (
    _json_safe_task_value,
    _task_run_heartbeat,
    _update_task_run_async,
    celery_app,
)
from utils.time import utc_now


class _ScalarResult:
    def __init__(self, items):
        self._items = items

    def all(self):
        return self._items


class _ExecuteResult:
    def __init__(self, items):
        self._items = items

    def scalars(self):
        return _ScalarResult(self._items)

    def scalar_one_or_none(self):
        return self._items[0] if self._items else None


def _db_with_results(*results):
    db = AsyncMock()
    db.execute = AsyncMock(side_effect=[_ExecuteResult(list(result)) for result in results])
    db.commit = AsyncMock()
    return db


class _FakeSession:
    def __init__(self, db):
        self.db = db

    async def __aenter__(self):
        return self.db

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeCeleryTask:
    name = "tasks.fake"

    def __init__(self, *, fail: bool = False):
        self.fail = fail
        self.calls = []

    def apply_async(self, *, args, kwargs, task_id):
        self.calls.append({"args": args, "kwargs": kwargs, "task_id": task_id})
        if self.fail:
            raise RuntimeError("broker unavailable")


def test_task_registry_routes_declare_response_models():
    expected = {
        ("GET", "/tasks"): TaskRunListResponse,
        ("POST", "/tasks/reconcile-stale"): TaskReconcileResponse,
        ("GET", "/tasks/{task_id}"): TaskRunOut,
        ("POST", "/tasks/{task_id}/retry"): TaskRunOut,
    }

    actual = {}
    for route in routes_tasks.router.routes:
        if not hasattr(route, "methods"):
            continue
        for method in route.methods:
            actual[(method, route.path)] = route.response_model

    for route_key, response_model in expected.items():
        assert actual[route_key] is response_model


def test_json_safe_task_value_bounds_nested_results():
    value = {
        "timestamp": utc_now(),
        "items": list(range(105)),
        "long_text": "x" * 5000,
        "nested": {"ok": True},
    }

    safe = _json_safe_task_value(value)

    assert safe["timestamp"].endswith("Z") is False
    assert len(safe["items"]) == 101
    assert safe["items"][-1] == {"_truncated_items": 5}
    assert len(safe["long_text"]) == 4000
    assert safe["nested"] == {"ok": True}


@pytest.mark.asyncio
async def test_late_celery_signal_does_not_overwrite_terminal_task_run(monkeypatch):
    from storage import postgres

    completed_at = utc_now()
    task = TaskRun(
        id="run-1",
        task_id="task-1",
        org_id="org-1",
        project_id="project-1",
        task_type="enrich_seo",
        status="REVOKED",
        completed_at=completed_at,
        task_metadata={"stale_reconciled_at": completed_at.isoformat()},
    )
    db = _db_with_results([task])
    monkeypatch.setattr(postgres, "AsyncSessionLocal", lambda: _FakeSession(db))

    await _update_task_run_async("task-1", "SUCCESS", result_payload={"ok": True})

    assert task.status == "REVOKED"
    assert task.completed_at == completed_at
    assert "last_result" not in task.task_metadata
    ignored = task.task_metadata["last_ignored_celery_status_update"]
    assert ignored["ignored_status"] == "SUCCESS"
    assert ignored["existing_status"] == "REVOKED"
    assert task.task_metadata["ignored_celery_status_updates"] == [ignored]
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_task_run_heartbeat_continues_after_transient_update_failure(monkeypatch, caplog):
    from tasks import celery_app as celery_app_module

    class StopHeartbeat(Exception):
        pass

    sleep_calls = 0
    heartbeat_calls: list[tuple[str, str]] = []

    async def fake_sleep(_interval):
        nonlocal sleep_calls
        sleep_calls += 1
        if sleep_calls > 2:
            raise StopHeartbeat

    async def fake_update(task_id, status):
        heartbeat_calls.append((task_id, status))
        if len(heartbeat_calls) == 1:
            raise RuntimeError("database temporarily unavailable")

    monkeypatch.setattr(celery_app_module.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(celery_app_module, "_update_task_run_async", fake_update)

    with caplog.at_level("ERROR", logger=celery_app_module.logger.name), pytest.raises(StopHeartbeat):
        await _task_run_heartbeat("task-1")

    assert heartbeat_calls == [("task-1", "STARTED"), ("task-1", "STARTED")]
    assert "Failed to write task heartbeat for Celery task task-1" in caplog.text


@pytest.mark.asyncio
async def test_queue_tracked_task_records_broker_dispatch_metadata():
    db = AsyncMock()
    db.add = MagicMock()
    celery_task = _FakeCeleryTask()

    task_run = await queue_tracked_task(
        db,
        celery_task,
        org_id="org-1",
        project_id="project-1",
        initiated_by_user_id="user-1",
        task_type="enrich_seo",
        source_route="POST /api/v1/seo/project-1/enrich",
        args=["project-1"],
        kwargs={"limit": 10},
        metadata={"custom": "value"},
    )

    assert celery_task.calls == [
        {
            "args": ["project-1"],
            "kwargs": {"limit": 10},
            "task_id": task_run.task_id,
        }
    ]
    assert task_run.status == "PENDING"
    assert task_run.task_metadata["custom"] == "value"
    assert task_run.task_metadata["dispatch_args"] == ["project-1"]
    assert task_run.task_metadata["dispatch_kwargs"] == {"limit": 10}
    assert task_run.task_metadata["dispatch_state"] == "broker_dispatched"
    assert "registry_created_at" in task_run.task_metadata
    assert "dispatch_attempted_at" in task_run.task_metadata
    assert "broker_dispatched_at" in task_run.task_metadata
    assert db.commit.await_count == 3


@pytest.mark.asyncio
async def test_queue_tracked_task_records_broker_dispatch_failure_without_secret_detail():
    db = AsyncMock()
    db.add = MagicMock()
    celery_task = _FakeCeleryTask(fail=True)

    with pytest.raises(HTTPException) as exc:
        await queue_tracked_task(
            db,
            celery_task,
            org_id="org-1",
            project_id="project-1",
            initiated_by_user_id="user-1",
            task_type="enrich_seo",
            source_route="POST /api/v1/seo/project-1/enrich",
            args=["project-1"],
        )

    task_run = db.add.call_args.args[0]
    assert exc.value.status_code == 503
    assert task_run.status == "FAILURE"
    assert task_run.error == "Failed to queue task: RuntimeError"
    assert task_run.task_metadata["dispatch_state"] == "broker_dispatch_failed"
    assert task_run.task_metadata["broker_dispatch_error"] == "RuntimeError"
    assert "broker unavailable" not in str(task_run.task_metadata)
    assert db.commit.await_count == 3


@pytest.mark.asyncio
async def test_queue_tracked_task_reports_active_resource_conflict():
    db = AsyncMock()
    db.add = MagicMock()
    db.commit = AsyncMock(
        side_effect=IntegrityError(
            "INSERT INTO task_runs",
            {},
            RuntimeError("duplicate key value violates unique constraint"),
        )
    )
    db.rollback = AsyncMock()
    celery_task = _FakeCeleryTask()

    with pytest.raises(HTTPException) as exc:
        await queue_tracked_task(
            db,
            celery_task,
            org_id="org-1",
            project_id="project-1",
            initiated_by_user_id="user-1",
            task_type="enrich_seo",
            source_route="POST /api/v1/seo/project-1/enrich",
            args=["project-1"],
            resource_type="project",
            resource_id="project-1",
        )

    assert exc.value.status_code == 409
    assert "already queued or running" in exc.value.detail
    db.rollback.assert_awaited_once()
    assert celery_task.calls == []


@pytest.mark.asyncio
async def test_reject_duplicate_active_task_raises_for_same_resource():
    active_task = TaskRun(
        id="run-active",
        task_id="task-active",
        org_id="org-1",
        project_id="project-1",
        task_type="enrich_seo",
        status="PENDING",
        resource_type="project",
        resource_id="project-1",
    )
    db = _db_with_results([active_task])

    with pytest.raises(HTTPException) as exc:
        await reject_duplicate_active_task(
            db,
            org_id="org-1",
            project_id="project-1",
            task_type="enrich_seo",
            resource_type="project",
            resource_id="project-1",
            display_name="SEO enrichment",
            reconcile_stale=False,
        )

    assert exc.value.status_code == 409
    assert "SEO enrichment is already pending for task task-active" == exc.value.detail


@pytest.mark.asyncio
async def test_reconcile_stale_task_runs_auto_revokes_never_attempted_pending():
    now = utc_now()
    never_attempted = TaskRun(
        id="run-never",
        task_id="task-never",
        org_id="org-1",
        project_id="project-1",
        task_type="enrich_seo",
        status="PENDING",
        updated_at=now - timedelta(hours=2),
        task_metadata={"dispatch_state": "registry_created"},
    )
    broker_attempted = TaskRun(
        id="run-broker",
        task_id="task-broker",
        org_id="org-1",
        project_id="project-1",
        task_type="enrich_seo",
        status="PENDING",
        updated_at=now - timedelta(hours=2),
        task_metadata={
            "dispatch_state": "broker_dispatched",
            "dispatch_attempted_at": (now - timedelta(hours=2)).isoformat(),
            "broker_dispatched_at": (now - timedelta(hours=2)).isoformat(),
        },
    )
    db = _db_with_results([never_attempted, broker_attempted])

    result = await reconcile_stale_task_runs(
        db,
        org_id="org-1",
        now=now,
        stale_after_minutes=60,
    )

    assert result == {"reconciled": 1, "task_ids": ["task-never"]}
    assert never_attempted.status == "REVOKED"
    assert "dispatch was never attempted" in never_attempted.error
    assert broker_attempted.status == "PENDING"
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_reconcile_stale_task_runs_requires_explicit_pending_for_broker_attempted_rows():
    now = utc_now()
    task = TaskRun(
        id="run-broker",
        task_id="task-broker",
        org_id="org-1",
        project_id="project-1",
        task_type="enrich_seo",
        status="PENDING",
        updated_at=now - timedelta(hours=2),
        task_metadata={
            "dispatch_state": "broker_dispatched",
            "dispatch_attempted_at": (now - timedelta(hours=2)).isoformat(),
            "broker_dispatched_at": (now - timedelta(hours=2)).isoformat(),
        },
    )
    db = _db_with_results([task])

    result = await reconcile_stale_task_runs(
        db,
        org_id="org-1",
        now=now,
        stale_after_minutes=60,
        include_pending=True,
    )

    assert result == {"reconciled": 1, "task_ids": ["task-broker"]}
    assert task.status == "REVOKED"
    assert "broker queue loss" in task.error
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_reconcile_stale_task_runs_auto_revokes_dispatch_attempting_without_broker_marker():
    now = utc_now()
    task = TaskRun(
        id="run-dispatching",
        task_id="task-dispatching",
        org_id="org-1",
        project_id="project-1",
        task_type="enrich_seo",
        status="PENDING",
        updated_at=now - timedelta(hours=2),
        task_metadata={
            "dispatch_state": "broker_dispatch_attempting",
            "dispatch_attempted_at": (now - timedelta(hours=2)).isoformat(),
        },
    )
    db = _db_with_results([task])

    result = await reconcile_stale_task_runs(
        db,
        org_id="org-1",
        now=now,
        stale_after_minutes=60,
    )

    assert result == {"reconciled": 1, "task_ids": ["task-dispatching"]}
    assert task.status == "REVOKED"
    assert "no broker-dispatched marker" in task.error
    assert task.task_metadata["stale_reconcile_reason"] == task.error
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_reconcile_stale_task_runs_marks_active_task_retryable():
    now = utc_now()
    task = TaskRun(
        id="run-1",
        task_id="task-1",
        org_id="org-1",
        project_id="project-1",
        task_type="enrich_seo",
        status="STARTED",
        updated_at=now - timedelta(hours=2),
        task_metadata={"dispatch_args": ["project-1"]},
    )
    db = _db_with_results([task])

    result = await reconcile_stale_task_runs(
        db,
        org_id="org-1",
        now=now,
        stale_after_minutes=60,
    )

    assert result == {"reconciled": 1, "task_ids": ["task-1"]}
    assert task.status == "REVOKED"
    assert task.completed_at == now
    assert task.updated_at == now
    assert "No task heartbeat recorded" in task.error
    assert task.task_metadata["stale_reconciled_at"] == now.isoformat()
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_reconcile_stale_strategy_task_marks_strategy_run_failed():
    now = utc_now()
    task = TaskRun(
        id="run-1",
        task_id="task-1",
        org_id="org-1",
        project_id="project-1",
        task_type="generate_strategy",
        resource_type="strategy_run",
        resource_id="strategy-run-1",
        status="STARTED",
        updated_at=now - timedelta(hours=2),
    )
    strategy_run = StrategyRun(
        id="strategy-run-1",
        project_id="project-1",
        status="running",
    )
    db = _db_with_results([task], [strategy_run])

    await reconcile_stale_task_runs(
        db,
        org_id="org-1",
        now=now,
        stale_after_minutes=60,
    )

    assert task.status == "REVOKED"
    assert strategy_run.status == "failed"
    assert strategy_run.completed_at == now
    assert strategy_run.updated_at == now
    assert "No task heartbeat recorded" in strategy_run.error
    db.commit.assert_awaited_once()


def test_celery_requeues_unfinished_tasks_on_worker_loss():
    assert celery_app.conf.task_default_delivery_mode == "persistent"
    assert celery_app.conf.task_acks_late is True
    assert celery_app.conf.task_acks_on_failure_or_timeout is True
    assert celery_app.conf.task_reject_on_worker_lost is True
    assert celery_app.conf.task_track_started is True
    assert celery_app.conf.worker_prefetch_multiplier == 1
    assert celery_app.conf.worker_cancel_long_running_tasks_on_connection_loss is True
    assert celery_app.conf.broker_connection_retry_on_startup is True
    assert celery_app.conf.broker_transport_options["visibility_timeout"] > 0


def test_settings_reject_invalid_task_durability_intervals():
    for field_name, kwargs in (
        ("CSIP_TASK_RUN_STALE_AFTER_MINUTES", {"task_run_stale_after_minutes": 0}),
        ("CSIP_TASK_RUN_HEARTBEAT_SECONDS", {"task_run_heartbeat_seconds": 0}),
        ("CSIP_CELERY_VISIBILITY_TIMEOUT_SECONDS", {"celery_visibility_timeout_seconds": 0}),
    ):
        with pytest.raises(ValueError, match=field_name):
            Settings(debug=True, **kwargs)


def test_registered_worker_tasks_route_to_consumed_queues():
    expected = {"crawl": "crawl", "analysis": "analysis", "seo": "seo",
                "retention": "default", "competitor": "default"}
    checked = set()
    for name in celery_app.tasks:
        if name.startswith("tasks."):
            group = name.split(".")[1].removesuffix("_tasks")
            delivery = celery_app.amqp.router.route({}, name)
            assert delivery["queue"].name == expected[group]
            checked.add(group)
    assert checked == set(expected)
