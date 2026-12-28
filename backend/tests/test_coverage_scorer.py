from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from agents import coverage_scorer
from config import Settings


class _ScalarOneResult:
    def __init__(self, row):
        self._row = row

    def scalar_one_or_none(self):
        return self._row


class _ScalarRows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _RowsResult:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return _ScalarRows(self._rows)


def test_coverage_scorer_uses_configured_gap_thresholds(monkeypatch):
    scorer = coverage_scorer.CoverageScorer()
    chunks = [{"content": "A short definition with no citations.", "metadata": {}}]

    monkeypatch.setattr(coverage_scorer.settings, "coverage_missing_threshold", 0.9, raising=False)
    monkeypatch.setattr(coverage_scorer.settings, "coverage_shallow_threshold", 0.95, raising=False)
    assert scorer.score_topic("strategy", chunks)["gap_type"] == "missing"

    monkeypatch.setattr(coverage_scorer.settings, "coverage_missing_threshold", 0.0, raising=False)
    monkeypatch.setattr(coverage_scorer.settings, "coverage_shallow_threshold", 0.95, raising=False)
    assert scorer.score_topic("strategy", chunks)["gap_type"] == "shallow"


def test_coverage_requires_direct_or_semantic_support(monkeypatch):
    match = coverage_scorer._supports_topic
    paraphrase = {
        "content": "Review visitor counts by referral source to find which ads brought readers.",
        "vector_score": 0.61,
    }
    assert match("Website analytics", paraphrase)
    assert match("A/B testing", {"content": "A-B testing for newsletter signups"})
    assert not match("AI", {"content": "paid advertising"})
    assert not match("Equine veterinary surgery", {
        "content": "Explore site visits", "vector_score": 0.25, "score": 8, "bm25_score": 8,
    })
    assert not match("Visitor retention", {"content": "A visitor report", "score": 8})
    assert not match("Website analytics", {"content": " ", "vector_score": 0.92})
    assert not match("", paraphrase)
    monkeypatch.setattr(coverage_scorer.settings, "coverage_min_vector_score", 0.7)
    assert not match("Website analytics", paraphrase)


def test_settings_reject_invalid_coverage_thresholds():
    try:
        Settings(debug=True, coverage_search_results=0)
    except ValueError as exc:
        assert "CSIP_COVERAGE_SEARCH_RESULTS" in str(exc)
    else:
        raise AssertionError("coverage search result count should be positive")

    for field in (
        "coverage_min_vector_score",
        "coverage_missing_threshold",
        "coverage_shallow_threshold",
        "coverage_stale_freshness_threshold",
    ):
        try:
            Settings(debug=True, **{field: 1.1})
        except ValueError as exc:
            assert field.upper() in str(exc).replace("CSIP_", "")
        else:
            raise AssertionError(f"{field} should reject values above 1")

    try:
        Settings(debug=True, coverage_missing_threshold=0.7, coverage_shallow_threshold=0.7)
    except ValueError as exc:
        assert "CSIP_COVERAGE_MISSING_THRESHOLD" in str(exc)
    else:
        raise AssertionError("missing threshold must be smaller than shallow threshold")


@pytest.mark.asyncio
async def test_score_project_coverage_passes_org_scope_to_rag(monkeypatch):
    project = SimpleNamespace(org_id="org-1")
    topic = SimpleNamespace(
        id="topic-1",
        name="Sitemap Strategy",
        depth=1,
        coverage_score=None,
        extra_data={"existing": True},
        content_count=0,
    )
    db = AsyncMock()
    db.commit = AsyncMock()
    db.execute = AsyncMock(side_effect=[
        _ScalarOneResult(project),
        _RowsResult([topic]),
    ])
    search_calls = []

    class FakeRag:
        async def search(self, query, *, n_results, hybrid, project_id=None, org_id=None):
            search_calls.append({
                "query": query,
                "n_results": n_results,
                "hybrid": hybrid,
                "project_id": project_id,
                "org_id": org_id,
            })
            return [
                {"content": "Sitemap strategy for publishers", "metadata": {}},
                {"content": "Quarterly hiring plan", "vector_score": 0.26},
            ]

    monkeypatch.setattr(coverage_scorer, "get_rag_service", lambda: FakeRag())
    monkeypatch.setattr(
        coverage_scorer.CoverageScorer,
        "score_topic",
        lambda self, topic_name, chunks: {
            "overall": 0.99,
            "depth": 1.0,
            "freshness": 1.0,
            "authority": 1.0,
            "completeness": 1.0,
            "aspects_covered": ["what"],
            "aspects_missing": [],
            "gap_type": "none",
        },
    )

    result = await coverage_scorer.score_project_coverage("project-1", db)

    assert search_calls == [{
        "query": "Sitemap Strategy",
        "n_results": coverage_scorer.settings.coverage_search_results,
        "hybrid": True,
        "project_id": "project-1",
        "org_id": "org-1",
    }]
    assert topic.coverage_score == 0.99
    assert topic.content_count == 1
    assert topic.extra_data == {"existing": True, "coverage_scored": True}
    assert result[0]["topic_id"] == "topic-1"
    db.commit.assert_awaited_once()
