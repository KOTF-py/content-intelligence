import pytest
from pydantic import ValidationError

from api import routes_ingest


def test_url_ingest_request_requires_http_url():
    body = routes_ingest.UrlIngestRequest(
        project_id="project-1",
        url="https://example.com/guide",
    )

    assert str(body.url) == "https://example.com/guide"


@pytest.mark.parametrize("url", ["not-a-url", "ftp://example.com/guide", "file:///tmp/doc.html"])
def test_url_ingest_request_rejects_invalid_or_non_http_urls(url):
    with pytest.raises(ValidationError):
        routes_ingest.UrlIngestRequest(project_id="project-1", url=url)
