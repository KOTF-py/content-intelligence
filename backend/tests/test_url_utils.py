from utils.url import canonical_site_url, configured_fetch_url_error, url_matches_domain


def test_canonical_site_url_normalizes_site_root():
    assert canonical_site_url("https://EXAMPLE.com/blog/posts?utm=1#top") == "https://example.com/"
    assert canonical_site_url("http://example.com:80/path") == "http://example.com/"
    assert canonical_site_url("https://example.com:8443/path") == "https://example.com:8443/"


def test_url_matches_domain_ignores_host_case_and_trailing_dot():
    assert url_matches_domain("https://EXAMPLE.com/sitemap.xml", "https://example.com./")
    assert not url_matches_domain("https://other.example/sitemap.xml", "https://example.com/")


def test_url_matches_domain_allows_apex_www_peers_only():
    assert url_matches_domain("https://www.example.com/sitemap.xml", "https://example.com/")
    assert url_matches_domain("https://example.com/sitemap.xml", "https://www.example.com/")
    assert not url_matches_domain("https://app.example.com/sitemap.xml", "https://example.com/")


def test_configured_fetch_url_error_rejects_credentials_and_fragments():
    assert configured_fetch_url_error("https://user:pass@example.com/sitemap.xml") == "must not include credentials"
    assert configured_fetch_url_error("https://example.com/sitemap.xml#section") == "must not include a fragment"
    assert configured_fetch_url_error("https://example.com/sitemap.xml") is None
