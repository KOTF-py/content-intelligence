import logging
import socket

import httpx
import pytest

from agents.tools import web_scrape


def _fake_getaddrinfo(addresses: dict[str, str]):
    def fake_getaddrinfo(host, _port, *_args, **_kwargs):
        address = addresses[host]
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        return [(family, socket.SOCK_STREAM, 6, "", (address, 443))]

    return fake_getaddrinfo


def test_validate_url_blocks_non_global_dns_targets(monkeypatch):
    monkeypatch.setattr(
        web_scrape.socket,
        "getaddrinfo",
        _fake_getaddrinfo({"public.example": "100.64.0.10"}),
    )

    with pytest.raises(ValueError, match="Blocked non-global IP 100\\.64\\.0\\.10"):
        web_scrape._validate_url("https://public.example/page")


def test_validate_url_allows_default_public_ports(monkeypatch):
    monkeypatch.setattr(
        web_scrape.socket,
        "getaddrinfo",
        _fake_getaddrinfo({
            "secure.example": "93.184.216.34",
            "plain.example": "93.184.216.35",
        }),
    )

    web_scrape._validate_url("https://secure.example/page")
    web_scrape._validate_url("http://plain.example/page")


def test_validate_url_blocks_disallowed_public_port(monkeypatch):
    monkeypatch.setattr(
        web_scrape.socket,
        "getaddrinfo",
        _fake_getaddrinfo({"public.example": "93.184.216.34"}),
    )

    with pytest.raises(ValueError, match="Blocked disallowed port 9200"):
        web_scrape._validate_url("https://public.example:9200/page")


def test_validate_url_rejects_credentials_before_dns(monkeypatch):
    def fail_getaddrinfo(*_args, **_kwargs):
        raise AssertionError("credentialed URLs should be rejected before DNS")

    monkeypatch.setattr(web_scrape.socket, "getaddrinfo", fail_getaddrinfo)

    with pytest.raises(ValueError, match="credentials"):
        web_scrape._validate_url("https://user:secret@public.example/page")


def test_validate_url_rejects_fragments_before_dns(monkeypatch):
    def fail_getaddrinfo(*_args, **_kwargs):
        raise AssertionError("fragment URLs should be rejected before DNS")

    monkeypatch.setattr(web_scrape.socket, "getaddrinfo", fail_getaddrinfo)

    with pytest.raises(ValueError, match="fragment"):
        web_scrape._validate_url("https://public.example/page#section")


def test_validate_url_allows_configured_public_port(monkeypatch):
    monkeypatch.setattr(
        web_scrape.socket,
        "getaddrinfo",
        _fake_getaddrinfo({"public.example": "93.184.216.34"}),
    )
    monkeypatch.setattr(web_scrape.settings, "crawl_allowed_ports", "443,9200", raising=False)

    web_scrape._validate_url("https://public.example:9200/page")


@pytest.mark.asyncio
async def test_validated_redirects_reject_internal_redirect_before_fetch(monkeypatch):
    monkeypatch.setattr(
        web_scrape.socket,
        "getaddrinfo",
        _fake_getaddrinfo({
            "site.test": "93.184.216.34",
            "127.0.0.1": "127.0.0.1",
        }),
    )
    requested_urls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        return httpx.Response(302, headers={"Location": "http://127.0.0.1/admin"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        follow_redirects=False,
    ) as client:
        with pytest.raises(ValueError, match="Blocked non-global IP 127\\.0\\.0\\.1"):
            await web_scrape._request_with_validated_redirects(
                client,
                "GET",
                "https://site.test/page",
            )

    assert requested_urls == ["https://site.test/page"]


@pytest.mark.asyncio
async def test_validated_redirects_reject_off_domain_redirect_before_fetch(monkeypatch):
    monkeypatch.setattr(
        web_scrape.socket,
        "getaddrinfo",
        _fake_getaddrinfo({
            "site.test": "93.184.216.34",
            "other.test": "93.184.216.35",
        }),
    )
    requested_urls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        return httpx.Response(302, headers={"Location": "https://other.test/page"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        follow_redirects=False,
    ) as client:
        with pytest.raises(ValueError, match="Redirected outside allowed domain"):
            await web_scrape._request_with_validated_redirects(
                client,
                "GET",
                "https://site.test/page",
                allowed_domain_url="https://site.test",
            )

    assert requested_urls == ["https://site.test/page"]


@pytest.mark.asyncio
async def test_fetch_page_rejects_oversized_html_response(monkeypatch):
    monkeypatch.setattr(
        web_scrape.socket,
        "getaddrinfo",
        _fake_getaddrinfo({"site.test": "93.184.216.34"}),
    )
    monkeypatch.setattr(web_scrape, "_MAX_RESPONSE_BYTES", 16)
    original_client = httpx.AsyncClient

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=utf-8"},
            content=b"<html>" + (b"x" * 32) + b"</html>",
        )

    def client_factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return original_client(*args, **kwargs)

    monkeypatch.setattr(web_scrape.httpx, "AsyncClient", client_factory)

    assert await web_scrape.fetch_page("https://site.test/large") is None


@pytest.mark.asyncio
async def test_fetch_robots_parser_parses_disallow_rules(monkeypatch):
    monkeypatch.setattr(
        web_scrape.socket,
        "getaddrinfo",
        _fake_getaddrinfo({"site.test": "93.184.216.34"}),
    )
    original_client = httpx.AsyncClient

    async def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://site.test/robots.txt"
        return httpx.Response(
            200,
            headers={"content-type": "text/plain"},
            text="User-agent: *\nDisallow: /private\nAllow: /\n",
        )

    def client_factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return original_client(*args, **kwargs)

    monkeypatch.setattr(web_scrape.httpx, "AsyncClient", client_factory)

    parser = await web_scrape.fetch_robots_parser("https://site.test")

    assert parser is not None
    assert not web_scrape.robots_allows(parser, "https://site.test/private/page")
    assert web_scrape.robots_allows(parser, "https://site.test/public/page")


@pytest.mark.asyncio
async def test_fetch_robots_parser_streams_response_cap(monkeypatch, caplog):
    monkeypatch.setattr(
        web_scrape.socket,
        "getaddrinfo",
        _fake_getaddrinfo({"site.test": "93.184.216.34"}),
    )
    monkeypatch.setattr(web_scrape.settings, "max_robots_txt_bytes", 16, raising=False)
    original_client = httpx.AsyncClient

    async def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://site.test/robots.txt"
        return httpx.Response(
            200,
            headers={"content-type": "text/plain"},
            content=b"User-agent: *\nAllow: /\n" + (b"x" * 128),
        )

    def client_factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return original_client(*args, **kwargs)

    monkeypatch.setattr(web_scrape.httpx, "AsyncClient", client_factory)

    with caplog.at_level(logging.WARNING, logger=web_scrape.logger.name):
        parser = await web_scrape.fetch_robots_parser("https://site.test")

    assert parser is None
    assert "robots.txt too large" in caplog.text
