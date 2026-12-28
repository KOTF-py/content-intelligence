import importlib.util
import sys
from argparse import Namespace
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "smoke-test-billing-override.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("billing_override_smoke", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_billing_smoke_admin_headers_fall_back_to_shared_api_token(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_API_TOKEN", "shared-admin-token")
    args = Namespace(admin_api_key=None, admin_bearer_token=None)

    assert module.admin_headers(args) == {"X-API-Key": "shared-admin-token"}


def test_billing_smoke_status_headers_fall_back_to_admin_headers():
    module = _load_script()
    args = Namespace(status_api_key=None, status_bearer_token=None)
    admin = {"X-API-Key": "admin-token"}

    assert module.status_headers(args, admin) == admin


def test_billing_smoke_snapshot_and_restore_payload_preserve_override_fields():
    module = _load_script()
    project = {
        "billing_mode_override": "internal_contract",
        "billing_plan_override": "pro",
        "billing_override_notes": "Annual invoice",
    }

    snapshot = module.snapshot_override(project)

    assert snapshot == {
        "billing_mode_override": "internal_contract",
        "billing_plan_override": "pro",
        "notes": "Annual invoice",
    }
    assert module.restore_override_payload(snapshot) == snapshot


def test_billing_smoke_disabled_target_clears_plan_override():
    module = _load_script()
    args = Namespace(target_mode="disabled", target_plan="enterprise", override_note=None, run_label="run-1")

    assert module.target_override_payload(args) == {
        "billing_mode_override": "disabled",
        "billing_plan_override": None,
        "notes": "Content Intelligence billing override smoke test run-1",
    }


def test_billing_smoke_internal_contract_target_uses_requested_plan():
    module = _load_script()
    args = Namespace(
        target_mode="internal_contract",
        target_plan="pro",
        override_note="Contract smoke",
        run_label="run-1",
    )

    assert module.target_override_payload(args) == {
        "billing_mode_override": "internal_contract",
        "billing_plan_override": "pro",
        "notes": "Contract smoke",
    }


def test_billing_smoke_validate_disabled_status_accepts_unmetered_project_override():
    module = _load_script()
    status = {
        "project_id": "project-1",
        "billing_mode": "disabled",
        "configured_billing_mode": "stripe",
        "billing_scope": "project",
        "usage_scope": "project",
        "payment_gateway_enabled": False,
        "plan": "enterprise",
        "limits": {"max_projects": None, "pages_per_month": None, "api_calls_per_day": None},
        "project_override": {"billing_mode_override": "disabled", "billing_plan_override": None},
    }

    assert module.validate_billing_status(
        status,
        project_id="project-1",
        target_mode="disabled",
        target_plan="enterprise",
        require_global_stripe=True,
    ) == []


def test_billing_smoke_validate_status_rejects_gateway_enabled():
    module = _load_script()
    status = {
        "project_id": "project-1",
        "billing_mode": "disabled",
        "configured_billing_mode": "stripe",
        "billing_scope": "project",
        "usage_scope": "project",
        "payment_gateway_enabled": True,
        "plan": "enterprise",
        "limits": {"max_projects": None, "pages_per_month": None, "api_calls_per_day": None},
        "project_override": {"billing_mode_override": "disabled", "billing_plan_override": None},
    }

    assert module.validate_billing_status(
        status,
        project_id="project-1",
        target_mode="disabled",
        target_plan="enterprise",
        require_global_stripe=True,
    ) == ["payment_gateway_enabled expected false for non-gateway project override"]


def test_billing_smoke_validate_checkout_blocked_accepts_project_gateway_detail():
    module = _load_script()

    assert module.validate_checkout_blocked_response(
        {"detail": "Payment gateway is disabled for this project"},
        require_project_gateway_detail=True,
    ) == []


def test_billing_smoke_validate_checkout_blocked_rejects_wrong_detail_for_global_stripe():
    module = _load_script()

    assert module.validate_checkout_blocked_response(
        {"detail": "Stripe billing is not enabled"},
        require_project_gateway_detail=True,
    ) == [
        ("project checkout block detail expected "
        "'Payment gateway is disabled for this project', got "
        "'Stripe billing is not enabled'")
    ]


def test_billing_smoke_validate_checkout_blocked_rejects_checkout_url():
    module = _load_script()

    assert module.validate_checkout_blocked_response(
        {"checkout_url": "https://checkout.example/session"},
        require_project_gateway_detail=False,
    ) == [
        "project checkout response unexpectedly included checkout_url",
        "project checkout block response did not include detail",
    ]


def test_billing_smoke_validate_portal_blocked_accepts_project_gateway_detail():
    module = _load_script()

    assert module.validate_portal_blocked_response(
        {"detail": "Payment gateway is disabled for this project"},
        require_project_gateway_detail=True,
    ) == []


def test_billing_smoke_validate_portal_blocked_rejects_wrong_detail_for_global_stripe():
    module = _load_script()

    assert module.validate_portal_blocked_response(
        {"detail": "Stripe billing is not enabled"},
        require_project_gateway_detail=True,
    ) == [
        ("project billing portal block detail expected "
        "'Payment gateway is disabled for this project', got "
        "'Stripe billing is not enabled'")
    ]


def test_billing_smoke_validate_portal_blocked_rejects_portal_url():
    module = _load_script()

    assert module.validate_portal_blocked_response(
        {"portal_url": "https://billing.example/portal"},
        require_project_gateway_detail=False,
    ) == [
        "project billing portal response unexpectedly included portal_url",
        "project billing portal block response did not include detail",
    ]


def test_billing_smoke_skip_checkout_alias_skips_gateway_session_checks(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-billing-override.py",
            "--project-id",
            "project-1",
            "--skip-checkout-block-check",
        ],
    )

    assert module.parse_args().skip_gateway_session_block_check is True


def test_billing_smoke_validate_audit_events_accepts_apply_and_restore():
    module = _load_script()
    target = {
        "billing_mode_override": "disabled",
        "billing_plan_override": None,
        "notes": "Content Intelligence billing override smoke test run-1",
    }
    restore = {
        "billing_mode_override": None,
        "billing_plan_override": None,
        "notes": None,
    }
    body = {
        "total": 2,
        "events": [
            {
                "project_id": "project-1",
                "event_type": "project_billing_override_updated",
                "event_metadata": {"previous": target, "current": restore},
            },
            {
                "project_id": "project-1",
                "event_type": "project_billing_override_updated",
                "event_metadata": {"previous": restore, "current": target},
            },
        ],
    }

    assert module.validate_billing_override_audit_events(
        body,
        project_id="project-1",
        target_payload=target,
        restore_payload=restore,
        require_restore_event=True,
    ) == []


def test_billing_smoke_validate_audit_events_rejects_missing_restore_state():
    module = _load_script()
    target = {
        "billing_mode_override": "disabled",
        "billing_plan_override": None,
        "notes": "Content Intelligence billing override smoke test run-1",
    }
    restore = {
        "billing_mode_override": None,
        "billing_plan_override": None,
        "notes": None,
    }
    body = {
        "total": 1,
        "events": [
            {
                "project_id": "project-1",
                "event_type": "project_billing_override_updated",
                "event_metadata": {"previous": restore, "current": target},
            }
        ],
    }

    assert module.validate_billing_override_audit_events(
        body,
        project_id="project-1",
        target_payload=target,
        restore_payload=restore,
        require_restore_event=True,
    ) == ["audit events did not include the restored billing override state"]


def test_billing_smoke_validate_audit_events_rejects_wrong_project_and_missing_metadata():
    module = _load_script()
    target = {
        "billing_mode_override": "disabled",
        "billing_plan_override": None,
        "notes": "Content Intelligence billing override smoke test run-1",
    }
    body = {
        "total": 2,
        "events": [
            {
                "project_id": "other-project",
                "event_type": "project_billing_override_updated",
                "event_metadata": {"current": target},
            },
            {
                "project_id": "project-1",
                "event_type": "project_delete_completed",
                "event_metadata": {"current": target},
            },
        ],
    }

    assert module.validate_billing_override_audit_events(
        body,
        project_id="project-1",
        target_payload=target,
        restore_payload=None,
        require_restore_event=False,
    ) == ["audit events did not include project_billing_override_updated for the project"]


def test_billing_smoke_validate_audit_events_requires_previous_current_metadata():
    module = _load_script()
    target = {
        "billing_mode_override": "disabled",
        "billing_plan_override": None,
        "notes": "Content Intelligence billing override smoke test run-1",
    }
    body = {
        "total": 1,
        "events": [
            {
                "project_id": "project-1",
                "event_type": "project_billing_override_updated",
                "event_metadata": {"current": target},
            }
        ],
    }

    assert module.validate_billing_override_audit_events(
        body,
        project_id="project-1",
        target_payload=target,
        restore_payload=None,
        require_restore_event=False,
    ) == ["billing override audit event missing previous/current metadata"]


def test_billing_smoke_parse_args_rejects_disabled_non_enterprise_plan(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-billing-override.py",
            "--project-id",
            "project-1",
            "--target-mode",
            "disabled",
            "--target-plan",
            "pro",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_billing_smoke_parse_args_defaults_to_audit_event_check(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        ["smoke-test-billing-override.py", "--project-id", "project-1"],
    )

    args = module.parse_args()

    assert args.skip_audit_event_check is False
    assert args.audit_event_limit == 25


def test_billing_smoke_parse_args_rejects_invalid_audit_event_limit(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-billing-override.py",
            "--project-id",
            "project-1",
            "--audit-event-limit",
            "0",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_billing_smoke_parse_args_rejects_invalid_project_list_limit(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-billing-override.py",
            "--project-id",
            "project-1",
            "--admin-project-list-limit",
            "0",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()
