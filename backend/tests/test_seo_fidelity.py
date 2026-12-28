from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from agents import seo_agent as seo
from agents.tools import seo_api


@pytest.mark.asyncio
async def test_volume_source_uses_google_ads_without_implying_organic_difficulty(monkeypatch):
    post = AsyncMock(return_value={"tasks": [{"result": [
        {"keyword": "example", "search_volume": 120, "competition": "HIGH",
         "competition_index": 86, "cpc": None}]}]})
    monkeypatch.setattr(seo_api, "_cached_post", post)
    rows = await seo_api.get_search_volume(["example"])
    assert post.await_args.args[0] == "/v3/keywords_data/google_ads/search_volume/live"
    assert rows[0]["monthly_volume"] == 120
    assert rows[0]["competition"] == 0.86
    assert rows[0].get("difficulty") is None


@pytest.mark.asyncio
async def test_paid_competition_does_not_change_organic_ranking(monkeypatch):
    db = MagicMock()
    gaps = [SimpleNamespace(topic=topic, id=i, severity=0.8) for i, topic in enumerate(["first", "second"])]
    result = MagicMock()
    result.scalars.return_value.all.return_value = gaps
    db.execute = AsyncMock(return_value=result)
    db.commit = AsyncMock()
    monkeypatch.setattr(seo, "_seo_record_for_gap", AsyncMock(return_value=None))
    monkeypatch.setattr(seo, "SEOData", SimpleNamespace)
    monkeypatch.setattr(seo, "_fetch_serp_features_for_intent", AsyncMock(return_value=[]))
    monkeypatch.setattr(seo, "get_search_volume", AsyncMock(return_value=[
        {"keyword": g.topic, "competition": c, "monthly_volume": 600}
        for g, c in zip(gaps, [0.1, 0.9])
    ]))
    await seo.enrich_gaps_with_seo("test", db)
    assert gaps[0].priority_score == gaps[1].priority_score
    assert len(db.add.call_args_list) == 2
    assert all(call.args[0].difficulty is None for call in db.add.call_args_list)


@pytest.mark.asyncio
async def test_related_rows_tolerate_null_metrics(monkeypatch):
    response = {"tasks": [{"result": [{"items": [
        {"keyword_data": {"keyword": "first", "keyword_info": None, "keyword_properties": None}},
        {"keyword_data": {"keyword": "second", "keyword_properties": {"keyword_difficulty": 0}}}
    ]}]}]}
    monkeypatch.setattr(seo_api, "_cached_post", AsyncMock(return_value=response))
    rows = await seo_api.get_related_keywords("test")
    assert [r["difficulty"] for r in rows] == [None, 0]
