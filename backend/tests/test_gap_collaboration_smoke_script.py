import importlib.util
import sys
from argparse import Namespace
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "smoke-test-gap-collaboration.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("gap_collaboration_smoke", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_gap_smoke_admin_headers_fall_back_to_shared_api_token(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_API_TOKEN", "shared-admin-token")
    args = Namespace(admin_api_key=None, admin_bearer_token=None)

    assert module.admin_headers(args) == {"X-API-Key": "shared-admin-token"}


def test_gap_smoke_commenter_headers_do_not_fall_back_to_shared_api_token(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_API_TOKEN", "shared-admin-token")
    args = Namespace(commenter_bearer_token=None)

    assert module.commenter_headers(args) == {}


def test_gap_smoke_choose_gap_uses_requested_gap_even_if_list_is_empty():
    module = _load_script()

    assert module.choose_gap([], "gap-123") == {"id": "gap-123"}


def test_gap_smoke_choose_gap_uses_first_gap_with_id():
    module = _load_script()

    assert module.choose_gap([{}, {"id": "gap-1", "topic": "Topic"}]) == {
        "id": "gap-1",
        "topic": "Topic",
    }


def test_gap_smoke_build_comment_body_mentions_target_user():
    module = _load_script()
    args = Namespace(comment_body=None, run_label="run-1", mention_user_id="user_mentioned")

    assert module.build_comment_body(args) == (
        "Content Intelligence gap collaboration smoke test run-1: please review @user_mentioned"
    )


def test_gap_smoke_mention_member_role_stays_viewer_for_comment_only_drills():
    module = _load_script()

    assert module.mention_member_role(Namespace(verify_assignment_notifications=False)) == "viewer"


def test_gap_smoke_mention_member_role_allows_assignment_notification_drills():
    module = _load_script()

    assert module.mention_member_role(Namespace(verify_assignment_notifications=True)) == "contributor"


def test_gap_smoke_validate_comment_response_accepts_valid_mention():
    module = _load_script()
    comment = {
        "id": "comment-1",
        "gap_id": "gap-1",
        "body": "hello @user_mentioned",
        "event_type": "comment",
        "actor_user_id": "user_commenter",
        "created_at": "2026-06-05T12:00:00Z",
        "mentioned_user_ids": ["user_mentioned"],
        "mentions": [{"user_id": "user_mentioned"}],
    }

    assert module.validate_comment_response(
        comment,
        expected_body="hello @user_mentioned",
        gap_id="gap-1",
        commenter_user_id="user_commenter",
        mention_user_id="user_mentioned",
    ) == []


def test_gap_smoke_validate_comment_response_rejects_missing_mention():
    module = _load_script()
    comment = {
        "id": "comment-1",
        "gap_id": "gap-1",
        "body": "hello @nobody",
        "event_type": "comment",
        "actor_user_id": "other-user",
        "created_at": "not-a-date",
        "mentioned_user_ids": [],
        "mentions": [],
    }

    assert module.validate_comment_response(
        comment,
        expected_body="hello @nobody",
        gap_id="gap-1",
        commenter_user_id="user_commenter",
        mention_user_id="user_mentioned",
    ) == [
        "comment actor_user_id did not match commenter user",
        "comment did not expose a valid created_at timestamp",
        "comment did not mention user 'user_mentioned'",
        "comment mentions payload is missing user 'user_mentioned'",
    ]


def test_gap_smoke_find_gap_mention_notification_matches_created_comment():
    module = _load_script()
    notifications = [
        {
            "id": "notification-1",
            "notification_type": "gap_mention",
            "user_id": "user_mentioned",
            "resource_type": "gap",
            "resource_id": "gap-1",
            "event_id": "comment-1",
        }
    ]

    assert module.find_gap_mention_notification(
        notifications,
        gap_id="gap-1",
        comment_id="comment-1",
        mention_user_id="user_mentioned",
    )["id"] == "notification-1"


def test_gap_smoke_find_gap_notification_ignores_baseline_and_matches_metadata():
    module = _load_script()
    notifications = [
        {
            "id": "old-notification",
            "notification_type": "gap_assigned",
            "user_id": "user_mentioned",
            "resource_type": "gap",
            "resource_id": "gap-1",
            "notification_metadata": {"assigned_to_user_id": "user_mentioned"},
        },
        {
            "id": "new-notification",
            "notification_type": "gap_assigned",
            "user_id": "user_mentioned",
            "resource_type": "gap",
            "resource_id": "gap-1",
            "notification_metadata": {"assigned_to_user_id": "user_mentioned"},
        },
    ]

    assert module.find_gap_notification(
        notifications,
        notification_type="gap_assigned",
        gap_id="gap-1",
        user_id="user_mentioned",
        exclude_ids={"old-notification"},
        metadata={"assigned_to_user_id": "user_mentioned"},
    )["id"] == "new-notification"


def test_gap_smoke_validate_mention_notification_requires_actor_event_and_metadata():
    module = _load_script()
    notification = {
        "id": "notification-1",
        "project_id": "proj-1",
        "notification_type": "gap_mention",
        "user_id": "user_mentioned",
        "actor_user_id": "user_commenter",
        "resource_type": "gap",
        "resource_id": "gap-1",
        "event_id": "comment-1",
        "created_at": "2026-06-05T12:00:01Z",
        "notification_metadata": {
            "gap_id": "gap-1",
            "comment_id": "comment-1",
            "mentions": [{"user_id": "user_mentioned"}],
        },
    }

    assert module.validate_gap_mention_notification(
        notification,
        project_id="proj-1",
        gap_id="gap-1",
        comment_id="comment-1",
        commenter_user_id="user_commenter",
        mention_user_id="user_mentioned",
    ) == []


def test_gap_smoke_validate_assignment_notification_requires_event_linked_metadata():
    module = _load_script()
    notification = {
        "id": "notification-1",
        "project_id": "proj-1",
        "notification_type": "gap_assigned",
        "user_id": "user_mentioned",
        "actor_user_id": "admin-user",
        "resource_type": "gap",
        "resource_id": "gap-1",
        "event_id": "gap-event-1",
        "created_at": "2026-06-05T12:00:01Z",
        "notification_metadata": {
            "gap_id": "gap-1",
            "comment_id": "gap-event-1",
            "assigned_to_user_id": "user_mentioned",
            "previous_assignee_user_id": None,
        },
    }

    assert module.validate_gap_assignment_notification(
        notification,
        project_id="proj-1",
        gap_id="gap-1",
        mention_user_id="user_mentioned",
    ) == []


def test_gap_smoke_validate_status_notification_requires_commenter_actor_and_target_status():
    module = _load_script()
    notification = {
        "id": "notification-1",
        "project_id": "proj-1",
        "notification_type": "gap_status_changed",
        "user_id": "user_mentioned",
        "actor_user_id": "user_commenter",
        "resource_type": "gap",
        "resource_id": "gap-1",
        "event_id": "gap-event-2",
        "created_at": "2026-06-05T12:00:02Z",
        "notification_metadata": {
            "gap_id": "gap-1",
            "comment_id": "gap-event-2",
            "assigned_to_user_id": "user_mentioned",
            "from": "open",
            "to": "acknowledged",
        },
    }

    assert module.validate_gap_status_notification(
        notification,
        project_id="proj-1",
        gap_id="gap-1",
        commenter_user_id="user_commenter",
        mention_user_id="user_mentioned",
        target_status="acknowledged",
    ) == []


def test_gap_smoke_validate_assignment_notification_rejects_weak_metadata():
    module = _load_script()
    notification = {
        "project_id": "other-project",
        "notification_type": "gap_assigned",
        "user_id": "user_mentioned",
        "actor_user_id": "user_mentioned",
        "resource_type": "project",
        "resource_id": "other-gap",
        "event_id": "gap-event-1",
        "created_at": "not-a-date",
        "notification_metadata": {
            "gap_id": "other-gap",
            "comment_id": "other-event",
            "assigned_to_user_id": "other-user",
        },
    }

    assert module.validate_gap_assignment_notification(
        notification,
        project_id="proj-1",
        gap_id="gap-1",
        mention_user_id="user_mentioned",
    ) == [
        "gap_assigned notification project_id did not match the smoke project",
        "gap_assigned notification actor_user_id matched the recipient user",
        "gap_assigned notification resource_type expected 'gap'",
        "gap_assigned notification resource_id did not match the smoke gap",
        "gap_assigned notification did not expose a valid created_at timestamp",
        "gap_assigned notification metadata did not include the smoke gap_id",
        "gap_assigned notification metadata did not include the assigned user",
        "gap_assigned notification metadata comment_id did not match event_id",
        "gap_assigned notification metadata did not include previous_assignee_user_id",
    ]


def test_gap_smoke_validate_gap_audit_events_accepts_collaboration_chain():
    module = _load_script()

    assert module.validate_gap_audit_events(
        comment_events=[
            {
                "project_id": "proj-1",
                "actor_user_id": "user_commenter",
                "event_type": "gap_comment_added",
                "created_at": "2026-06-05T12:00:03Z",
                "event_metadata": {
                    "gap_id": "gap-1",
                    "gap_event_id": "comment-1",
                    "gap_event_type": "comment",
                    "mentioned_user_ids": ["user_mentioned"],
                },
            }
        ],
        update_events=[
            {
                "project_id": "proj-1",
                "actor_user_id": "admin-user",
                "event_type": "gap_updated",
                "created_at": "2026-06-05T12:00:04Z",
                "event_metadata": {
                    "gap_id": "gap-1",
                    "gap_event_type": "update",
                    "changes": {
                        "assigned_to_user_id": {
                            "from": None,
                            "to": "user_mentioned",
                        },
                    },
                },
            }
        ],
        status_events=[
            {
                "project_id": "proj-1",
                "actor_user_id": "user_commenter",
                "event_type": "gap_status_changed",
                "created_at": "2026-06-05T12:00:05Z",
                "event_metadata": {
                    "gap_id": "gap-1",
                    "gap_event_type": "status_change",
                    "changes": {"status": {"from": "open", "to": "acknowledged"}},
                },
            }
        ],
        project_id="proj-1",
        gap_id="gap-1",
        comment_id="comment-1",
        commenter_user_id="user_commenter",
        mention_user_id="user_mentioned",
        verify_assignment_notifications=True,
    ) == []


def test_gap_smoke_validate_gap_audit_events_rejects_missing_comment_audit():
    module = _load_script()

    assert module.validate_gap_audit_events(
        comment_events=[],
        update_events=[],
        status_events=[],
        project_id="proj-1",
        gap_id="gap-1",
        comment_id="comment-1",
        commenter_user_id="user_commenter",
        mention_user_id="user_mentioned",
        verify_assignment_notifications=False,
    ) == ["admin audit log is missing the gap_comment_added event for the smoke comment"]


def test_gap_smoke_validate_gap_audit_events_rejects_weak_audit_provenance():
    module = _load_script()

    errors = module.validate_gap_audit_events(
        comment_events=[
            {
                "project_id": "proj-1",
                "actor_user_id": "user_commenter",
                "event_type": "gap_comment_added",
                "created_at": "not-a-date",
                "event_metadata": {
                    "gap_id": "gap-1",
                    "gap_event_id": "comment-1",
                    "gap_event_type": "comment",
                    "mentioned_user_ids": ["user_mentioned"],
                },
            }
        ],
        update_events=[
            {
                "project_id": "proj-1",
                "actor_user_id": "user_mentioned",
                "event_type": "gap_updated",
                "created_at": "not-a-date",
                "event_metadata": {
                    "gap_id": "gap-1",
                    "gap_event_id": "assignment-event-1",
                    "gap_event_type": "update",
                    "changes": {"assigned_to_user_id": {"from": None, "to": "user_mentioned"}},
                },
            }
        ],
        status_events=[
            {
                "project_id": "proj-1",
                "actor_user_id": "user_commenter",
                "event_type": "gap_status_changed",
                "created_at": "not-a-date",
                "event_metadata": {
                    "gap_id": "gap-1",
                    "gap_event_id": "status-event-1",
                    "gap_event_type": "status_change",
                    "changes": {"status": {"from": "open", "to": "acknowledged"}},
                },
            }
        ],
        project_id="proj-1",
        gap_id="gap-1",
        comment_id="comment-1",
        commenter_user_id="user_commenter",
        mention_user_id="user_mentioned",
        verify_assignment_notifications=True,
        assignment_event_id="assignment-event-1",
        status_event_id="status-event-1",
    )

    assert errors == [
        "gap_comment_added audit event did not expose a valid created_at timestamp",
        "gap_updated audit event actor_user_id matched the recipient user",
        "gap_updated audit event did not expose a valid created_at timestamp",
        "gap_status_changed audit event did not expose a valid created_at timestamp",
    ]


def test_gap_smoke_validate_gap_audit_events_rejects_missing_assignment_audit():
    module = _load_script()

    errors = module.validate_gap_audit_events(
        comment_events=[
            {
                "project_id": "proj-1",
                "actor_user_id": "user_commenter",
                "event_type": "gap_comment_added",
                "created_at": "2026-06-05T12:00:03Z",
                "event_metadata": {
                    "gap_id": "gap-1",
                    "gap_event_id": "comment-1",
                    "gap_event_type": "comment",
                    "mentioned_user_ids": ["user_mentioned"],
                },
            }
        ],
        update_events=[
            {
                "project_id": "proj-1",
                "event_type": "gap_updated",
                "event_metadata": {
                    "gap_id": "gap-1",
                    "gap_event_type": "update",
                    "changes": {"assigned_to_user_id": {"from": None, "to": "other-user"}},
                },
            }
        ],
        status_events=[],
        project_id="proj-1",
        gap_id="gap-1",
        comment_id="comment-1",
        commenter_user_id="user_commenter",
        mention_user_id="user_mentioned",
        verify_assignment_notifications=True,
    )

    assert errors == [
        "admin audit log is missing the gap_updated assignee change for the smoke assignment",
        "admin audit log is missing the gap_status_changed event for the smoke acknowledgement",
    ]


def test_gap_smoke_validate_gap_audit_events_requires_notification_event_linkage():
    module = _load_script()

    errors = module.validate_gap_audit_events(
        comment_events=[
            {
                "project_id": "proj-1",
                "actor_user_id": "user_commenter",
                "event_type": "gap_comment_added",
                "created_at": "2026-06-05T12:00:03Z",
                "event_metadata": {
                    "gap_id": "gap-1",
                    "gap_event_id": "comment-1",
                    "gap_event_type": "comment",
                    "mentioned_user_ids": ["user_mentioned"],
                },
            }
        ],
        update_events=[
            {
                "project_id": "proj-1",
                "actor_user_id": "admin-user",
                "event_type": "gap_updated",
                "created_at": "2026-06-05T12:00:04Z",
                "event_metadata": {
                    "gap_id": "gap-1",
                    "gap_event_id": "stale-assignment-event",
                    "gap_event_type": "update",
                    "changes": {"assigned_to_user_id": {"from": None, "to": "user_mentioned"}},
                },
            }
        ],
        status_events=[
            {
                "project_id": "proj-1",
                "actor_user_id": "user_commenter",
                "event_type": "gap_status_changed",
                "created_at": "2026-06-05T12:00:05Z",
                "event_metadata": {
                    "gap_id": "gap-1",
                    "gap_event_id": "stale-status-event",
                    "gap_event_type": "status_change",
                    "changes": {"status": {"from": "open", "to": "acknowledged"}},
                },
            }
        ],
        project_id="proj-1",
        gap_id="gap-1",
        comment_id="comment-1",
        commenter_user_id="user_commenter",
        mention_user_id="user_mentioned",
        verify_assignment_notifications=True,
        assignment_event_id="fresh-assignment-event",
        status_event_id="fresh-status-event",
    )

    assert errors == [
        "admin audit log is missing the gap_updated event linked to the assignment notification",
        "admin audit log is missing the gap_status_changed event linked to the status notification",
    ]


def test_gap_smoke_parse_args_rejects_same_user(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-gap-collaboration.py",
            "--project-id",
            "proj-1",
            "--commenter-user-id",
            "user_same",
            "--mention-user-id",
            "user_same",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_gap_smoke_parse_args_supports_assignment_notification_gate(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-gap-collaboration.py",
            "--project-id",
            "proj-1",
            "--commenter-user-id",
            "user_commenter",
            "--mention-user-id",
            "user_mentioned",
            "--verify-assignment-notifications",
        ],
    )

    args = module.parse_args()

    assert args.verify_assignment_notifications is True
    assert args.audit_event_limit == 25
    assert args.skip_audit_event_check is False


def test_gap_smoke_parse_args_supports_skipping_audit_gate(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-gap-collaboration.py",
            "--project-id",
            "proj-1",
            "--commenter-user-id",
            "user_commenter",
            "--mention-user-id",
            "user_mentioned",
            "--audit-event-limit",
            "100",
            "--skip-audit-event-check",
        ],
    )

    args = module.parse_args()

    assert args.audit_event_limit == 100
    assert args.skip_audit_event_check is True


def test_gap_smoke_parse_args_rejects_invalid_notification_wait(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-gap-collaboration.py",
            "--project-id",
            "proj-1",
            "--commenter-user-id",
            "user_commenter",
            "--mention-user-id",
            "user_mentioned",
            "--notification-wait-seconds",
            "0",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_gap_smoke_parse_args_rejects_invalid_audit_event_limit(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-gap-collaboration.py",
            "--project-id",
            "proj-1",
            "--commenter-user-id",
            "user_commenter",
            "--mention-user-id",
            "user_mentioned",
            "--audit-event-limit",
            "0",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()
