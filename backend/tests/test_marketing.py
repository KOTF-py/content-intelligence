import json
import runpy
import sys
from datetime import date
from pathlib import Path

import httpx
import pytest

api = runpy.run_path(str(Path(__file__).parents[2] / "scripts/marketing.py"))
site = "https://relay.example"
day = date(2026, 5, 1)


def report():
    return {"metricHeaders": [{"name": name} for name in ("sessions", "engagedSessions", "sessionKeyEventRate")],
                "dimensionHeaders": [{"name": "landingPage"}], "rowCount": 1, "rows": [{
                    "dimensionValues": [{"value": "/a"}], "metricValues": [{"value": n} for n in ("14", "9", "0.5")]
                }]}


def fetch(response):
    def handle(req):
        assert str(req.url) == "https://analyticsdata.googleapis.com/v1beta/properties/123:runReport"
        assert req.headers["authorization"] == "Bearer fixture"
        body = json.loads(req.content)
        assert [x["filter"]["stringFilter"]["value"] for x in body["dimensionFilter"]["andGroup"]["expressions"]] == [
            "Organic Search", "relay.example"]
        return httpx.Response(200, json=response)
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        return api["analytics"](client, site, "123", "fixture", day, day)


def test_ga4_partial_and_metrics():
    data = fetch(dict(report(), metadata={"subjectToThresholding": True}))
    assert data["pages"] == [{"path": "/a", "sessions": 14, "engaged": 9, "rate": 0.5}]
    assert data["partial"] and data["start"] == day.isoformat()


@pytest.mark.parametrize("bad", [{"rowCount": 2}, {"rows": []}, {"metricHeaders": []}])
def test_ga4_blocks_partial_pagination_and_schema_drift(bad):
    with pytest.raises(ValueError):
        fetch(dict(report(), **bad))


def test_ga4_rejects_impossible_values():
    result = report()
    result["rows"][0]["metricValues"][-1]["value"] = "NaN"
    with pytest.raises(ValueError):
        fetch(result)


def test_public_wordpress_fetches_all_pages_without_credentials():
    def handle(req):
        assert req.method == "GET" and "authorization" not in req.headers
        assert req.url.host == "relay.example" and req.url.params["status"] == "publish"
        path = req.url.path + req.url.params["page"]
        return httpx.Response(200, headers={"X-WP-TotalPages": "2"}, json=[
            {"link": site + path, "modified_gmt": "2026-03-29T04:30:22"}])
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        data = api["wordpress"](client, site)
    assert len(data) == 4 and data[-1] == {"path": "/wp-json/wp/v2/pages2", "modified": "2026-03-29"}


def test_no_redirect_following():
    with httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(
            302, headers={"Location": "https://other.invalid"}))) as client, pytest.raises(httpx.HTTPStatusError):
        api["wordpress"](client, site)


@pytest.mark.parametrize("invalid", ["http://relay.example", "https://user@relay.example", "https://relay.example/a"])
def test_origin_only(invalid):
    with pytest.raises(ValueError):
        api["origin"](invalid)


def test_combined_cli_private_export(tmp_path, monkeypatch):
    destination = tmp_path / "context.json"
    real = httpx.Client

    def fake(req):
        if req.url.host == "analyticsdata.googleapis.com":
            return httpx.Response(200, json=report())
        assert "authorization" not in req.headers
        posts = req.url.path.endswith("posts")
        return httpx.Response(200, headers={"X-WP-TotalPages": str(int(posts))}, json=[
            {"link": site + "/a", "modified_gmt": "2026-04-03T11:00:00"}] if posts else [])

    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(fake), **kw))
    monkeypatch.setenv("CSIP_GA4_ACCESS_TOKEN", "test-token")
    monkeypatch.setattr(sys, "argv", ["marketing.py", "--site", site, "--ga4-property", "123", "--start",
                                      str(day), "--end", str(day), "--wordpress", "--output", str(destination)])
    api["main"]()
    data = destination.read_text()
    assert "test-token" not in data and json.loads(data)["wordpress"][0]["path"] == "/a"
    with pytest.raises(SystemExit):
        api["main"]()
    assert destination.read_text() == data


def test_verified_empty_ga_report():
    empty = report()
    del empty["rows"], empty["rowCount"]
    assert fetch(empty)["pages"] == []
    assert fetch(dict(empty, rowCount=0, rows=[]))["pages"] == []
    for invalid in ({"rowCount": 1}, {"error": {}}, {"rowCount": False}, {"dimensionHeaders": []}):
        with pytest.raises(ValueError):
            fetch(dict(empty, **invalid))
