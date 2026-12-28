import importlib.util
import sys
from argparse import Namespace
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "smoke-test-strategy-review.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("strategy_review_smoke", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _comment_event(**overrides):
    event = {
        "id": "comment-event",
        "project_id": "proj-1",
        "recommendation_id": "rec-1",
        "actor_user_id": "reviewer",
        "event_type": "comment",
        "body": "review note",
        "event_metadata": {},
        "created_at": "2026-06-05T12:00:00Z",
    }
    event.update(overrides)
    return event


def _status_event(**overrides):
    event = {
        "id": "status-event",
        "project_id": "proj-1",
        "recommendation_id": "rec-1",
        "actor_user_id": "reviewer",
        "event_type": "status_change",
        "body": "ready",
        "event_metadata": {"from": "proposed", "to": "accepted"},
        "created_at": "2026-06-05T12:01:00Z",
    }
    event.update(overrides)
    return event


def _comment_audit(**overrides):
    event = {
        "id": "comment-audit",
        "project_id": "proj-1",
        "actor_user_id": "reviewer",
        "event_type": "strategy_recommendation_review_comment",
        "event_metadata": {
            "recommendation_id": "rec-1",
            "review_event_id": "comment-event",
            "review_event_type": "comment",
        },
        "created_at": "2026-06-05T12:00:01Z",
    }
    event.update(overrides)
    return event


def _status_audit(**overrides):
    event = {
        "id": "status-audit",
        "project_id": "proj-1",
        "actor_user_id": "reviewer",
        "event_type": "strategy_recommendation_status_changed",
        "event_metadata": {
            "recommendation_id": "rec-1",
            "review_event_id": "status-event",
            "review_event_type": "status_change",
            "previous": {"status": "proposed"},
            "current": {"status": "accepted"},
        },
        "created_at": "2026-06-05T12:01:01Z",
    }
    event.update(overrides)
    return event


def test_strategy_review_headers_fall_back_to_api_token(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_API_TOKEN", "shared-token")
    args = Namespace(reviewer_api_key=None, reviewer_bearer_token=None)

    assert module.reviewer_headers(args) == {"X-API-Key": "shared-token"}


def test_strategy_review_headers_prefer_reviewer_bearer_for_actor_proof(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_API_TOKEN", "shared-token")
    monkeypatch.setenv("CSIP_STRATEGY_REVIEW_SMOKE_REVIEWER_BEARER_TOKEN", "reviewer-session")
    args = Namespace(reviewer_api_key=None, reviewer_bearer_token=None)

    assert module.reviewer_headers(args) == {"Authorization": "Bearer reviewer-session"}


def test_strategy_review_choose_recommendation_uses_requested_placeholder():
    module = _load_script()

    assert module.choose_recommendation([], "rec-123") == {"id": "rec-123"}


def test_strategy_review_choose_target_status_avoids_noop_status_change():
    module = _load_script()

    assert module.choose_target_status("accepted", "accepted") == "in_progress"
    assert module.choose_target_status("proposed", "accepted") == "accepted"


def test_strategy_review_build_bodies_include_run_label():
    module = _load_script()
    args = Namespace(comment_body=None, status_note=None, run_label="run-1")

    assert module.build_comment_body(args) == "Content Intelligence strategy review smoke test run-1: reviewer note"
    assert module.build_status_note(args, original_status="proposed", target_status="accepted") == (
        "Content Intelligence strategy review smoke test run-1: proposed -> accepted"
    )


def test_strategy_review_validate_comment_event_accepts_round_trip():
    module = _load_script()

    assert module.validate_comment_event(
        _comment_event(),
        recommendation_id="rec-1",
        expected_body="review note",
        expected_actor_user_id="reviewer",
    ) == []


def test_strategy_review_validate_comment_event_rejects_missing_actor_and_timestamp():
    module = _load_script()

    assert module.validate_comment_event(
        _comment_event(actor_user_id=None, created_at="bad-date"),
        recommendation_id="rec-1",
        expected_body="review note",
        expected_actor_user_id=None,
    ) == [
        "comment event did not expose actor_user_id",
        "comment event did not expose a valid created_at timestamp",
    ]


def test_strategy_review_validate_status_response_accepts_actor_and_timestamp():
    module = _load_script()

    assert module.validate_status_response(
        {
            "id": "rec-1",
            "status": "accepted",
            "status_updated_by_user_id": "reviewer",
            "status_updated_at": "2026-06-05T12:01:00Z",
        },
        recommendation_id="rec-1",
        target_status="accepted",
        expected_actor_user_id="reviewer",
    ) == []


def test_strategy_review_find_and_validate_status_event():
    module = _load_script()
    event = module.find_status_event(
        [_status_event()],
        recommendation_id="rec-1",
        target_status="accepted",
        note="ready",
    )

    assert event["id"] == "status-event"
    assert module.validate_status_event(
        event,
        expected_actor_user_id="reviewer",
        original_status="proposed",
        target_status="accepted",
    ) == []


def test_strategy_review_validate_status_event_rejects_missing_event():
    module = _load_script()

    assert module.validate_status_event(
        None,
        expected_actor_user_id="reviewer",
        original_status="proposed",
        target_status="accepted",
    ) == ["recommendation review history is missing the status_change event"]


def test_strategy_review_find_and_validate_comment_audit():
    module = _load_script()
    event = module.find_review_audit_event(
        [_comment_audit()],
        project_id="proj-1",
        recommendation_id="rec-1",
        event_type="strategy_recommendation_review_comment",
        review_event_id="comment-event",
        review_event_type="comment",
        expected_actor_user_id="reviewer",
    )

    assert event["id"] == "comment-audit"
    assert module.validate_comment_audit_event(event, expected_actor_user_id="reviewer") == []


def test_strategy_review_find_and_validate_status_audit():
    module = _load_script()
    event = module.find_review_audit_event(
        [_status_audit()],
        project_id="proj-1",
        recommendation_id="rec-1",
        event_type="strategy_recommendation_status_changed",
        review_event_id="status-event",
        review_event_type="status_change",
        expected_actor_user_id="reviewer",
    )

    assert event["id"] == "status-audit"
    assert module.validate_status_audit_event(
        event,
        original_status="proposed",
        target_status="accepted",
        expected_actor_user_id="reviewer",
    ) == []


def test_strategy_review_validate_status_audit_rejects_wrong_previous_current():
    module = _load_script()

    errors = module.validate_status_audit_event(
        _status_audit(event_metadata={"previous": {"status": "accepted"}, "current": {"status": "accepted"}}),
        original_status="proposed",
        target_status="accepted",
        expected_actor_user_id="reviewer",
    )

    assert errors == ["status audit event did not preserve previous/current status"]


def test_strategy_review_find_review_notification_matches_event_and_rec():
    module = _load_script()
    notifications = [
        {
            "id": "old-notification",
            "notification_type": "strategy_recommendation_comment",
            "user_id": "initiator",
            "resource_type": "strategy_recommendation",
            "resource_id": "rec-1",
            "event_id": "comment-event",
            "notification_metadata": {"recommendation_id": "rec-1"},
        },
        {
            "id": "new-notification",
            "notification_type": "strategy_recommendation_comment",
            "user_id": "initiator",
            "resource_type": "strategy_recommendation",
            "resource_id": "rec-1",
            "event_id": "comment-event",
            "notification_metadata": {"recommendation_id": "rec-1"},
        },
    ]

    assert module.find_review_notification(
        notifications,
        notification_type="strategy_recommendation_comment",
        user_id="initiator",
        recommendation_id="rec-1",
        event_id="comment-event",
        exclude_ids={"old-notification"},
    )["id"] == "new-notification"


def test_strategy_review_parse_args_defaults_expected_reviewer_from_api_user(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_API_TOKEN_USER_ID", "api-user")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-strategy-review.py",
            "--project-id",
            "proj-1",
            "--expect-notifications",
            "--initiator-user-id",
            "initiator",
            "--keep-status",
        ],
    )

    args = module.parse_args()

    assert args.expected_reviewer_user_id == "api-user"
    assert args.expect_notifications is True
    assert args.initiator_user_id == "initiator"
    assert args.keep_status is True


def test_strategy_review_parse_args_rejects_invalid_limits(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-strategy-review.py",
            "--project-id",
            "proj-1",
            "--audit-event-limit",
            "0",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()
