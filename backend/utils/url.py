"""Shared URL utilities for CSIP agents."""

from urllib.parse import urlparse


def canonical_site_url(url: str) -> str:
    """Return a stable scheme/host root URL for owned or competitor sites."""
    parsed = urlparse(url)
    scheme = (parsed.scheme or "https").lower()
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return url
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port = parsed.port
    default_port = (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    netloc = host if port is None or default_port else f"{host}:{port}"
    return f"{scheme}://{netloc}/"


def _host_without_www(host: str) -> str:
    return host.removeprefix("www.")


def url_matches_domain(url: str, domain_url: str) -> bool:
    """Return True if *url* belongs to the same host or apex/www peer."""
    url_host = (urlparse(url).hostname or "").lower().rstrip(".")
    domain_host = (urlparse(domain_url).hostname or "").lower().rstrip(".")
    return bool(
        url_host
        and domain_host
        and (
            url_host == domain_host
            or _host_without_www(url_host) == _host_without_www(domain_host)
        )
    )


def configured_fetch_url_error(url: str) -> str | None:
    """Return a config-time rejection reason for crawler-controlled URLs."""
    parsed = urlparse(url)
    if parsed.username or parsed.password:
        return "must not include credentials"
    if parsed.fragment:
        return "must not include a fragment"
    return None
