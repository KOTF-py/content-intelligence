import importlib.util
import sys
from argparse import Namespace
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "smoke-test-project-membership.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("membership_smoke", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_membership_smoke_admin_headers_fall_back_to_shared_api_token(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_API_TOKEN", "shared-admin-token")
    args = Namespace(admin_api_key=None, admin_bearer_token=None)

    assert module.admin_headers(args) == {"X-API-Key": "shared-admin-token"}


def test_membership_smoke_viewer_headers_do_not_fall_back_to_shared_api_token(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_API_TOKEN", "shared-admin-token")
    args = Namespace(viewer_bearer_token=None)

    assert module.viewer_headers(args) == {}


def test_membership_smoke_viewer_headers_prefer_explicit_bearer(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_MEMBERSHIP_SMOKE_VIEWER_BEARER_TOKEN", "env-viewer")
    args = Namespace(viewer_bearer_token="arg-viewer")

    assert module.viewer_headers(args) == {"Authorization": "Bearer arg-viewer"}


def test_membership_smoke_project_admin_headers_prefer_explicit_bearer(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_MEMBERSHIP_SMOKE_PROJECT_ADMIN_BEARER_TOKEN", "env-admin")
    args = Namespace(project_admin_bearer_token="arg-admin")

    assert module.project_admin_headers(args) == {"Authorization": "Bearer arg-admin"}


def test_membership_smoke_member_payload_strips_optional_fields():
    module = _load_script()

    assert module.member_payload(
        user_id=" user_viewer ",
        role="viewer",
        email=" viewer@example.com ",
        display_name=" Smoke Viewer ",
    ) == {
        "user_id": "user_viewer",
        "role": "viewer",
        "email": "viewer@example.com",
        "display_name": "Smoke Viewer",
    }


def test_membership_smoke_validate_access_results_accepts_expected_statuses():
    module = _load_script()
    statuses = {
        "viewer_project": 200,
        "viewer_members": 200,
        "viewer_editor_endpoint": 403,
        "editor_project": 200,
        "editor_members": 200,
        "editor_source_missing": 404,
        "editor_admin_endpoint": 403,
        "outsider_project": 403,
    }

    assert module.validate_access_results(statuses) == []


def test_membership_smoke_validate_access_results_rejects_viewer_editor_access():
    module = _load_script()
    statuses = {
        "viewer_project": 200,
        "viewer_members": 200,
        "viewer_editor_endpoint": 404,
        "editor_project": 200,
        "editor_members": 200,
        "editor_source_missing": 404,
        "editor_admin_endpoint": 403,
    }

    assert module.validate_access_results(statuses) == [
        "viewer_editor_endpoint expected HTTP 403, got 404"
    ]


def test_membership_smoke_validate_access_results_accepts_project_admin_probe():
    module = _load_script()
    statuses = {
        "viewer_project": 200,
        "viewer_members": 200,
        "viewer_editor_endpoint": 403,
        "editor_project": 200,
        "editor_members": 200,
        "editor_source_missing": 404,
        "editor_admin_endpoint": 403,
        "project_admin_project": 200,
        "project_admin_members": 200,
        "project_admin_create_member": 201,
        "project_admin_delete_member": 204,
    }

    assert module.validate_access_results(statuses) == []


def test_membership_smoke_validate_access_results_requires_project_admin_probe_cleanup():
    module = _load_script()
    statuses = {
        "viewer_project": 200,
        "viewer_members": 200,
        "viewer_editor_endpoint": 403,
        "editor_project": 200,
        "editor_members": 200,
        "editor_source_missing": 404,
        "editor_admin_endpoint": 403,
        "project_admin_project": 200,
        "project_admin_members": 200,
        "project_admin_create_member": 201,
    }

    assert module.validate_access_results(statuses) == [
        "project_admin_delete_member was not checked after project-admin create probe"
    ]


def test_membership_smoke_validate_existing_project_admin_member_accepts_admin():
    module = _load_script()

    assert module.validate_existing_project_admin_member(
        [{"user_id": "user_admin", "role": "admin"}],
        "user_admin",
    ) == []


def test_membership_smoke_validate_existing_project_admin_member_rejects_missing_or_non_admin():
    module = _load_script()

    assert module.validate_existing_project_admin_member([], "user_admin") == [
        "project admin user 'user_admin' is not in the project member roster"
    ]
    assert module.validate_existing_project_admin_member(
        [{"user_id": "user_admin", "role": "editor"}],
        "user_admin",
    ) == [
        "project admin user 'user_admin' has project role 'editor', expected 'admin'"
    ]


def test_membership_smoke_validate_audit_events_accepts_created_and_removed_member():
    module = _load_script()
    events = [
        {
            "project_id": "proj-1",
            "event_type": "project_member_added",
            "event_metadata": {
                "member_id": "member-viewer",
                "target_user_id": "user_viewer",
                "role": "viewer",
            },
        },
        {
            "project_id": "proj-1",
            "event_type": "project_member_removed",
            "event_metadata": {
                "member_id": "member-viewer",
                "target_user_id": "user_viewer",
                "role": "viewer",
            },
        },
    ]

    assert module.validate_membership_audit_events(
        events,
        project_id="proj-1",
        viewer_member={"id": "member-viewer", "user_id": "user_viewer", "role": "viewer"},
        editor_member=None,
        viewer_created=True,
        editor_created=False,
        restore_snapshots=[],
        cleanup_expected=True,
    ) == []


def test_membership_smoke_validate_audit_events_requires_cleanup_event():
    module = _load_script()
    events = [
        {
            "project_id": "proj-1",
            "event_type": "project_member_added",
            "event_metadata": {
                "member_id": "member-viewer",
                "target_user_id": "user_viewer",
                "role": "viewer",
            },
        }
    ]

    assert module.validate_membership_audit_events(
        events,
        project_id="proj-1",
        viewer_member={"id": "member-viewer", "user_id": "user_viewer", "role": "viewer"},
        editor_member=None,
        viewer_created=True,
        editor_created=False,
        restore_snapshots=[],
        cleanup_expected=True,
    ) == [
        "audit events did not include project_member_removed for viewer removal member_id='member-viewer'"
    ]


def test_membership_smoke_validate_audit_events_accepts_project_admin_probe_member():
    module = _load_script()
    events = [
        {
            "project_id": "proj-1",
            "event_type": "project_member_added",
            "event_metadata": {
                "member_id": "member-probe",
                "target_user_id": "csip-smoke-project-admin-probe-1",
                "role": "viewer",
            },
        },
        {
            "project_id": "proj-1",
            "event_type": "project_member_removed",
            "event_metadata": {
                "member_id": "member-probe",
                "target_user_id": "csip-smoke-project-admin-probe-1",
                "role": "viewer",
            },
        },
    ]

    assert module.validate_membership_audit_events(
        events,
        project_id="proj-1",
        viewer_member=None,
        editor_member=None,
        viewer_created=False,
        editor_created=False,
        restore_snapshots=[],
        cleanup_expected=True,
        project_admin_probe_member={
            "id": "member-probe",
            "user_id": "csip-smoke-project-admin-probe-1",
            "role": "viewer",
        },
    ) == []


def test_membership_smoke_validate_audit_events_accepts_existing_member_restore():
    module = _load_script()
    events = [
        {
            "project_id": "proj-1",
            "event_type": "project_member_updated",
            "event_metadata": {
                "member_id": "member-editor",
                "target_user_id": "user_editor",
                "role": "editor",
                "current": {
                    "email": "editor@example.com",
                    "display_name": "Smoke Editor",
                    "role": "editor",
                },
            },
        },
        {
            "project_id": "proj-1",
            "event_type": "project_member_updated",
            "event_metadata": {
                "member_id": "member-editor",
                "target_user_id": "user_editor",
                "role": "viewer",
                "current": {
                    "email": "old@example.com",
                    "display_name": "Old Name",
                    "role": "viewer",
                },
            },
        },
    ]

    assert module.validate_membership_audit_events(
        events,
        project_id="proj-1",
        viewer_member=None,
        editor_member={
            "id": "member-editor",
            "user_id": "user_editor",
            "email": "editor@example.com",
            "display_name": "Smoke Editor",
            "role": "editor",
        },
        viewer_created=False,
        editor_created=False,
        restore_snapshots=[
            {
                "id": "member-editor",
                "user_id": "user_editor",
                "email": "old@example.com",
                "display_name": "Old Name",
                "role": "viewer",
            }
        ],
        cleanup_expected=True,
    ) == []


def test_membership_smoke_parse_args_rejects_same_user(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-project-membership.py",
            "--project-id",
            "proj-1",
            "--viewer-user-id",
            "user_same",
            "--editor-user-id",
            "user_same",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_membership_smoke_parse_args_rejects_project_admin_matching_viewer_or_editor(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-project-membership.py",
            "--project-id",
            "proj-1",
            "--viewer-user-id",
            "user_viewer",
            "--editor-user-id",
            "user_editor",
            "--project-admin-user-id",
            "user_editor",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_membership_smoke_parse_args_rejects_invalid_audit_event_limit(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-project-membership.py",
            "--project-id",
            "proj-1",
            "--viewer-user-id",
            "user_viewer",
            "--editor-user-id",
            "user_editor",
            "--audit-event-limit",
            "0",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_membership_smoke_parse_args_rejects_invalid_timeout(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-project-membership.py",
            "--project-id",
            "proj-1",
            "--viewer-user-id",
            "user_viewer",
            "--editor-user-id",
            "user_editor",
            "--timeout-seconds",
            "0",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()
