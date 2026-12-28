from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from api import routes_seo


def test_keyword_query_normalizes_whitespace():
    query = routes_seo.KeywordQuery(keyword="  enterprise   content strategy  ")

    assert query.keyword == "enterprise content strategy"


@pytest.mark.parametrize("keyword", ["   ", "x" * 121, "content\x00strategy"])
def test_keyword_query_rejects_unsafe_or_unbounded_input(keyword):
    with pytest.raises(ValidationError):
        routes_seo.KeywordQuery(keyword=keyword)


@pytest.mark.asyncio
async def test_keyword_lookup_uses_normalized_keyword(monkeypatch):
    get_search_volume = AsyncMock(return_value=[{"keyword": "enterprise seo"}])
    record_usage = AsyncMock()
    db = AsyncMock()
    db.commit = AsyncMock()

    monkeypatch.setattr(routes_seo, "get_search_volume", get_search_volume)
    monkeypatch.setattr(routes_seo, "record_billable_usage", record_usage)

    route = routes_seo.keyword_lookup.__wrapped__
    result = await route(
        request=MagicMock(),
        body=routes_seo.KeywordQuery(keyword="  enterprise   seo  "),
        actor={"org_id": "org-1", "user_id": "user-1", "role": "editor"},
        db=db,
        _plan={},
    )

    assert result == {"results": [{"keyword": "enterprise seo"}]}
    get_search_volume.assert_awaited_once_with(["enterprise seo"])
    record_usage.assert_awaited_once_with(db, "org-1", "api_calls_per_day")
    db.commit.assert_awaited_once()
