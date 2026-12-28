"""Read-only provider clients shared by scheduled sync and offline diagnostics."""

import csv
import io
import json
import math
import re
from datetime import date, datetime
from urllib.parse import quote, urlsplit

import httpx

LIMIT = 10000
MAX_BYTES = 2_000_000


def origin(site):
    parsed = urlsplit(site)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
        or parsed.netloc.lower() != parsed.hostname
        or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,63}", parsed.hostname)
    ):
        raise ValueError("Provide the HTTPS site origin without a path.")
    return "https://" + parsed.hostname


def read(client, method, url, **options):
    with client.stream(method, url, follow_redirects=False, **options) as response:
        response.raise_for_status()
        data = bytearray()
        for block in response.iter_bytes(65536):
            if len(data) + len(block) > 5_000_000:
                raise ValueError("Response too large.")
            data.extend(block)
        return json.loads(data), response.headers


def analytics(client, site, prop, token, start, end):
    if (
        not re.fullmatch(r"[1-9]\d{0,19}", prop)
        or not token
        or not start
        or not end
        or start > end
        or end > date.today()
    ):
        raise ValueError("Check property, dates and read-only access token.")
    host = urlsplit(origin(site)).hostname
    fields = ["sessions", "engagedSessions", "sessionKeyEventRate"]
    body = {
        "dateRanges": [{"startDate": start.isoformat(), "endDate": end.isoformat()}],
        "dimensions": [{"name": "landingPage"}],
        "metrics": [{"name": name} for name in fields],
        "dimensionFilter": {
            "andGroup": {
                "expressions": [
                    {
                        "filter": {
                            "fieldName": key,
                            "stringFilter": {"matchType": "EXACT", "value": value},
                        }
                    }
                    for key, value in (
                        ("sessionDefaultChannelGroup", "Organic Search"),
                        ("hostName", host),
                    )
                ]
            }
        },
        "limit": str(LIMIT),
    }
    result, _ = read(
        client,
        "POST",
        "https://analyticsdata.googleapis.com/v1beta/properties/" + prop + ":runReport",
        json=body,
        headers={"Authorization": "Bearer " + token},
    )
    rows = result.get("rows", [])
    count = result.get("rowCount", 0)
    if (
        "error" in result
        or not isinstance(rows, list)
        or type(count) is not int
        or len(rows) > LIMIT
        or count != len(rows)
        or [h["name"] for h in result["metricHeaders"]] != fields
        or [h["name"] for h in result["dimensionHeaders"]] != ["landingPage"]
    ):
        raise ValueError("Incomplete report.")
    pages = []
    seen = set()
    for row in rows:
        (path,) = [v["value"] for v in row["dimensionValues"]]
        if path in ("(not set)", "(other)", ""):
            continue
        if (
            not path.startswith("/")
            or path.startswith("//")
            or any(c in path for c in "?#\\")
            or path in seen
        ):
            raise ValueError("Ambiguous page.")
        seen.add(path)
        sessions, engaged, rate = [v["value"] for v in row["metricValues"]]
        if not (re.fullmatch(r"\d+", sessions) and re.fullmatch(r"\d+", engaged)):
            raise ValueError("Invalid metric.")
        sessions, engaged, rate = int(sessions), int(engaged), float(rate)
        if not (
            0 <= engaged <= sessions
            and sessions > 0
            and math.isfinite(rate)
            and 0 <= rate <= 1
        ):
            raise ValueError("Invalid metric.")
        pages.append(
            {"path": path, "sessions": sessions, "engaged": engaged, "rate": rate}
        )
    meta = result.get("metadata", {})
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "pages": pages,
        "partial": bool(
            len(pages) != len(rows)
            or meta.get("subjectToThresholding")
            or meta.get("dataLossFromOtherRow")
            or meta.get("samplingMetadatas")
        ),
    }


def wordpress(client, site):
    base = origin(site)
    pages = []
    seen = set()
    for kind in ("posts", "pages"):
        page = 1
        total = None
        while True:
            rows, headers = read(
                client,
                "GET",
                base + "/wp-json/wp/v2/" + kind,
                params={
                    "status": "publish",
                    "_fields": "link,modified_gmt",
                    "per_page": 100,
                    "page": page,
                    "orderby": "id",
                    "order": "asc",
                },
            )
            count = int(headers["X-WP-TotalPages"])
            if (
                not isinstance(rows, list)
                or len(rows) > 100
                or not 0 <= count <= 100
                or (total is not None and total != count)
                or (not rows) != (count == 0)
            ):
                raise ValueError("WordPress returned inconsistent pagination.")
            total = count
            for row in rows:
                url = urlsplit(row["link"])
                path = url.path or "/"
                if (
                    url.scheme != "https"
                    or url.netloc.lower() != base[8:]
                    or url.query
                    or url.fragment
                    or path.startswith("//")
                    or "\\" in path
                    or path in seen
                    or len(pages) >= LIMIT
                ):
                    raise ValueError("Use unique same-origin WordPress permalinks.")
                seen.add(path)
                modified = datetime.strptime(row["modified_gmt"], "%Y-%m-%dT%H:%M:%S")
                pages.append({"path": path, "modified": modified.date().isoformat()})
            if page >= count:
                break
            page += 1
    if not pages:
        raise ValueError("No published pages or posts.")
    return pages


def fetch_csv(
    client: httpx.Client, site: str, start: date, end: date, limit: int
) -> bytes:
    if not site.strip() or start > end or not 1 <= limit <= 10_000:
        raise ValueError("Check property, dates and row limit (1 to 10000).")
    # Encode the property as a single segment. Tokens only go to Google.
    url = (
        "https://www.googleapis.com/webmasters/v3/sites/"
        + quote(site, safe="")
        + "/searchAnalytics/query"
    )
    payload, _ = read(
        client,
        "POST",
        url,
        json={
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "type": "web",
            "dimensions": ["query", "page"],
            "aggregationType": "auto",
            "dataState": "final",
            "rowLimit": limit,
        },
    )
    rows = payload.get("rows") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows or len(rows) > limit:
        raise ValueError(
            "No usable rows returned. Check the property and reporting period."
        )
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        ["Query", "Page", "Clicks", "Impressions", "Position", "Start", "End"]
    )
    for row in rows:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("keys"), list)
            or len(row["keys"]) != 2
        ):
            raise ValueError("Unexpected query and page dimensions.")
        query, page = row["keys"]
        if not isinstance(query, str) or not query.strip() or not isinstance(page, str):
            raise ValueError("Missing query or page.")
        parsed = urlsplit(page)
        if (
            parsed.scheme not in ("https", "http")
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            raise ValueError("Invalid page URL returned.")
        clicks, impressions, position = [
            row.get(k) for k in ("clicks", "impressions", "position")
        ]
        if (
            not all(
                type(n) in (float, int) and math.isfinite(n)
                for n in (clicks, impressions, position)
            )
            or not float(clicks).is_integer()
            or not float(impressions).is_integer()
            or impressions < 1
            or clicks < 0
            or clicks > impressions
            or position < 1
        ):
            raise ValueError("Invalid search metrics returned.")
        # Avoid spreadsheet formulas if someone opens the export before import.
        if query.lstrip().startswith(
            ("=", "+", "-", "@", "＝", "＋", "－", "＠")
        ) or any(ord(c) < 32 for c in query):
            query = "'" + " ".join(query.split())
        writer.writerow(
            [
                query,
                page,
                int(clicks),
                int(impressions),
                round(position, 4),
                start.isoformat(),
                end.isoformat(),
            ]
        )
    data = output.getvalue().encode("utf-8")
    if len(data) > 2_000_000:
        raise ValueError("The export exceeds 2 MB. Reduce --limit.")
    return data
