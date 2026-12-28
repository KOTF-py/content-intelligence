"""Web scraper — fetches pages with rate limiting and robots.txt respect."""

import asyncio
import ipaddress
import logging
import socket
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

from config import settings
from utils.url import url_matches_domain

logger = logging.getLogger(__name__)

# Maximum response body size (5 MB).
_MAX_RESPONSE_BYTES = 5 * 1024 * 1024

# Special-use networks that must never be contacted by crawler-controlled URLs.
_BLOCKED_NETWORKS = [
    ipaddress.ip_network("100.64.0.0/10"),
]

_REDIRECT_STATUSES = {301, 302, 303, 307, 308}
_MAX_REDIRECTS = 5


class ResponseTooLargeError(ValueError):
    """Raised when a streamed crawler response exceeds its byte budget."""

    def __init__(self, *, url: str, limit: int, observed: int):
        super().__init__(f"Response too large for {url}: observed {observed} bytes over {limit}")
        self.url = url
        self.limit = limit
        self.observed = observed


def _default_port_for_scheme(scheme: str) -> int:
    return 443 if scheme == "https" else 80


def _validate_allowed_port(parsed) -> None:
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid URL port") from exc

    effective_port = port or _default_port_for_scheme(parsed.scheme)
    if effective_port not in settings.crawl_allowed_port_set:
        raise ValueError(f"Blocked disallowed port {effective_port} for URL")


def _validate_url(url: str) -> None:
    """Validate *url* against SSRF risks.

    Raises ``ValueError`` when the URL uses a non-HTTP(S) scheme or resolves
    to a private / reserved IP address.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Blocked non-HTTP scheme: {parsed.scheme!r}")

    hostname = parsed.hostname
    if not hostname:
        raise ValueError("URL has no hostname")
    if parsed.username or parsed.password:
        raise ValueError("URL must not include credentials")
    if parsed.fragment:
        raise ValueError("URL must not include a fragment")

    _validate_allowed_port(parsed)

    # Resolve hostname and check every returned address.
    try:
        addrinfos = socket.getaddrinfo(hostname, None, socket.AF_UNSPEC, socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"DNS resolution failed for {hostname}: {exc}") from exc

    for _family, _type, _proto, _canonname, sockaddr in addrinfos:
        ip = ipaddress.ip_address(sockaddr[0])
        if not ip.is_global or any(ip in network for network in _BLOCKED_NETWORKS):
            raise ValueError(f"Blocked non-global IP {ip} for host {hostname}")


def _validate_allowed_domain(url: str, allowed_domain_url: str | None) -> None:
    if allowed_domain_url and not url_matches_domain(url, allowed_domain_url):
        raise ValueError(f"Redirected outside allowed domain: {url}")


def _redirect_target(response: httpx.Response) -> str | None:
    if response.status_code not in _REDIRECT_STATUSES:
        return None
    location = response.headers.get("location")
    if not location:
        return None
    return urljoin(str(response.url), location)


async def _request_with_validated_redirects(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    allowed_domain_url: str | None = None,
    max_response_bytes: int | None = None,
    max_redirects: int = _MAX_REDIRECTS,
    **kwargs,
) -> httpx.Response:
    """Issue one request while validating every redirect target before fetch."""
    current_url = url
    current_method = method.upper()

    for redirect_count in range(max_redirects + 1):
        _validate_url(current_url)
        _validate_allowed_domain(current_url, allowed_domain_url)
        if max_response_bytes is None:
            response = await client.request(current_method, current_url, **kwargs)
        else:
            response = await _stream_limited_response(
                client,
                current_method,
                current_url,
                max_response_bytes=max_response_bytes,
                **kwargs,
            )
        next_url = _redirect_target(response)
        if not next_url:
            return response

        await response.aclose()
        if redirect_count >= max_redirects:
            raise ValueError(f"Too many redirects for {url}")
        if response.status_code == 303 and current_method != "HEAD":
            current_method = "GET"
        current_url = next_url

    raise ValueError(f"Too many redirects for {url}")


async def _stream_limited_response(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    max_response_bytes: int,
    **kwargs,
) -> httpx.Response:
    chunks: list[bytes] = []
    total = 0
    async with client.stream(method, url, **kwargs) as response:
        if _redirect_target(response):
            return response

        async for chunk in response.aiter_bytes(chunk_size=65536):
            total += len(chunk)
            if total > max_response_bytes:
                raise ResponseTooLargeError(
                    url=str(response.url),
                    limit=max_response_bytes,
                    observed=total,
                )
            chunks.append(chunk)

        # aiter_bytes already decoded the HTTP content. Reusing the wire
        # metadata would make HTTPX try to decompress the same body twice.
        headers = response.headers.copy()
        for key in ("content-encoding", "content-length", "transfer-encoding"):
            headers.pop(key, None)
        return httpx.Response(
            response.status_code,
            headers=headers,
            content=b"".join(chunks),
            request=response.request,
        )


async def fetch_page(
    url: str,
    timeout: float = 30,
    *,
    allowed_domain_url: str | None = None,
) -> str | None:
    """Fetch a single page and return raw HTML, or None on failure."""
    try:
        _validate_url(url)
        _validate_allowed_domain(url, allowed_domain_url)
    except ValueError as exc:
        logger.warning("URL validation failed for %s: %s", url, type(exc).__name__)
        return None

    try:
        async with httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=False,
            headers={
                "User-Agent": settings.user_agent,
                "Accept": "text/html,application/xhtml+xml",
            },
        ) as client:
            current_url = url
            for redirect_count in range(_MAX_REDIRECTS + 1):
                try:
                    _validate_url(current_url)
                    _validate_allowed_domain(current_url, allowed_domain_url)
                except ValueError as exc:
                    logger.warning("URL validation failed for %s: %s", current_url, type(exc).__name__)
                    return None

                # Stream the response so we can enforce a size limit.
                async with client.stream("GET", current_url) as resp:
                    next_url = _redirect_target(resp)
                    if next_url:
                        if redirect_count >= _MAX_REDIRECTS:
                            logger.warning("Too many redirects for %s", url)
                            return None
                        current_url = next_url
                        continue

                    if resp.status_code != 200:
                        logger.warning("Non-200 for %s: %s", url, resp.status_code)
                        return None
                    content_type = resp.headers.get("content-type", "")
                    if "text/html" not in content_type and "application/xhtml" not in content_type:
                        logger.debug("Skipping non-HTML: %s (%s)", url, content_type)
                        return None

                    # Read up to the size limit.
                    chunks: list[bytes] = []
                    total = 0
                    async for chunk in resp.aiter_bytes(chunk_size=65536):
                        total += len(chunk)
                        if total > _MAX_RESPONSE_BYTES:
                            logger.warning("Response too large for %s (>%d bytes), aborting", url, _MAX_RESPONSE_BYTES)
                            return None
                        chunks.append(chunk)

                    body = b"".join(chunks)
                    encoding = resp.encoding or "utf-8"
                    return body.decode(encoding, errors="replace")
            logger.warning("Too many redirects for %s", url)
            return None
    except Exception as e:  # noqa: BLE001  Isolate optional provider failures
        logger.error("Fetch failed for %s: %s", url, type(e).__name__)
        return None


async def fetch_robots_parser(domain_url: str, timeout: float = 10) -> RobotFileParser | None:
    """Fetch robots.txt for a domain and return a parsed policy, or None."""
    parsed = urlparse(domain_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        _validate_url(robots_url)
    except ValueError as exc:
        logger.warning("Robots URL validation failed for %s: %s", robots_url, type(exc).__name__)
        return None

    try:
        async with httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=False,
            headers={"User-Agent": settings.user_agent, "Accept": "text/plain,*/*"},
        ) as client:
            resp = await _request_with_validated_redirects(
                client,
                "GET",
                robots_url,
                allowed_domain_url=domain_url,
                max_response_bytes=settings.max_robots_txt_bytes,
            )
        if resp.status_code >= 400:
            return None
        parser = RobotFileParser()
        parser.set_url(robots_url)
        parser.parse(resp.text.splitlines())
        return parser
    except ResponseTooLargeError as exc:
        logger.warning(
            "robots.txt too large (%d bytes over %d) for %s",
            exc.observed,
            exc.limit,
            domain_url,
        )
        return None
    except Exception as exc:  # noqa: BLE001  Isolate optional provider failures
        logger.warning("Failed to fetch robots.txt for %s: %s", domain_url, type(exc).__name__)
        return None


def robots_allows(parser: RobotFileParser | None, url: str, user_agent: str | None = None) -> bool:
    """Return whether robots.txt allows fetching *url*; missing policy allows."""
    if parser is None:
        return True
    return parser.can_fetch(user_agent or settings.user_agent, url)


async def fetch_pages_batch(urls: list[str], concurrency: int = 5) -> dict[str, str | None]:
    """Fetch multiple pages with concurrency control and delay between requests."""
    semaphore = asyncio.Semaphore(concurrency)
    results: dict[str, str | None] = {}

    async def _fetch(url: str):
        async with semaphore:
            html = await fetch_page(url)
            results[url] = html
            await asyncio.sleep(settings.crawl_delay_seconds)

    await asyncio.gather(*[_fetch(u) for u in urls])
    return results
