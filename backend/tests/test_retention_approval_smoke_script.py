import importlib.util
import sys
from argparse import Namespace
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "smoke-test-retention-approval.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("retention_smoke", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_retention_smoke_requester_headers_prefer_explicit_args(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_RETENTION_SMOKE_REQUESTER_API_KEY", "env-requester")
    monkeypatch.setenv("CSIP_API_TOKEN", "env-shared")
    args = Namespace(requester_api_key="arg-requester", requester_bearer_token="bearer")

    assert module.requester_headers(args) == {
        "X-API-Key": "arg-requester",
        "Authorization": "Bearer bearer",
    }


def test_retention_smoke_reviewer_headers_do_not_fall_back_to_shared_api_token(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_API_TOKEN", "env-shared")
    args = Namespace(reviewer_api_key=None, reviewer_bearer_token=None)

    assert module.reviewer_headers(args) == {}


def test_validate_final_approval_requires_consumed_status_for_regulated_flow():
    module = _load_script()
    approval = {
        "id": "approval-1",
        "status": "approved",
        "reviewed_by_user_id": "peer-admin",
        "consumed_by_user_id": None,
    }

    assert module.validate_final_approval(approval, expect_consumed=True) == [
        "expected approval status consumed, got 'approved'"
    ]


def test_validate_final_approval_accepts_consumed_peer_reviewed_request():
    module = _load_script()
    approval = {
        "id": "approval-1",
        "status": "consumed",
        "reviewed_by_user_id": "peer-admin",
        "consumed_by_user_id": "requester-admin",
    }

    assert module.validate_final_approval(approval, expect_consumed=True) == []


def test_retention_smoke_parse_args_rejects_invalid_timeout(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        ["smoke-test-retention-approval.py", "--project-id", "proj-1", "--timeout-seconds", "0"],
    )

    with pytest.raises(SystemExit):
        module.parse_args()
