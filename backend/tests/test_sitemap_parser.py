import gzip
import logging
import socket
from unittest.mock import AsyncMock

import httpx
import pytest

from agents.tools import sitemap_parser, web_scrape


def _response(url: str, content: bytes, *, method: str = "GET", status_code: int = 200) -> httpx.Response:
    return httpx.Response(
        status_code,
        content=content,
        request=httpx.Request(method, url),
    )


def _fake_public_getaddrinfo(host, _port, *_args, **_kwargs):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]


@pytest.mark.asyncio
async def test_http_gzip_sitemap_decodes_once_and_preserves_metadata(monkeypatch):
    monkeypatch.setattr(web_scrape.socket, "getaddrinfo", _fake_public_getaddrinfo)
    xml = b"<urlset><url><loc>https://site.test/about</loc></url></urlset>"
    payload = gzip.compress(xml)

    def handler(request):
        return httpx.Response(
            200,
            headers={"Content-Encoding": "gzip", "Content-Type": "application/xml",
                     "Content-Length": str(len(payload))},
            stream=httpx.ByteStream(payload),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        response = await web_scrape._request_with_validated_redirects(
            client, "GET", "https://site.test/sitemap.xml", max_response_bytes=len(xml)
        )
    assert response.content == xml
    assert response.headers["content-type"] == "application/xml"
    assert "content-encoding" not in response.headers
    assert int(response.headers["content-length"]) == len(xml)


@pytest.mark.asyncio
async def test_http_gzip_sitemap_limits_decoded_bytes():
    xml = b"<urlset>" + b" " * 2048 + b"</urlset>"
    payload = gzip.compress(xml)
    assert len(payload) < 128

    def handler(request):
        return httpx.Response(
            200, headers={"Content-Encoding": "gzip"}, stream=httpx.ByteStream(payload)
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(web_scrape.ResponseTooLargeError):
            await web_scrape._stream_limited_response(
                client, "GET", "https://site.test/sitemap.xml", max_response_bytes=128
            )


@pytest.mark.asyncio
async def test_fetch_sitemap_entries_reads_gzipped_sitemap(monkeypatch):
    sitemap_url = "https://example.test/sitemap.xml.gz"
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url>
        <loc>https://example.test/enterprise-rag</loc>
        <lastmod>2026-06-05</lastmod>
        <changefreq>weekly</changefreq>
        <priority>0.8</priority>
      </url>
    </urlset>
    """
    request_mock = AsyncMock(return_value=_response(sitemap_url, gzip.compress(xml)))
    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", request_mock)

    entries = await sitemap_parser.fetch_sitemap_entries(sitemap_url, max_urls=10)

    assert len(entries) == 1
    assert entries[0].url == "https://example.test/enterprise-rag"
    assert entries[0].lastmod == "2026-06-05"
    assert entries[0].changefreq == "weekly"
    assert entries[0].priority == 0.8
    assert entries[0].sitemap_url == sitemap_url


@pytest.mark.asyncio
async def test_fetch_sitemap_entries_skips_credentialed_and_fragment_urls(monkeypatch):
    sitemap_url = "https://example.test/sitemap.xml"
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset>
      <url><loc>https://example.test/clean</loc></url>
      <url><loc>https://user:secret@example.test/credentialed</loc></url>
      <url><loc>https://example.test/fragment#section</loc></url>
    </urlset>
    """
    request_mock = AsyncMock(return_value=_response(sitemap_url, xml))
    monkeypatch.setattr(web_scrape.socket, "getaddrinfo", _fake_public_getaddrinfo)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", request_mock)

    entries = await sitemap_parser.fetch_sitemap_entries(sitemap_url, max_urls=10)

    assert entries == [
        sitemap_parser.SitemapEntry(
            url="https://example.test/clean",
            sitemap_url=sitemap_url,
        )
    ]


@pytest.mark.asyncio
async def test_fetch_sitemap_entries_reads_non_namespaced_urlset(monkeypatch):
    sitemap_url = "https://example.test/sitemap.xml"
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset>
      <url>
        <loc>https://example.test/no-namespace</loc>
        <lastmod>2026-06-05T09:30:00Z</lastmod>
        <changefreq>daily</changefreq>
        <priority>0.7</priority>
      </url>
    </urlset>
    """
    request_mock = AsyncMock(return_value=_response(sitemap_url, xml))
    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", request_mock)

    entries = await sitemap_parser.fetch_sitemap_entries(sitemap_url, max_urls=10)

    assert entries == [
        sitemap_parser.SitemapEntry(
            url="https://example.test/no-namespace",
            lastmod="2026-06-05T09:30:00Z",
            changefreq="daily",
            priority=0.7,
            sitemap_url=sitemap_url,
        )
    ]


@pytest.mark.asyncio
async def test_fetch_sitemap_entries_normalizes_sitemap_metadata(monkeypatch):
    sitemap_url = "https://example.test/sitemap.xml"
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset>
      <url>
        <loc>https://example.test/valid</loc>
        <lastmod> 2026-06-05T09:30:00Z </lastmod>
        <changefreq> Weekly </changefreq>
        <priority>0.7</priority>
      </url>
      <url>
        <loc>https://example.test/invalid</loc>
        <lastmod>not-a-date</lastmod>
        <changefreq>every minute</changefreq>
        <priority>2</priority>
      </url>
      <url>
        <loc>https://example.test/oversized</loc>
        <lastmod>2026-06-05T09:30:00Z-extra-extra-extra-extra-extra-extra-extra-extra</lastmod>
        <changefreq>dailydailydailydailydailydailydailydailydailydaily</changefreq>
      </url>
    </urlset>
    """
    request_mock = AsyncMock(return_value=_response(sitemap_url, xml))
    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", request_mock)

    entries = await sitemap_parser.fetch_sitemap_entries(sitemap_url, max_urls=10)

    assert entries == [
        sitemap_parser.SitemapEntry(
            url="https://example.test/valid",
            lastmod="2026-06-05T09:30:00Z",
            changefreq="weekly",
            priority=0.7,
            sitemap_url=sitemap_url,
        ),
        sitemap_parser.SitemapEntry(
            url="https://example.test/invalid",
            sitemap_url=sitemap_url,
        ),
        sitemap_parser.SitemapEntry(
            url="https://example.test/oversized",
            sitemap_url=sitemap_url,
        ),
    ]


@pytest.mark.asyncio
async def test_fetch_sitemap_entries_resolves_relative_url_locs(monkeypatch):
    sitemap_url = "https://example.test/sitemaps/main.xml"
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset>
      <url><loc>/relative-page</loc><lastmod>2026-06-05</lastmod></url>
      <url><loc>nested/page</loc></url>
      <url><loc>//other.test/off-domain</loc></url>
    </urlset>
    """
    request_mock = AsyncMock(return_value=_response(sitemap_url, xml))
    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", request_mock)

    entries = await sitemap_parser.fetch_sitemap_entries(sitemap_url, max_urls=10)

    assert [entry.url for entry in entries] == [
        "https://example.test/relative-page",
        "https://example.test/sitemaps/nested/page",
    ]
    assert entries[0].lastmod == "2026-06-05"
    assert all(entry.sitemap_url == sitemap_url for entry in entries)


@pytest.mark.asyncio
async def test_fetch_sitemap_entries_accepts_apex_www_canonical_urls(monkeypatch):
    sitemap_url = "https://example.test/sitemap.xml"
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset>
      <url><loc>https://www.example.test/canonical-page</loc></url>
      <url><loc>https://app.example.test/app-page</loc></url>
    </urlset>
    """
    request_mock = AsyncMock(return_value=_response(sitemap_url, xml))
    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", request_mock)

    entries = await sitemap_parser.fetch_sitemap_entries(sitemap_url, max_urls=10)

    assert entries == [
        sitemap_parser.SitemapEntry(
            url="https://www.example.test/canonical-page",
            sitemap_url=sitemap_url,
        )
    ]


@pytest.mark.asyncio
async def test_fetch_sitemap_entries_deduplicates_urls_after_resolution(monkeypatch):
    sitemap_url = "https://example.test/sitemaps/main.xml"
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset>
      <url><loc>/duplicate</loc><lastmod>2026-06-05</lastmod></url>
      <url><loc>https://example.test/duplicate</loc><lastmod>2026-06-06</lastmod></url>
      <url><loc>/unique</loc></url>
    </urlset>
    """
    request_mock = AsyncMock(return_value=_response(sitemap_url, xml))
    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", request_mock)

    entries = await sitemap_parser.fetch_sitemap_entries(sitemap_url, max_urls=10)

    assert entries == [
        sitemap_parser.SitemapEntry(
            url="https://example.test/duplicate",
            lastmod="2026-06-05",
            sitemap_url=sitemap_url,
        ),
        sitemap_parser.SitemapEntry(
            url="https://example.test/unique",
            sitemap_url=sitemap_url,
        ),
    ]


@pytest.mark.asyncio
async def test_fetch_sitemap_entries_reads_non_namespaced_sitemap_index(monkeypatch):
    index_url = "https://example.test/sitemap_index.xml"
    child_url = "https://example.test/pages.xml"
    index_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <sitemapindex>
      <sitemap><loc>{child_url}</loc></sitemap>
    </sitemapindex>
    """.encode()
    child_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset>
      <url><loc>https://example.test/child-page</loc><lastmod>2026-06-04</lastmod></url>
    </urlset>
    """

    async def fake_request(_client, _method, url, **_kwargs):
        if url == index_url:
            return _response(url, index_xml)
        if url == child_url:
            return _response(url, child_xml)
        return _response(url, b"", status_code=404)

    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", fake_request)

    entries = await sitemap_parser.fetch_sitemap_entries(index_url, max_urls=10)

    assert entries == [
        sitemap_parser.SitemapEntry(
            url="https://example.test/child-page",
            lastmod="2026-06-04",
            sitemap_url=child_url,
        )
    ]


@pytest.mark.asyncio
async def test_fetch_sitemap_entries_skips_duplicate_and_cyclic_sitemap_indexes(monkeypatch):
    index_url = "https://example.test/sitemaps/index.xml"
    child_url = "https://example.test/sitemaps/pages.xml"
    index_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <sitemapindex>
      <sitemap><loc>{child_url}</loc></sitemap>
      <sitemap><loc>{child_url}</loc></sitemap>
    </sitemapindex>
    """.encode()
    child_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <sitemapindex>
      <sitemap><loc>{index_url}</loc></sitemap>
      <sitemap><loc>leaf.xml</loc></sitemap>
    </sitemapindex>
    """.encode()
    leaf_url = "https://example.test/sitemaps/leaf.xml"
    leaf_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset><url><loc>/leaf-page</loc></url></urlset>
    """
    requested: list[str] = []

    async def fake_request(_client, _method, url, **_kwargs):
        requested.append(url)
        if url == index_url:
            return _response(url, index_xml)
        if url == child_url:
            return _response(url, child_xml)
        if url == leaf_url:
            return _response(url, leaf_xml)
        return _response(url, b"", status_code=404)

    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", fake_request)

    entries = await sitemap_parser.fetch_sitemap_entries(index_url, max_urls=10)

    assert requested == [index_url, child_url, leaf_url]
    assert entries == [
        sitemap_parser.SitemapEntry(
            url="https://example.test/leaf-page",
            sitemap_url=leaf_url,
        )
    ]


@pytest.mark.asyncio
async def test_fetch_sitemap_entries_caps_sitemap_index_children(monkeypatch, caplog):
    index_url = "https://example.test/sitemaps/index.xml"
    first_child_url = "https://example.test/sitemaps/first.xml"
    second_child_url = "https://example.test/sitemaps/second.xml"
    index_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <sitemapindex>
      <sitemap><loc>{first_child_url}</loc></sitemap>
      <sitemap><loc>{second_child_url}</loc></sitemap>
    </sitemapindex>
    """.encode()
    child_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset><url><loc>/child-page</loc></url></urlset>
    """
    requested: list[str] = []

    async def fake_request(_client, _method, url, **_kwargs):
        requested.append(url)
        if url == index_url:
            return _response(url, index_xml)
        if url == first_child_url:
            return _response(url, child_xml)
        return _response(url, b"", status_code=404)

    monkeypatch.setattr(sitemap_parser.settings, "max_sitemap_index_children", 1, raising=False)
    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", fake_request)

    with caplog.at_level(logging.WARNING, logger=sitemap_parser.logger.name):
        entries = await sitemap_parser.fetch_sitemap_entries(index_url, max_urls=10)

    assert requested == [index_url, first_child_url]
    assert entries == [
        sitemap_parser.SitemapEntry(
            url="https://example.test/child-page",
            sitemap_url=first_child_url,
        )
    ]
    assert "Sitemap index child limit (1) reached" in caplog.text


@pytest.mark.asyncio
async def test_fetch_sitemap_entries_caps_total_sitemap_fetches(monkeypatch, caplog):
    index_url = "https://example.test/sitemaps/index.xml"
    child_url = "https://example.test/sitemaps/child.xml"
    index_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <sitemapindex><sitemap><loc>{child_url}</loc></sitemap></sitemapindex>
    """.encode()
    requested: list[str] = []

    async def fake_request(_client, _method, url, **_kwargs):
        requested.append(url)
        return _response(url, index_xml)

    monkeypatch.setattr(sitemap_parser.settings, "max_sitemap_fetches_per_crawl", 1, raising=False)
    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", fake_request)

    with caplog.at_level(logging.WARNING, logger=sitemap_parser.logger.name):
        entries = await sitemap_parser.fetch_sitemap_entries(index_url, max_urls=10)

    assert entries == []
    assert requested == [index_url]
    assert "Sitemap fetch limit (1) reached" in caplog.text


@pytest.mark.asyncio
async def test_fetch_sitemap_entries_resolves_relative_sitemap_index_locs(monkeypatch):
    index_url = "https://example.test/sitemaps/index.xml"
    child_url = "https://example.test/sitemaps/pages.xml"
    index_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <sitemapindex>
      <sitemap><loc>pages.xml</loc></sitemap>
      <sitemap><loc>//other.test/off-domain.xml</loc></sitemap>
    </sitemapindex>
    """
    child_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset><url><loc>/child-page</loc></url></urlset>
    """

    async def fake_request(_client, _method, url, **_kwargs):
        if url == index_url:
            return _response(url, index_xml)
        if url == child_url:
            return _response(url, child_xml)
        return _response(url, b"", status_code=404)

    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", fake_request)

    entries = await sitemap_parser.fetch_sitemap_entries(index_url, max_urls=10)

    assert entries == [
        sitemap_parser.SitemapEntry(
            url="https://example.test/child-page",
            sitemap_url=child_url,
        )
    ]


@pytest.mark.asyncio
async def test_fetch_sitemap_entries_rejects_oversized_decompressed_gzip(
    monkeypatch,
    caplog,
):
    sitemap_url = "https://example.test/sitemap.xml.gz"
    xml = (
        b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + (b" " * 1024)
        + b"<url><loc>https://example.test/oversized</loc></url></urlset>"
    )
    request_mock = AsyncMock(return_value=_response(sitemap_url, gzip.compress(xml)))
    monkeypatch.setattr(sitemap_parser.settings, "max_sitemap_bytes", 256, raising=False)
    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", request_mock)

    with caplog.at_level(logging.WARNING, logger=sitemap_parser.logger.name):
        entries = await sitemap_parser.fetch_sitemap_entries(sitemap_url, max_urls=10)

    assert entries == []
    assert "Decompressed sitemap too large" in caplog.text


@pytest.mark.asyncio
async def test_fetch_sitemap_entries_streams_raw_sitemap_cap(monkeypatch, caplog):
    sitemap_url = "https://example.test/sitemap.xml"
    original_client = httpx.AsyncClient

    async def handler(_request: httpx.Request) -> httpx.Response:
        return _response(
            sitemap_url,
            b"<urlset>" + (b"x" * 128) + b"</urlset>",
        )

    def client_factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return original_client(*args, **kwargs)

    monkeypatch.setattr(sitemap_parser.settings, "max_sitemap_bytes", 16, raising=False)
    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(web_scrape, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser.httpx, "AsyncClient", client_factory)

    with caplog.at_level(logging.WARNING, logger=sitemap_parser.logger.name):
        entries = await sitemap_parser.fetch_sitemap_entries(sitemap_url, max_urls=10)

    assert entries == []
    assert "Sitemap too large" in caplog.text


@pytest.mark.asyncio
async def test_fetch_sitemap_entries_logs_malformed_xml_as_warning(monkeypatch, caplog):
    sitemap_url = "https://example.test/sitemap.xml"
    request_mock = AsyncMock(return_value=_response(sitemap_url, b"<urlset><url>"))
    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", request_mock)

    with caplog.at_level(logging.WARNING, logger=sitemap_parser.logger.name):
        entries = await sitemap_parser.fetch_sitemap_entries(sitemap_url, max_urls=10)

    assert entries == []
    assert "Sitemap parse error" in caplog.text
    assert all(record.levelno < logging.ERROR for record in caplog.records)


@pytest.mark.asyncio
async def test_discover_sitemap_checks_gzipped_common_locations(monkeypatch):
    requested: list[tuple[str, str]] = []

    async def fake_request(_client, method, url, **_kwargs):
        requested.append((method, url))
        status = 200 if url == "https://example.test/sitemap.xml.gz" else 404
        return _response(url, b"", method=method, status_code=status)

    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", fake_request)

    sitemap_url = await sitemap_parser.discover_sitemap("https://example.test")

    assert sitemap_url == "https://example.test/sitemap.xml.gz"
    assert requested == [
        ("GET", "https://example.test/robots.txt"),
        ("HEAD", "https://example.test/sitemap.xml"),
        ("GET", "https://example.test/sitemap.xml"),
        ("HEAD", "https://example.test/sitemap.xml.gz"),
    ]


@pytest.mark.asyncio
async def test_discover_sitemap_falls_back_to_get_when_head_404(monkeypatch):
    requested: list[tuple[str, str]] = []

    async def fake_request(_client, method, url, **_kwargs):
        requested.append((method, url))
        if url == "https://example.test/robots.txt":
            return _response(url, b"", method=method, status_code=404)
        if url == "https://example.test/sitemap.xml" and method == "HEAD":
            return _response(url, b"", method=method, status_code=404)
        if url == "https://example.test/sitemap.xml" and method == "GET":
            return _response(url, b"<urlset />", method=method)
        return _response(url, b"", method=method, status_code=404)

    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", fake_request)

    sitemap_url = await sitemap_parser.discover_sitemap("https://example.test")

    assert sitemap_url == "https://example.test/sitemap.xml"
    assert requested == [
        ("GET", "https://example.test/robots.txt"),
        ("HEAD", "https://example.test/sitemap.xml"),
        ("GET", "https://example.test/sitemap.xml"),
    ]


@pytest.mark.asyncio
async def test_discover_sitemap_falls_back_to_get_for_gzipped_candidate(monkeypatch):
    requested: list[tuple[str, str]] = []

    async def fake_request(_client, method, url, **_kwargs):
        requested.append((method, url))
        if url == "https://example.test/robots.txt":
            return _response(url, b"", method=method, status_code=404)
        if url == "https://example.test/sitemap.xml":
            return _response(url, b"", method=method, status_code=404)
        if url == "https://example.test/sitemap.xml.gz" and method == "HEAD":
            return _response(url, b"", method=method, status_code=405)
        if url == "https://example.test/sitemap.xml.gz" and method == "GET":
            return _response(url, gzip.compress(b"<urlset />"), method=method)
        return _response(url, b"", method=method, status_code=404)

    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", fake_request)

    sitemap_url = await sitemap_parser.discover_sitemap("https://example.test")

    assert sitemap_url == "https://example.test/sitemap.xml.gz"
    assert requested == [
        ("GET", "https://example.test/robots.txt"),
        ("HEAD", "https://example.test/sitemap.xml"),
        ("GET", "https://example.test/sitemap.xml"),
        ("HEAD", "https://example.test/sitemap.xml.gz"),
        ("GET", "https://example.test/sitemap.xml.gz"),
    ]


@pytest.mark.asyncio
async def test_discover_sitemap_prefers_robots_txt_sitemap_directive(monkeypatch):
    requested: list[tuple[str, str]] = []
    robots = b"User-agent: *\nAllow: /\nSitemap: https://example.test/custom/news.xml.gz\n"

    async def fake_request(_client, method, url, **_kwargs):
        requested.append((method, url))
        if url == "https://example.test/robots.txt":
            return _response(url, robots, method=method)
        status = 200 if url == "https://example.test/custom/news.xml.gz" else 404
        return _response(url, b"", method=method, status_code=status)

    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", fake_request)

    sitemap_url = await sitemap_parser.discover_sitemap("https://example.test")

    assert sitemap_url == "https://example.test/custom/news.xml.gz"
    assert requested == [
        ("GET", "https://example.test/robots.txt"),
        ("HEAD", "https://example.test/custom/news.xml.gz"),
    ]


@pytest.mark.asyncio
async def test_discover_sitemap_skips_off_domain_robots_sitemap(monkeypatch):
    requested: list[tuple[str, str]] = []
    robots = b"Sitemap: https://other.test/sitemap.xml\nSitemap: /relative-sitemap.xml\n"

    async def fake_request(_client, method, url, **_kwargs):
        requested.append((method, url))
        if url == "https://example.test/robots.txt":
            return _response(url, robots, method=method)
        status = 200 if url == "https://example.test/relative-sitemap.xml" else 404
        return _response(url, b"", method=method, status_code=status)

    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", fake_request)

    sitemap_url = await sitemap_parser.discover_sitemap("https://example.test")

    assert sitemap_url == "https://example.test/relative-sitemap.xml"
    assert requested == [
        ("GET", "https://example.test/robots.txt"),
        ("HEAD", "https://example.test/relative-sitemap.xml"),
    ]


@pytest.mark.asyncio
async def test_discover_sitemap_accepts_apex_www_robots_sitemap(monkeypatch):
    requested: list[tuple[str, str]] = []
    robots = b"Sitemap: https://www.example.test/sitemap.xml\n"

    async def fake_request(_client, method, url, **_kwargs):
        requested.append((method, url))
        if url == "https://example.test/robots.txt":
            return _response(url, robots, method=method)
        status = 200 if url == "https://www.example.test/sitemap.xml" else 404
        return _response(url, b"", method=method, status_code=status)

    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser, "_request_with_validated_redirects", fake_request)

    sitemap_url = await sitemap_parser.discover_sitemap("https://example.test")

    assert sitemap_url == "https://www.example.test/sitemap.xml"
    assert requested == [
        ("GET", "https://example.test/robots.txt"),
        ("HEAD", "https://www.example.test/sitemap.xml"),
    ]


@pytest.mark.asyncio
async def test_discover_sitemap_streams_robots_cap_before_parsing_directives(monkeypatch, caplog):
    requested: list[tuple[str, str]] = []
    original_client = httpx.AsyncClient

    async def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requested.append((request.method, url))
        if url == "https://example.test/robots.txt":
            return _response(
                url,
                b"Sitemap: https://example.test/custom.xml\n" + (b"x" * 128),
            )
        if url == "https://example.test/custom.xml":
            return _response(url, b"", method=request.method)
        if url == "https://example.test/sitemap.xml":
            return _response(url, b"", method=request.method)
        return _response(url, b"", method=request.method, status_code=404)

    def client_factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return original_client(*args, **kwargs)

    monkeypatch.setattr(sitemap_parser.settings, "max_robots_txt_bytes", 16, raising=False)
    monkeypatch.setattr(sitemap_parser, "_validate_url", lambda _url: None)
    monkeypatch.setattr(web_scrape, "_validate_url", lambda _url: None)
    monkeypatch.setattr(sitemap_parser.httpx, "AsyncClient", client_factory)

    with caplog.at_level(logging.WARNING, logger=sitemap_parser.logger.name):
        sitemap_url = await sitemap_parser.discover_sitemap("https://example.test")

    assert sitemap_url == "https://example.test/sitemap.xml"
    assert ("HEAD", "https://example.test/custom.xml") not in requested
    assert "robots.txt too large" in caplog.text
