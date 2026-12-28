"""XML sitemap parser — extracts page URLs from sitemap.xml."""

import gzip
import logging
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from urllib.parse import urljoin, urlparse

import defusedxml.ElementTree as SafeET
import httpx

from agents.tools.web_scrape import (
    ResponseTooLargeError,
    _request_with_validated_redirects,
    _validate_url,
)
from config import settings
from utils.url import url_matches_domain

logger = logging.getLogger(__name__)

_ALLOWED_CHANGEFREQS = {"always", "hourly", "daily", "weekly", "monthly", "yearly", "never"}
_MAX_LASTMOD_CHARS = 64


@dataclass(frozen=True)
class SitemapEntry:
    url: str
    lastmod: str | None = None
    changefreq: str | None = None
    priority: float | None = None
    sitemap_url: str | None = None


def _same_domain(url: str, base_domain: str) -> bool:
    """Return True if *url* belongs to the same host or apex/www peer."""
    if not base_domain:
        return False
    return url_matches_domain(url, f"https://{base_domain}")


def _local_name(tag: str) -> str:
    return tag.split("}")[-1] if "}" in tag else tag


def _children_named(element, name: str):
    for child in list(element):
        if _local_name(child.tag) == name:
            yield child


def _child_text(element, name: str) -> str | None:
    child = next(_children_named(element, name), None)
    if child is None or child.text is None:
        return None
    value = child.text.strip()
    return value or None


def _resolve_sitemap_loc(value: str | None, *, sitemap_url: str) -> str | None:
    if not value:
        return None
    resolved = urljoin(sitemap_url, value.strip())
    return resolved or None


def _parse_priority(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        priority = float(value)
    except ValueError:
        return None
    if priority < 0 or priority > 1:
        return None
    return priority


def _normalize_lastmod(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    if not text or len(text) > _MAX_LASTMOD_CHARS:
        return None

    candidate = f"{text[:-1]}+00:00" if text.upper().endswith("Z") else text
    try:
        datetime.fromisoformat(candidate)
    except ValueError:
        return None
    return text


def _normalize_changefreq(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip().lower()
    if text not in _ALLOWED_CHANGEFREQS:
        return None
    return text


def _decode_sitemap_content(content: bytes, sitemap_url: str) -> bytes | None:
    """Return XML bytes, decompressing gzip sitemaps with a decompressed cap."""
    if not content.startswith(b"\x1f\x8b"):
        return content

    max_bytes = settings.max_sitemap_bytes
    try:
        with gzip.GzipFile(fileobj=BytesIO(content)) as handle:
            decoded = handle.read(max_bytes + 1)
    except (OSError, EOFError) as exc:
        logger.warning("Invalid gzip sitemap for %s: %s", sitemap_url, type(exc).__name__)
        return None

    if len(decoded) > max_bytes:
        logger.warning(
            "Decompressed sitemap too large (%d bytes), skipping: %s",
            len(decoded),
            sitemap_url,
        )
        return None
    return decoded


def _common_sitemap_candidates(domain_url: str) -> list[str]:
    base = domain_url.rstrip("/")
    return [
        f"{base}/sitemap.xml",
        f"{base}/sitemap.xml.gz",
        f"{base}/sitemap_index.xml",
        f"{base}/sitemap_index.xml.gz",
        f"{base}/sitemap/",
    ]


def _robots_url(domain_url: str) -> str | None:
    parsed = urlparse(domain_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return f"{parsed.scheme}://{parsed.netloc}/robots.txt"


def _parse_robots_sitemap_directives(
    robots_text: str,
    *,
    robots_url: str,
    base_domain: str,
) -> list[str]:
    candidates: list[str] = []
    seen: set[str] = set()
    for raw_line in robots_text.splitlines():
        line = raw_line.strip()
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        if key.strip().lower() != "sitemap":
            continue
        candidate = urljoin(robots_url, value.strip())
        if not candidate or candidate in seen:
            continue
        if not _same_domain(candidate, base_domain):
            logger.debug("Skipping off-domain robots sitemap: %s", candidate)
            continue
        candidates.append(candidate)
        seen.add(candidate)
    return candidates


async def _robots_sitemap_candidates(
    client: httpx.AsyncClient,
    domain_url: str,
    *,
    base_domain: str,
) -> list[str]:
    robots_url = _robots_url(domain_url)
    if not robots_url:
        return []
    try:
        _validate_url(robots_url)
        resp = await _request_with_validated_redirects(
            client,
            "GET",
            robots_url,
            allowed_domain_url=domain_url,
            max_response_bytes=settings.max_robots_txt_bytes,
            headers={"User-Agent": settings.user_agent, "Accept": "text/plain,*/*"},
        )
        if resp.status_code >= 400:
            return []
        if len(resp.content) > settings.max_robots_txt_bytes:
            logger.warning("robots.txt too large (%d bytes), skipping sitemap directives: %s", len(resp.content), robots_url)
            return []
        return _parse_robots_sitemap_directives(
            resp.text,
            robots_url=robots_url,
            base_domain=base_domain,
        )
    except ResponseTooLargeError as exc:
        logger.warning(
            "robots.txt too large (%d bytes over %d), skipping sitemap directives: %s",
            exc.observed,
            exc.limit,
            robots_url,
        )
        return []
    except Exception as exc:  # noqa: BLE001  Isolate optional provider failures
        logger.debug("Failed to read robots sitemap directives for %s: %s", domain_url, type(exc).__name__)
        return []


async def _discover_sitemap_candidates(
    client: httpx.AsyncClient,
    domain_url: str,
) -> list[str]:
    base_domain = urlparse(domain_url).hostname or ""
    candidates = await _robots_sitemap_candidates(
        client,
        domain_url,
        base_domain=base_domain,
    )
    candidates.extend(_common_sitemap_candidates(domain_url))

    unique_candidates: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        unique_candidates.append(candidate)
        seen.add(candidate)
    return unique_candidates


async def fetch_sitemap_entries(
    sitemap_url: str,
    max_urls: int = 0,
    *,
    max_depth: int = 3,
    _current_depth: int = 0,
    _base_domain: str | None = None,
    _seen_sitemaps: set[str] | None = None,
    _seen_urls: set[str] | None = None,
) -> list[SitemapEntry]:
    """Fetch and parse an XML sitemap, returning URL entries and metadata.

    Handles sitemap index files (recursive, up to *max_depth*) and plain
    sitemaps.  Only URLs belonging to the same domain as the sitemap are
    returned.
    """
    if max_urls <= 0:
        max_urls = settings.max_pages_per_crawl

    # Derive the base domain from the initial sitemap URL.
    if _base_domain is None:
        _base_domain = urlparse(sitemap_url).hostname
    if _seen_sitemaps is None:
        _seen_sitemaps = set()
    if _seen_urls is None:
        _seen_urls = set()

    entries: list[SitemapEntry] = []
    try:
        # Validate the sitemap URL itself against SSRF.
        _validate_url(sitemap_url)
        if sitemap_url in _seen_sitemaps:
            logger.debug("Skipping duplicate sitemap: %s", sitemap_url)
            return []
        if len(_seen_sitemaps) >= settings.max_sitemap_fetches_per_crawl:
            logger.warning(
                "Sitemap fetch limit (%d) reached before %s",
                settings.max_sitemap_fetches_per_crawl,
                sitemap_url,
            )
            return []
        _seen_sitemaps.add(sitemap_url)

        async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
            resp = await _request_with_validated_redirects(
                client,
                "GET",
                sitemap_url,
                allowed_domain_url=f"https://{_base_domain}" if _base_domain else sitemap_url,
                max_response_bytes=settings.max_sitemap_bytes,
                headers={"User-Agent": settings.user_agent},
            )
            resp.raise_for_status()

        # Reject oversized sitemaps to prevent XML bomb / memory exhaustion.
        if len(resp.content) > settings.max_sitemap_bytes:
            logger.warning("Sitemap too large (%d bytes), skipping: %s", len(resp.content), sitemap_url)
            return []

        decoded_content = _decode_sitemap_content(resp.content, sitemap_url)
        if decoded_content is None:
            return []

        root = SafeET.fromstring(decoded_content)
        tag = _local_name(root.tag)

        if tag == "sitemapindex":
            if _current_depth >= max_depth:
                logger.warning("Sitemap recursion depth limit (%d) reached at %s", max_depth, sitemap_url)
                return []
            processed_children = 0
            for sitemap_el in _children_named(root, "sitemap"):
                if len(entries) >= max_urls:
                    break
                child_url = _resolve_sitemap_loc(_child_text(sitemap_el, "loc"), sitemap_url=sitemap_url)
                if not child_url:
                    continue
                if not _same_domain(child_url, _base_domain):
                    logger.debug("Skipping off-domain sitemap: %s", child_url)
                    continue
                if child_url in _seen_sitemaps:
                    logger.debug("Skipping duplicate sitemap: %s", child_url)
                    continue
                if processed_children >= settings.max_sitemap_index_children:
                    logger.warning(
                        "Sitemap index child limit (%d) reached at %s",
                        settings.max_sitemap_index_children,
                        sitemap_url,
                    )
                    break
                processed_children += 1
                child_entries = await fetch_sitemap_entries(
                    child_url,
                    max_urls - len(entries),
                    max_depth=max_depth,
                    _current_depth=_current_depth + 1,
                    _base_domain=_base_domain,
                    _seen_sitemaps=_seen_sitemaps,
                    _seen_urls=_seen_urls,
                )
                entries.extend(child_entries)
        else:
            for url_el in _children_named(root, "url"):
                loc = _resolve_sitemap_loc(_child_text(url_el, "loc"), sitemap_url=sitemap_url)
                if not loc:
                    continue
                if not _same_domain(loc, _base_domain):
                    logger.debug("Skipping off-domain URL: %s", loc)
                    continue
                try:
                    _validate_url(loc)
                except ValueError:
                    logger.debug("Skipping invalid URL from sitemap: %s", loc)
                    continue
                if loc in _seen_urls:
                    logger.debug("Skipping duplicate sitemap URL: %s", loc)
                    continue
                _seen_urls.add(loc)
                entries.append(
                    SitemapEntry(
                        url=loc,
                        lastmod=_normalize_lastmod(_child_text(url_el, "lastmod")),
                        changefreq=_normalize_changefreq(_child_text(url_el, "changefreq")),
                        priority=_parse_priority(_child_text(url_el, "priority")),
                        sitemap_url=sitemap_url,
                    )
                )
                if len(entries) >= max_urls:
                    break
    except ResponseTooLargeError as exc:
        logger.warning(
            "Sitemap too large (%d bytes over %d), skipping: %s",
            exc.observed,
            exc.limit,
            sitemap_url,
        )
    except ValueError as ve:
        logger.warning("Sitemap URL validation failed for %s: %s", sitemap_url, type(ve).__name__)
    except Exception as e:  # noqa: BLE001  Isolate optional provider failures
        logger.warning("Sitemap parse error for %s: %s", sitemap_url, type(e).__name__)

    return entries[:max_urls]


async def fetch_sitemap_urls(
    sitemap_url: str,
    max_urls: int = 0,
    *,
    max_depth: int = 3,
    _current_depth: int = 0,
    _base_domain: str | None = None,
) -> list[str]:
    """Fetch and parse an XML sitemap, returning all <loc> URLs."""
    entries = await fetch_sitemap_entries(
        sitemap_url,
        max_urls,
        max_depth=max_depth,
        _current_depth=_current_depth,
        _base_domain=_base_domain,
    )
    return [entry.url for entry in entries]


async def discover_sitemap(domain_url: str) -> str | None:
    """Try robots.txt sitemap directives and common sitemap locations."""
    async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
        candidates = await _discover_sitemap_candidates(client, domain_url)
        for url in candidates:
            try:
                _validate_url(url)
                resp = await _request_with_validated_redirects(
                    client,
                    "HEAD",
                    url,
                    allowed_domain_url=domain_url,
                    headers={"User-Agent": settings.user_agent},
                )
                if resp.status_code == 200:
                    return str(resp.url)

                # Some CDNs and origin servers reject or misreport HEAD for sitemap files.
                get_resp = await _request_with_validated_redirects(
                    client,
                    "GET",
                    url,
                    allowed_domain_url=domain_url,
                    max_response_bytes=settings.max_sitemap_bytes,
                    headers={"User-Agent": settings.user_agent},
                )
                if get_resp.status_code == 200 and len(get_resp.content) <= settings.max_sitemap_bytes:
                    return str(get_resp.url)
            except Exception:  # noqa: BLE001  Isolate optional provider failures
                logger.debug("Isolate optional provider failures")
    return None
