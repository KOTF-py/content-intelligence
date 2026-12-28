from starlette.requests import Request

from rate_limit import csip_rate_limit_key, rate_limit_storage_health


def _request(headers: dict[str, str] | None = None, client: tuple[str, int] = ("203.0.113.10", 4321)) -> Request:
    raw_headers = [
        (key.lower().encode("latin-1"), value.encode("latin-1"))
        for key, value in (headers or {}).items()
    ]
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/strategy/project-1/generate",
            "headers": raw_headers,
            "client": client,
        }
    )


def test_rate_limit_key_prefers_verified_auth_subject():
    request = _request({"authorization": "Bearer ignored"})
    request.state.csip_rate_limit_subject = "clerk:org-1:user-1"

    assert csip_rate_limit_key(request) == "clerk:org-1:user-1"


def test_rate_limit_key_uses_configured_api_subject(monkeypatch):
    monkeypatch.setattr("rate_limit.settings.api_token", "secret-token", raising=False)
    monkeypatch.setattr("rate_limit.settings.api_token_org_id", "org-ops", raising=False)
    monkeypatch.setattr("rate_limit.settings.api_token_user_id", "svc", raising=False)

    assert csip_rate_limit_key(_request({"x-api-key": "secret-token"})) == "api:org-ops:svc"


def test_rate_limit_key_fingerprints_bearer_token_without_leaking_it(monkeypatch):
    monkeypatch.setattr("rate_limit.settings.api_token", None, raising=False)
    monkeypatch.setattr("rate_limit.settings.allow_anonymous_auth", False, raising=False)

    key = csip_rate_limit_key(_request({"authorization": "Bearer clerk-session-token"}))

    assert key.startswith("bearer:")
    assert "clerk-session-token" not in key
    assert key == csip_rate_limit_key(_request({"authorization": "Bearer clerk-session-token"}))


def test_rate_limit_key_falls_back_to_remote_ip(monkeypatch):
    monkeypatch.setattr("rate_limit.settings.api_token", None, raising=False)
    monkeypatch.setattr("rate_limit.settings.allow_anonymous_auth", False, raising=False)

    assert csip_rate_limit_key(_request()) == "ip:203.0.113.10"


def test_rate_limit_storage_health_reports_local_memory_as_noncritical(monkeypatch):
    monkeypatch.setattr("rate_limit.settings.rate_limit_enabled", True, raising=False)
    monkeypatch.setattr("rate_limit.settings.rate_limit_storage_url", None, raising=False)

    health = rate_limit_storage_health()

    assert health["ready"] is True
    assert health["critical"] is False
    assert health["status"] == "local_process"
    assert health["value"] == {"enabled": True, "storage": "memory"}


def test_rate_limit_storage_health_reports_shared_storage_failure(monkeypatch):
    class FailingStorage:
        def check(self):
            return False

    monkeypatch.setattr("rate_limit.settings.rate_limit_enabled", True, raising=False)
    monkeypatch.setattr("rate_limit.settings.rate_limit_storage_url", "redis://redis:6379/1", raising=False)
    monkeypatch.setattr("rate_limit.limiter._storage", FailingStorage(), raising=False)

    health = rate_limit_storage_health()

    assert health["ready"] is False
    assert health["critical"] is True
    assert health["status"] == "unavailable"
    assert health["value"] == {"enabled": True, "storage": "redis"}
