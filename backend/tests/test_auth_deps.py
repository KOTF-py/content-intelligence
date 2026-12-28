import asyncio
from types import SimpleNamespace
from typing import ClassVar

import pytest
from fastapi import HTTPException

from api import deps
from config import Settings


class DummyRequest:
    method = "GET"
    url = "http://testserver/api/v1/projects"
    headers: ClassVar[dict] = {"authorization": "Bearer clerk-token"}

    def __init__(self):
        self.state = SimpleNamespace()


def test_verify_auth_rejects_anonymous_when_not_explicitly_enabled(monkeypatch):
    monkeypatch.setattr(deps.settings, "api_token", None)
    monkeypatch.setattr(deps.settings, "api_token_org_id", None, raising=False)
    monkeypatch.setattr(deps.settings, "api_token_user_id", "api", raising=False)
    monkeypatch.setattr(deps.settings, "clerk_secret_key", None)
    monkeypatch.setattr(deps.settings, "allow_anonymous_auth", False, raising=False)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(deps.verify_auth(request=DummyRequest(), authorization=None, x_api_key=None))

    assert exc.value.status_code == 401


def test_settings_reject_wildcard_cors_with_credentials():
    with pytest.raises(ValueError, match="CSIP_CORS_ORIGINS"):
        Settings(debug=True, cors_origins="*")


def test_verify_auth_allows_anonymous_when_explicitly_enabled(monkeypatch):
    monkeypatch.setattr(deps.settings, "api_token", None)
    monkeypatch.setattr(deps.settings, "api_token_org_id", None, raising=False)
    monkeypatch.setattr(deps.settings, "api_token_user_id", "api", raising=False)
    monkeypatch.setattr(deps.settings, "anonymous_role", "owner", raising=False)
    monkeypatch.setattr(deps.settings, "clerk_secret_key", None)
    monkeypatch.setattr(deps.settings, "allow_anonymous_auth", True, raising=False)

    result = asyncio.run(deps.verify_auth(request=DummyRequest(), authorization=None, x_api_key=None))

    assert result == {"org_id": "default", "user_id": "anonymous", "role": "owner"}


def test_verify_auth_accepts_api_token_header(monkeypatch):
    monkeypatch.setattr(deps.settings, "api_token", "test-secret")
    monkeypatch.setattr(deps.settings, "api_token_org_id", "org_csip", raising=False)
    monkeypatch.setattr(deps.settings, "api_token_user_id", "svc_csip", raising=False)
    monkeypatch.setattr(deps.settings, "api_token_role", "owner", raising=False)
    monkeypatch.setattr(deps.settings, "clerk_secret_key", None)
    monkeypatch.setattr(deps.settings, "allow_anonymous_auth", False, raising=False)

    result = asyncio.run(deps.verify_auth(request=DummyRequest(), x_api_key="test-secret"))

    assert result == {"org_id": "org_csip", "user_id": "svc_csip", "role": "owner"}


def test_verify_auth_rejects_api_token_without_org_context(monkeypatch):
    monkeypatch.setattr(deps.settings, "api_token", "test-secret")
    monkeypatch.setattr(deps.settings, "api_token_org_id", None, raising=False)
    monkeypatch.setattr(deps.settings, "api_token_user_id", "api", raising=False)
    monkeypatch.setattr(deps.settings, "clerk_secret_key", None)
    monkeypatch.setattr(deps.settings, "allow_anonymous_auth", False, raising=False)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(deps.verify_auth(request=DummyRequest(), authorization=None, x_api_key="test-secret"))

    assert exc.value.status_code == 401


def test_verify_auth_rejects_api_token_in_bearer_header_without_clerk(monkeypatch):
    monkeypatch.setattr(deps.settings, "api_token", "test-secret")
    monkeypatch.setattr(deps.settings, "api_token_org_id", "org_csip", raising=False)
    monkeypatch.setattr(deps.settings, "api_token_user_id", "svc_csip", raising=False)
    monkeypatch.setattr(deps.settings, "clerk_secret_key", None)
    monkeypatch.setattr(deps.settings, "allow_anonymous_auth", False, raising=False)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(deps.verify_auth(request=DummyRequest(), authorization="Bearer test-secret", x_api_key=None))

    assert exc.value.status_code == 401


def test_verify_auth_rejects_bearer_without_clerk_configuration(monkeypatch):
    monkeypatch.setattr(deps.settings, "api_token", None)
    monkeypatch.setattr(deps.settings, "api_token_org_id", None, raising=False)
    monkeypatch.setattr(deps.settings, "api_token_user_id", "api", raising=False)
    monkeypatch.setattr(deps.settings, "clerk_secret_key", None)
    monkeypatch.setattr(deps.settings, "allow_anonymous_auth", False, raising=False)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(deps.verify_auth(request=DummyRequest(), authorization="Bearer clerk-token", x_api_key=None))

    assert exc.value.status_code == 401


def test_verify_auth_accepts_verified_clerk_session(monkeypatch):
    monkeypatch.setattr(deps.settings, "api_token", None)
    monkeypatch.setattr(deps.settings, "api_token_org_id", None, raising=False)
    monkeypatch.setattr(deps.settings, "api_token_user_id", "api", raising=False)
    monkeypatch.setattr(deps.settings, "clerk_secret_key", "sk_test_clerk")
    monkeypatch.setattr(deps.settings, "allow_anonymous_auth", False, raising=False)
    monkeypatch.setattr(
        deps,
        "_verify_clerk_request",
        lambda request: {"org_id": "org_123", "user_id": "user_123", "role": "editor"},
        raising=False,
    )

    result = asyncio.run(deps.verify_auth(request=DummyRequest(), authorization="Bearer clerk-token"))

    assert result == {"org_id": "org_123", "user_id": "user_123", "role": "editor"}
