import importlib.util
from datetime import date
from pathlib import Path

import httpx
import pytest

spec = importlib.util.spec_from_file_location("search_console", Path(__file__).parents[2] / "scripts/search_console.py")
connector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(connector)
day = date(2026, 5, 1)


def test_connector_uses_fixed_google_origin_and_preserves_query_page_rows():
    def handle(request):
        assert request.url.host == "www.googleapis.com"
        assert b"https%3A%2F%2Fexample.org%2F" in request.url.raw_path
        assert b'["query","page"]' in request.content
        return httpx.Response(200, json={"rows": [
            {"keys": ["crm, setup", "https://example.org/a"], "clicks": 2.0, "impressions": 70.0, "position": 6.8},
            {"keys": ["=1+1", "https://example.org/b"], "clicks": 0, "impressions": 6, "position": 3},
        ]})
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        csv = connector.fetch_csv(client,"https://example.org/",day,day,10).decode()
    assert '"crm, setup",https://example.org/a,2,70,6.8' in csv
    assert "'=1+1," in csv


@pytest.mark.parametrize("response", [{}, {"rows":[]}, {"rows":[{"keys":[]}]},
    {"rows":[{"keys":["a","https://example.org"],"clicks":3,"impressions":1,"position":1}]}])
def test_bad_exports_fail_before_writing(response):
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200,json=response))) as client, pytest.raises(ValueError):
        connector.fetch_csv(client,"sc-domain:example.org",day,day,10)
