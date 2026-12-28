import logging

import httpx
import pytest

from agents.tools import seo_api


async def _no_redis():
    return None


class FakeResponse:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        return None

    def json(self):
        return self._data


@pytest.mark.asyncio
async def test_cached_post_uses_httpx_basic_auth_without_manual_auth_header(monkeypatch):
    calls = {}

    class FakeAsyncClient:
        def __init__(self, *, timeout, auth):
            calls["timeout"] = timeout
            calls["auth"] = auth

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, *, json, headers):
            calls["url"] = url
            calls["payload"] = json
            calls["headers"] = headers
            return FakeResponse({"tasks": [{"result": [{"keyword": "crm", "search_volume": 12}]}]})

    monkeypatch.setattr(seo_api.settings, "dataforseo_login", "login@example.com", raising=False)
    monkeypatch.setattr(seo_api.settings, "dataforseo_password", "super-secret", raising=False)
    monkeypatch.setattr(seo_api, "_get_redis", _no_redis)
    monkeypatch.setattr(seo_api.httpx, "AsyncClient", FakeAsyncClient)

    result = await seo_api._cached_post("/v3/example", [{"keyword": "crm"}])

    assert result == {"tasks": [{"result": [{"keyword": "crm", "search_volume": 12}]}]}
    assert calls["url"] == "https://api.dataforseo.com/v3/example"
    assert calls["payload"] == [{"keyword": "crm"}]
    assert calls["headers"] == {"Content-Type": "application/json"}
    assert "Authorization" not in calls["headers"]
    assert calls["timeout"] == 30
    assert isinstance(calls["auth"], httpx.BasicAuth)


@pytest.mark.asyncio
async def test_cached_post_does_not_log_dataforseo_secret_on_request_failure(monkeypatch, caplog):
    class FailingAsyncClient:
        def __init__(self, *, timeout, auth):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, *, json, headers):
            raise RuntimeError("super-secret leaked by transport")

    monkeypatch.setattr(seo_api.settings, "dataforseo_login", "login@example.com", raising=False)
    monkeypatch.setattr(seo_api.settings, "dataforseo_password", "super-secret", raising=False)
    monkeypatch.setattr(seo_api, "_get_redis", _no_redis)
    monkeypatch.setattr(seo_api.httpx, "AsyncClient", FailingAsyncClient)

    with caplog.at_level(logging.ERROR, logger=seo_api.logger.name):
        result = await seo_api._cached_post("/v3/example", [{"keyword": "crm"}])

    assert result is None
    assert "super-secret" not in caplog.text
    assert "RuntimeError" in caplog.text


@pytest.mark.asyncio
async def test_cached_post_skips_network_when_dataforseo_credentials_missing(monkeypatch):
    class FailingAsyncClient:
        def __init__(self, *, timeout, auth):
            raise AssertionError("network client should not be created")

    monkeypatch.setattr(seo_api.settings, "dataforseo_login", None, raising=False)
    monkeypatch.setattr(seo_api.settings, "dataforseo_password", None, raising=False)
    monkeypatch.setattr(seo_api.httpx, "AsyncClient", FailingAsyncClient)

    assert await seo_api._cached_post("/v3/example", [{"keyword": "crm"}]) is None
