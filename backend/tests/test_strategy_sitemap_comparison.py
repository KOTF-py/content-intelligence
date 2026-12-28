import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from agents.orchestrator import (
    _adjust_priority_for_evidence,
    _build_query_intent_coverage,
    _build_sitemap_competitive_comparison,
    _build_topic_catalog,
    _call_llm_for_strategy,
    _gather_seo,
    _heuristic_strategy,
    _normalize_evidence_items,
    _normalize_evidence_items_with_audit,
    _normalize_strategy_recommendation_for_storage,
    _normalized_strategy_gap_ids,
    _page_sitemap_summary,
    _page_topic_coverage,
    _strategy_evidence_quality_audit,
    _strategy_input_quality_audit,
    _strategy_recommendation_gap_links,
    _url_intent,
    _url_type,
    generate_strategy,
)
from utils.time import utc_now


def _page(url: str, lastmod=None, title=None, topics_covered=None):
    return SimpleNamespace(
        url=url,
        title=title,
        sitemap_lastmod=lastmod,
        topics_covered=topics_covered or [],
    )


def test_url_type_classifies_common_sitemap_segments():
    assert _url_type("https://example.com/") == "home"
    assert _url_type("https://example.com/blog/how-to-rank") == "editorial"
    assert _url_type("https://example.com/docs/setup") == "documentation"
    assert _url_type("https://example.com/products/content-intelligence") == "product"
    assert _url_type("https://example.com/compare/acme-alternative") == "comparison"
    assert _url_type("https://example.com/customers/acme") == "case_study"


def test_url_intent_classifies_funnel_intent():
    assert _url_intent("https://example.com/") == "navigation"
    assert _url_intent("https://example.com/blog/how-to-rank") == "informational"
    assert _url_intent("https://example.com/compare/acme-alternative") == "comparison"
    assert _url_intent("https://example.com/products/content-intelligence") == "product"
    assert _url_intent("https://example.com/pricing") == "conversion"
    assert _url_intent("https://example.com/docs/setup") == "support"
    assert _url_intent("https://example.com/customers/acme") == "proof"


def test_sitemap_comparison_surfaces_competitor_url_type_and_depth_gaps():
    now = utc_now()
    owned_pages = [
        _page("https://owner.test/", now),
        _page("https://owner.test/blog/one", now - timedelta(days=100)),
    ]
    competitor_pages = [
        _page("https://competitor.test/blog/one", now),
        _page("https://competitor.test/blog/two", now),
        _page("https://competitor.test/blog/three", now),
        _page("https://competitor.test/docs/a/b/c", now - timedelta(days=400)),
    ]
    owned_summary = _page_sitemap_summary(owned_pages)
    competitor_summary = _page_sitemap_summary(competitor_pages)

    comparison = _build_sitemap_competitive_comparison(
        [
            {
                "domain_id": "domain-1",
                "domain": "https://owner.test",
                "sitemap_url": "https://owner.test/sitemap.xml",
                "page_count": len(owned_pages),
                "indexed_page_count": len(owned_pages),
                "pages_with_sitemap_metadata": 2,
                "pages_with_sitemap_url": 2,
                "pages_with_sitemap_lastmod": 2,
                "latest_sitemap_lastmod": now.isoformat(),
                **owned_summary,
            }
        ],
        [
            {
                "competitor_domain_id": "competitor-1",
                "name": "Competitor",
                "url": "https://competitor.test",
                "sitemap_url": "https://competitor.test/sitemap.xml",
                "pages": len(competitor_pages),
                "indexed_page_count": len(competitor_pages),
                "pages_with_sitemap_metadata": 4,
                "pages_with_sitemap_url": 4,
                "pages_with_sitemap_lastmod": 4,
                "latest_sitemap_lastmod": now.isoformat(),
                **competitor_summary,
            }
        ],
    )

    editorial_gap = next(row for row in comparison["url_type_gaps"] if row["segment"] == "editorial")
    assert editorial_gap["owned"] == 1
    assert editorial_gap["competitors"] == 3
    assert editorial_gap["delta"] == 2
    assert editorial_gap["source_id"] == "sitemap:url_type:editorial"
    assert any(row["segment"] == "4+" for row in comparison["depth_gaps"])
    assert comparison["freshness_comparison"][0]["segment"] == "fresh_30d"
    assert comparison["freshness_comparison"][0]["source_id"] == "sitemap:freshness:fresh-30d"
    assert comparison["owned_sitemap_sources"][0] == {
        "source_id": "sitemap:source:owned:https-owner-test",
        "source_type": "owned",
        "domain_id": "domain-1",
        "owned_domain_id": "domain-1",
        "label": "https://owner.test",
        "url": "https://owner.test",
        "sitemap_url": "https://owner.test/sitemap.xml",
        "page_count": 2,
        "indexed_page_count": 2,
        "pages_with_sitemap_metadata": 2,
        "pages_with_sitemap_url": 2,
        "pages_with_sitemap_lastmod": 2,
        "latest_sitemap_lastmod": now.isoformat(),
        "metadata_coverage": 1.0,
    }
    assert comparison["competitor_sitemap_sources"][0] == {
        "source_id": "sitemap:source:competitor:https-competitor-test",
        "source_type": "competitor",
        "competitor_domain_id": "competitor-1",
        "competitor_id": "competitor-1",
        "label": "Competitor",
        "url": "https://competitor.test",
        "sitemap_url": "https://competitor.test/sitemap.xml",
        "page_count": 4,
        "indexed_page_count": 4,
        "pages_with_sitemap_metadata": 4,
        "pages_with_sitemap_url": 4,
        "pages_with_sitemap_lastmod": 4,
        "latest_sitemap_lastmod": now.isoformat(),
        "metadata_coverage": 1.0,
    }


def test_sitemap_comparison_surfaces_intent_gaps():
    owned_pages = [
        _page("https://owner.test/blog/one"),
        _page("https://owner.test/docs/setup"),
    ]
    competitor_pages = [
        _page("https://competitor.test/compare/owner-alternative"),
        _page("https://competitor.test/compare/owner-vs-competitor"),
        _page("https://competitor.test/pricing"),
        _page("https://competitor.test/products/platform"),
    ]

    comparison = _build_sitemap_competitive_comparison(
        [{"page_count": len(owned_pages), **_page_sitemap_summary(owned_pages)}],
        [{"pages": len(competitor_pages), **_page_sitemap_summary(competitor_pages)}],
    )

    comparison_gap = next(row for row in comparison["intent_gaps"] if row["segment"] == "comparison")
    assert comparison_gap["owned"] == 0
    assert comparison_gap["competitors"] == 2
    assert comparison_gap["delta"] == 2
    assert comparison_gap["source_id"] == "sitemap:intent:comparison"
    assert comparison["owned_intent_counts"]["informational"] == 1
    assert comparison["competitor_intent_counts"]["conversion"] == 1


def test_query_intent_coverage_compares_seo_demand_to_sitemap_intents():
    seo_data = [
        {
            "keyword": "content strategy pricing",
            "volume": 1800,
            "search_intent": "conversion",
            "intent_confidence": 0.86,
            "gap_topic": "pricing",
        },
        {
            "keyword": "content strategy demo",
            "volume": 700,
            "search_intent": "conversion",
            "intent_confidence": 0.78,
            "gap_topic": "demo",
        },
    ]
    comparison = {
        "owned_intent_counts": {"informational": 3},
        "competitor_intent_counts": {"conversion": 4},
    }

    coverage = _build_query_intent_coverage(seo_data, comparison)

    gap = coverage["gaps"][0]
    assert gap["intent"] == "conversion"
    assert gap["source_id"] == "sitemap:query_intent:conversion"
    assert gap["query_volume"] == 2500
    assert gap["owned_sitemap_pages"] == 0
    assert gap["competitor_sitemap_pages"] == 4
    assert gap["top_keywords"][0]["keyword"] == "content strategy pricing"


def test_gather_seo_includes_search_intent_metadata():
    fetched_at = datetime(2026, 6, 4, 12, 0, 0)
    seo = SimpleNamespace(
        keyword="best content strategy tools",
        monthly_volume=1200,
        difficulty=42.0,
        cpc=3.25,
        serp_features=["people_also_ask"],
        related_keywords=["content strategy software"],
        search_intent="comparison",
        intent_confidence=0.82,
        intent_signals={"matched_terms": {"comparison": ["best"]}},
        fetched_at=fetched_at,
    )
    gap = SimpleNamespace(topic="content strategy tools", severity=0.7)

    class FakeDB:
        async def execute(self, _statement):
            return SimpleNamespace(all=lambda: [(seo, gap)])

    rows = asyncio.run(_gather_seo("project-1", FakeDB()))

    assert rows[0]["search_intent"] == "comparison"
    assert rows[0]["intent_confidence"] == 0.82
    assert rows[0]["serp_features"] == ["people_also_ask"]
    assert rows[0]["intent_signals"]["matched_terms"]["comparison"] == ["best"]


def test_strategy_gap_ids_are_deduped_and_limited_to_known_gaps():
    gap_ids = _normalized_strategy_gap_ids(
        ["gap-1", "gap-1", "", " invented ", "gap-2", "gap-3"],
        valid_gap_ids={"gap-1", "gap-2"},
    )

    assert gap_ids == ["gap-1", "gap-2"]


def test_strategy_recommendation_gap_links_are_project_scoped():
    links = _strategy_recommendation_gap_links(
        project_id="project-1",
        recommendation_id="rec-1",
        gap_ids=["gap-1", "gap-2"],
    )

    assert [link.gap_id for link in links] == ["gap-1", "gap-2"]
    assert all(link.project_id == "project-1" for link in links)
    assert all(link.recommendation_id == "rec-1" for link in links)


def test_sitemap_comparison_surfaces_topic_level_gaps_with_examples():
    catalog = _build_topic_catalog(
        [{"id": "topic-1", "name": "AI Content Strategy"}],
        [{"id": "gap-1", "topic": "Technical SEO"}],
    )
    owned_pages = [
        _page("https://owner.test/blog/content-planning", title="Content planning"),
        _page("https://owner.test/technical-seo/checklist", title="Technical SEO checklist"),
    ]
    competitor_pages = [
        _page("https://competitor.test/ai-content-strategy/playbook", title="AI content strategy playbook"),
        _page("https://competitor.test/blog/ai-content-strategy-tools", title="AI content strategy tools"),
        _page("https://competitor.test/technical-seo/audit", title="Technical SEO audit"),
    ]
    owned_topic_coverage = _page_topic_coverage(owned_pages, catalog)
    competitor_topic_coverage = _page_topic_coverage(competitor_pages, catalog)

    comparison = _build_sitemap_competitive_comparison(
        [{"page_count": len(owned_pages), **owned_topic_coverage}],
        [{"pages": len(competitor_pages), **competitor_topic_coverage}],
    )

    topic_gap = comparison["topic_coverage_gaps"][0]
    assert topic_gap["topic"] == "AI Content Strategy"
    assert topic_gap["source_id"] == "sitemap:topic:ai-content-strategy"
    assert topic_gap["owned"] == 0
    assert topic_gap["competitors"] == 2
    assert topic_gap["delta"] == 2
    assert topic_gap["competitor_examples"][0]["url"].endswith("/ai-content-strategy/playbook")


def test_heuristic_strategy_adds_competitive_response_from_sitemap_gap():
    comparison = {
        "url_type_gaps": [
            {"segment": "comparison", "owned": 0, "competitors": 4, "delta": 4},
        ]
    }

    result = _heuristic_strategy([], [], [], comparison)

    assert result["recommendations"]
    recommendation = result["recommendations"][0]
    assert recommendation["category"] == "competitive_response"
    assert "Comparison" in recommendation["title"]
    assert recommendation["evidence_items"][0]["source_type"] == "sitemap"


def test_heuristic_strategy_prioritizes_topic_level_sitemap_gap():
    comparison = {
        "topic_coverage_gaps": [
            {
                "source_id": "sitemap:topic:ai-content-strategy",
                "topic": "AI Content Strategy",
                "owned": 0,
                "competitors": 3,
                "delta": 3,
                "competitor_examples": [
                    {"url": "https://competitor.test/ai-content-strategy", "title": "AI content strategy"}
                ],
            },
        ]
    }

    result = _heuristic_strategy([], [], [], comparison)

    recommendation = result["recommendations"][0]
    assert recommendation["category"] == "competitive_response"
    assert "AI Content Strategy" in recommendation["title"]
    assert recommendation["evidence_items"][0]["metric"] == "competitor_minus_owned_topic_pages"
    assert recommendation["evidence_items"][0]["source_id"] == "sitemap:topic:ai-content-strategy"
    assert recommendation["evidence_items"][0]["url"] == "https://competitor.test/ai-content-strategy"


def test_heuristic_strategy_adds_intent_gap_recommendation():
    comparison = {
        "intent_gaps": [
            {
                "source_id": "sitemap:intent:conversion",
                "segment": "conversion",
                "owned": 0,
                "competitors": 4,
                "delta": 4,
            },
        ]
    }

    result = _heuristic_strategy([], [], [], comparison)

    recommendation = result["recommendations"][0]
    assert recommendation["category"] == "competitive_response"
    assert "Conversion" in recommendation["title"]
    assert recommendation["evidence_items"][0]["metric"] == "competitor_minus_owned_intent_pages"
    assert recommendation["evidence_items"][0]["source_id"] == "sitemap:intent:conversion"


def test_heuristic_strategy_anchors_each_sitemap_recommendation_to_its_own_gap():
    comparison = {
        "url_type_gaps": [
            {
                "source_id": "sitemap:url_type:editorial",
                "segment": "editorial",
                "owned": 1,
                "competitors": 3,
                "delta": 2,
            },
            {
                "source_id": "sitemap:url_type:comparison",
                "segment": "comparison",
                "owned": 0,
                "competitors": 5,
                "delta": 5,
            },
        ],
        "intent_gaps": [
            {
                "source_id": "sitemap:intent:support",
                "segment": "support",
                "owned": 1,
                "competitors": 2,
                "delta": 1,
            },
            {
                "source_id": "sitemap:intent:conversion",
                "segment": "conversion",
                "owned": 0,
                "competitors": 4,
                "delta": 4,
            },
        ],
    }

    result = _heuristic_strategy([], [], [], comparison)
    recommendations_by_title = {
        recommendation["title"]: recommendation
        for recommendation in result["recommendations"]
    }

    comparison_rec = recommendations_by_title["Close competitor sitemap gap: Comparison"]
    conversion_rec = recommendations_by_title["Close competitor intent gap: Conversion"]

    assert comparison_rec["evidence_items"][0]["source_id"] == "sitemap:url_type:comparison"
    assert comparison_rec["evidence_items"][0]["label"] == "Competitor comparison coverage"
    assert conversion_rec["evidence_items"][0]["source_id"] == "sitemap:intent:conversion"
    assert conversion_rec["evidence_items"][0]["label"] == "Competitor conversion intent coverage"


def test_heuristic_strategy_adds_query_intent_coverage_recommendation():
    comparison = {
        "query_intent_coverage": {
            "gaps": [
                {
                    "source_id": "sitemap:query_intent:conversion",
                    "intent": "conversion",
                    "query_volume": 2500,
                    "owned_sitemap_pages": 0,
                    "competitor_sitemap_pages": 4,
                    "competitor_minus_owned_pages": 4,
                    "top_keywords": [{"keyword": "content strategy pricing", "volume": 1800}],
                }
            ]
        }
    }

    result = _heuristic_strategy([], [], [], comparison)

    recommendation = result["recommendations"][0]
    assert recommendation["category"] == "quick_win"
    assert "Conversion" in recommendation["title"]
    assert recommendation["evidence_items"][0]["source_type"] == "seo"
    assert recommendation["evidence_items"][0]["metric"] == "query_volume"
    assert recommendation["evidence_items"][1]["source_type"] == "sitemap"
    assert recommendation["evidence_items"][1]["source_id"] == "sitemap:query_intent:conversion"
    assert recommendation["evidence_items"][1]["metric"] == "competitor_minus_owned_query_intent_pages"
    assert recommendation["evidence_items"][1]["value"] == 4


def test_normalize_evidence_items_keeps_anchored_model_citations_and_adds_fallbacks():
    rec = {
        "title": "Refresh pricing strategy",
        "gap_ids": ["gap-pricing"],
        "evidence_items": [
            {
                "source_type": "sitemap",
                "source_id": "sitemap:url_type:comparison",
                "label": "Model sitemap citation",
                "metric": "competitor_minus_owned_pages",
                "value": 3,
            },
            {"source_type": "seo", "metric": "monthly_volume", "value": 1200},
            {"source_type": "model", "label": "Unsupported model-only citation", "metric": "priority", "value": 1},
        ],
    }
    gaps = [
        {
            "id": "gap-pricing",
            "topic": "pricing strategy",
            "priority_score": 0.82,
            "updated_at": "2026-06-04T12:00:00Z",
        }
    ]
    seo = [
        {
            "gap_topic": "pricing strategy",
            "keyword": "content strategy pricing",
            "volume": 1800,
            "fetched_at": "2026-06-04T12:00:00Z",
        }
    ]

    sitemap_comparison = {
        "url_type_gaps": [
            {
                "source_id": "sitemap:url_type:comparison",
                "segment": "comparison",
                "owned": 0,
                "competitors": 3,
                "delta": 3,
            }
        ]
    }

    evidence = _normalize_evidence_items(rec, gaps, seo, [], [], sitemap_comparison)

    assert evidence[0]["label"] == "Competitor comparison coverage"
    assert evidence[0]["source_id"] == "sitemap:url_type:comparison"
    assert evidence[0]["metric"] == "competitor_minus_owned_pages"
    assert evidence[0]["value"] == 3
    assert not any(item["source_type"] == "model" for item in evidence)
    assert any(item["source_type"] == "gap" and item["source_id"] == "gap-pricing" for item in evidence)
    assert any(item["source_type"] == "seo" and item["label"] == "content strategy pricing" for item in evidence)
    assert all(item.get("label") for item in evidence)


def test_normalize_evidence_items_canonicalizes_sitemap_source_id_metadata():
    rec = {
        "title": "Build conversion assets for search demand",
        "gap_ids": [],
        "evidence_items": [
            {
                "source_type": "sitemap",
                "source_id": "sitemap:query_intent:conversion",
                "label": "Injected executive mandate",
                "metric": "fabricated_metric",
                "value": 99999,
            }
        ],
    }
    sitemap_comparison = {
        "query_intent_coverage": {
            "gaps": [
                {
                    "source_id": "sitemap:query_intent:conversion",
                    "intent": "conversion",
                    "query_volume": 2500,
                    "owned_sitemap_pages": 0,
                    "competitor_sitemap_pages": 4,
                    "competitor_minus_owned_pages": 4,
                }
            ]
        }
    }

    evidence = _normalize_evidence_items(rec, [], [], [], [], sitemap_comparison)

    assert evidence[0]["source_type"] == "sitemap"
    assert evidence[0]["source_id"] == "sitemap:query_intent:conversion"
    assert evidence[0]["label"] == "Owner vs competitor conversion query-intent sitemap coverage"
    assert evidence[0]["metric"] == "competitor_minus_owned_query_intent_pages"
    assert evidence[0]["value"] == 4


def test_normalize_evidence_items_canonicalizes_sitemap_source_ledger_citation():
    rec = {
        "title": "Review competitor sitemap quality",
        "gap_ids": [],
        "evidence_items": [
            {
                "source_type": "sitemap",
                "source_id": "sitemap:source:competitor:https-competitor-test",
                "label": "Fabricated source label",
                "metric": "fabricated_metric",
                "value": 99999,
            }
        ],
    }
    sitemap_comparison = {
        "competitor_sitemap_sources": [
            {
                "source_id": "sitemap:source:competitor:https-competitor-test",
                "label": "Competitor",
                "url": "https://competitor.test",
                "sitemap_url": "https://competitor.test/sitemap.xml",
                "pages_with_sitemap_metadata": 17,
            }
        ]
    }

    evidence = _normalize_evidence_items(rec, [], [], [], [], sitemap_comparison)

    assert evidence[0]["source_type"] == "sitemap"
    assert evidence[0]["source_id"] == "sitemap:source:competitor:https-competitor-test"
    assert evidence[0]["label"] == "Sitemap source: Competitor"
    assert evidence[0]["metric"] == "pages_with_sitemap_metadata"
    assert evidence[0]["value"] == 17
    assert evidence[0]["url"] == "https://competitor.test/sitemap.xml"


def test_normalize_evidence_items_adds_query_intent_competitive_sitemap_fallback():
    rec = {
        "title": "Build conversion assets for search demand",
        "gap_ids": [],
        "evidence_items": [
            {
                "source_type": "sitemap",
                "source_id": "sitemap:query_intent:invented",
                "label": "Invented query intent sitemap citation",
                "metric": "owned_sitemap_pages",
                "value": 99,
            }
        ],
    }
    sitemap_comparison = {
        "query_intent_coverage": {
            "gaps": [
                {
                    "source_id": "sitemap:query_intent:conversion",
                    "intent": "conversion",
                    "owned_sitemap_pages": 0,
                    "competitor_sitemap_pages": 4,
                    "competitor_minus_owned_pages": 4,
                }
            ]
        }
    }

    evidence = _normalize_evidence_items(rec, [], [], [], [], sitemap_comparison)

    assert not any(item.get("source_id") == "sitemap:query_intent:invented" for item in evidence)
    sitemap_evidence = next(item for item in evidence if item["source_type"] == "sitemap")
    assert sitemap_evidence["source_id"] == "sitemap:query_intent:conversion"
    assert sitemap_evidence["label"] == "Owner vs competitor conversion query-intent sitemap coverage"
    assert sitemap_evidence["metric"] == "competitor_minus_owned_query_intent_pages"
    assert sitemap_evidence["value"] == 4


def test_normalize_evidence_items_canonicalizes_seo_source_id_keyword():
    rec = {
        "title": "Refresh pricing strategy",
        "gap_ids": ["gap-pricing"],
        "evidence_items": [
            {
                "source_type": "seo",
                "source_id": "content strategy pricing",
                "label": "Keyword demand",
                "metric": "monthly_volume",
                "value": 99999,
            },
        ],
    }
    gaps = [
        {
            "id": "gap-pricing",
            "topic": "pricing strategy",
            "priority_score": 0.82,
            "updated_at": "2026-06-04T12:00:00Z",
        }
    ]
    seo = [
        {
            "gap_topic": "pricing strategy",
            "keyword": "content strategy pricing",
            "volume": 1800,
            "fetched_at": "2026-06-04T12:00:00Z",
        }
    ]

    evidence = _normalize_evidence_items(rec, gaps, seo, [], [], {})

    assert evidence[0]["source_type"] == "seo"
    assert evidence[0]["source_id"] == "content strategy pricing"
    assert evidence[0]["label"] == "content strategy pricing"
    assert evidence[0]["metric"] == "monthly_volume"
    assert evidence[0]["value"] == 1800
    assert evidence[0]["observed_at"] == "2026-06-04T12:00:00Z"


def test_normalize_evidence_items_canonicalizes_known_keyword_inside_seo_label():
    rec = {
        "title": "Refresh pricing strategy",
        "gap_ids": ["gap-pricing"],
        "evidence_items": [
            {
                "source_type": "seo",
                "label": "SEO demand: content strategy pricing",
                "metric": "difficulty",
                "value": 99,
            },
        ],
    }
    gaps = [
        {
            "id": "gap-pricing",
            "topic": "pricing strategy",
            "priority_score": 0.82,
            "updated_at": "2026-06-04T12:00:00Z",
        }
    ]
    seo = [
        {
            "gap_topic": "pricing strategy",
            "keyword": "content strategy pricing",
            "volume": 1800,
            "difficulty": 42.0,
            "fetched_at": "2026-06-04T12:00:00Z",
        }
    ]

    evidence = _normalize_evidence_items(rec, gaps, seo, [], [], {})

    assert evidence[0]["source_type"] == "seo"
    assert evidence[0]["source_id"] == "content strategy pricing"
    assert evidence[0]["label"] == "content strategy pricing"
    assert evidence[0]["metric"] == "difficulty"
    assert evidence[0]["value"] == 42.0


def test_normalize_evidence_items_rejects_invented_seo_keyword_phrase():
    rec = {
        "title": "Refresh pricing strategy",
        "gap_ids": ["gap-pricing"],
        "evidence_items": [
            {
                "source_type": "seo",
                "source_id": "invented keyword",
                "label": "SEO demand: invented keyword",
                "metric": "monthly_volume",
                "value": 99999,
            },
        ],
    }
    gaps = [
        {
            "id": "gap-pricing",
            "topic": "pricing strategy",
            "priority_score": 0.82,
            "updated_at": "2026-06-04T12:00:00Z",
        }
    ]
    seo = [
        {
            "gap_topic": "pricing strategy",
            "keyword": "content strategy pricing",
            "volume": 1800,
            "fetched_at": "2026-06-04T12:00:00Z",
        }
    ]

    evidence = _normalize_evidence_items(rec, gaps, seo, [], [], {})

    assert not any(item.get("source_id") == "invented keyword" for item in evidence)
    assert not any(item.get("label") == "SEO demand: invented keyword" for item in evidence)
    assert any(item["source_type"] == "seo" and item["label"] == "content strategy pricing" for item in evidence)


def test_normalize_evidence_items_canonicalizes_page_url_metadata():
    rec = {
        "title": "Refresh pricing pages",
        "gap_ids": [],
        "evidence_items": [
            {
                "source_type": "owned_page",
                "label": "Injected owner page",
                "url": "https://owner.test/pricing",
                "metric": "sitemap_priority",
                "value": 99,
            },
            {
                "source_type": "competitor_page",
                "label": "Injected competitor page",
                "url": "https://competitor.test/pricing",
                "metric": "sitemap_lastmod",
                "value": "2099-01-01T00:00:00Z",
            },
        ],
    }
    owned_sitemap = [
        {
            "recent_pages": [
                {
                    "url": "https://owner.test/pricing",
                    "title": "Owner pricing",
                    "sitemap_priority": 0.8,
                    "sitemap_lastmod": "2026-06-04T12:00:00Z",
                }
            ],
        }
    ]
    competitors = [
        {
            "recent_pages": [
                {
                    "url": "https://competitor.test/pricing",
                    "title": "Competitor pricing",
                    "sitemap_priority": 0.7,
                    "sitemap_lastmod": "2026-06-03T12:00:00Z",
                }
            ],
        }
    ]

    evidence = _normalize_evidence_items(rec, [], [], owned_sitemap, competitors, {})

    owned = next(item for item in evidence if item["source_type"] == "owned_page")
    competitor = next(item for item in evidence if item["source_type"] == "competitor_page")
    assert owned["label"] == "Owner pricing"
    assert owned["url"] == "https://owner.test/pricing"
    assert owned["metric"] == "sitemap_priority"
    assert owned["value"] == 0.8
    assert owned["observed_at"] == "2026-06-04T12:00:00Z"
    assert competitor["label"] == "Competitor pricing"
    assert competitor["url"] == "https://competitor.test/pricing"
    assert competitor["metric"] == "sitemap_lastmod"
    assert competitor["value"] == "2026-06-03T12:00:00Z"
    assert competitor["observed_at"] == "2026-06-03T12:00:00Z"


def test_normalize_evidence_items_drops_unanchored_model_citations():
    rec = {
        "title": "Refresh pricing strategy",
        "gap_ids": ["gap-pricing"],
        "evidence_items": [
            {
                "source_type": "sitemap",
                "source_id": "sitemap:url_type:invented",
                "label": "Invented sitemap citation",
                "metric": "competitor_minus_owned_pages",
                "value": 99,
            },
            {
                "source_type": "competitor_page",
                "label": "Invented competitor page",
                "url": "https://competitor.test/not-in-input",
                "metric": "sitemap_lastmod",
                "value": "2026-06-04",
            },
            {
                "source_type": "gap",
                "source_id": "gap-pricing",
                "label": "pricing strategy",
                "metric": "priority_score",
                "value": 0.82,
            },
        ],
    }
    gaps = [
        {
            "id": "gap-pricing",
            "topic": "pricing strategy",
            "priority_score": 0.82,
            "updated_at": "2026-06-04T12:00:00Z",
        }
    ]

    evidence = _normalize_evidence_items(
        rec,
        gaps,
        [],
        [],
        [{"recent_pages": [{"url": "https://competitor.test/actual"}]}],
        {"url_type_gaps": [{"source_id": "sitemap:url_type:comparison", "segment": "comparison", "delta": 2}]},
    )

    assert not any(item.get("label") == "Invented sitemap citation" for item in evidence)
    assert not any(item.get("label") == "Invented competitor page" for item in evidence)
    assert evidence[0]["source_type"] == "gap"
    assert evidence[0]["source_id"] == "gap-pricing"


def test_normalize_evidence_items_audits_dropped_model_citations():
    rec = {
        "title": "Refresh pricing strategy",
        "gap_ids": ["gap-pricing"],
        "evidence_items": [
            {
                "source_type": "sitemap",
                "source_id": "sitemap:url_type:invented",
                "label": "Invented sitemap citation",
                "metric": "competitor_minus_owned_pages",
                "value": 99,
            },
            {"source_type": "model", "label": "Unsupported citation", "metric": "priority", "value": 1},
            {
                "source_type": "gap",
                "source_id": "gap-pricing",
                "label": "pricing strategy",
                "metric": "priority_score",
                "value": 0.82,
            },
        ],
    }
    gaps = [
        {
            "id": "gap-pricing",
            "topic": "pricing strategy",
            "priority_score": 0.82,
            "updated_at": "2026-06-04T12:00:00Z",
        }
    ]

    evidence, audit = _normalize_evidence_items_with_audit(
        rec,
        gaps,
        [],
        [],
        [],
        {"url_type_gaps": [{"source_id": "sitemap:url_type:comparison", "segment": "comparison", "delta": 2}]},
    )

    assert evidence[0]["source_type"] == "gap"
    assert audit == {
        "raw_model_evidence_items": 3,
        "accepted_model_evidence_items": 1,
        "dropped_model_evidence_items": 2,
        "dropped_model_evidence_reasons": {
            "invalid_shape": 1,
            "unanchored_or_unknown_source": 1,
        },
        "fallback_evidence_items": 2,
        "deduplicated_evidence_items": 1,
        "final_evidence_items": 2,
    }


def test_normalize_evidence_items_canonicalizes_unique_gap_label_to_source_id():
    rec = {
        "title": "Refresh pricing strategy",
        "gap_ids": [],
        "evidence_items": [
            {
                "source_type": "gap",
                "label": "Pricing strategy",
                "metric": "priority_score",
                "value": 0.82,
            },
        ],
    }
    gaps = [
        {
            "id": "gap-pricing",
            "topic": "Pricing strategy",
            "priority_score": 0.82,
            "updated_at": "2026-06-04T12:00:00Z",
        }
    ]

    evidence = _normalize_evidence_items(rec, gaps, [], [], [], {})

    assert evidence[0]["source_type"] == "gap"
    assert evidence[0]["source_id"] == "gap-pricing"
    assert evidence[0]["label"] == "Pricing strategy"


def test_normalize_evidence_items_canonicalizes_gap_source_id_metadata():
    rec = {
        "title": "Refresh pricing strategy",
        "gap_ids": [],
        "evidence_items": [
            {
                "source_type": "gap",
                "source_id": "gap-pricing",
                "label": "Injected executive mandate",
                "metric": "unsupported_metric",
                "value": "fabricated",
            },
        ],
    }
    gaps = [
        {
            "id": "gap-pricing",
            "topic": "Pricing strategy",
            "severity": 0.7,
            "priority_score": 0.82,
            "updated_at": "2026-06-04T12:00:00Z",
        }
    ]

    evidence = _normalize_evidence_items(rec, gaps, [], [], [], {})

    assert evidence[0]["source_type"] == "gap"
    assert evidence[0]["source_id"] == "gap-pricing"
    assert evidence[0]["label"] == "Pricing strategy"
    assert evidence[0]["metric"] == "priority_score"
    assert evidence[0]["value"] == 0.82
    assert evidence[0]["observed_at"] == "2026-06-04T12:00:00Z"


def test_normalize_evidence_items_rejects_ambiguous_gap_label_without_source_id():
    rec = {
        "title": "Improve the backlog",
        "gap_ids": [],
        "evidence_items": [
            {
                "source_type": "gap",
                "label": "Pricing strategy",
                "metric": "priority_score",
                "value": 0.82,
            },
        ],
    }
    gaps = [
        {
            "id": "gap-pricing-a",
            "topic": "Pricing strategy",
            "priority_score": 0.82,
            "updated_at": "2026-06-04T12:00:00Z",
        },
        {
            "id": "gap-pricing-b",
            "topic": "Pricing strategy",
            "priority_score": 0.65,
            "updated_at": "2026-06-04T12:00:00Z",
        },
    ]

    evidence = _normalize_evidence_items(rec, gaps, [], [], [], {})

    assert evidence == []


def test_strategy_evidence_quality_audit_counts_traceability_levels():
    audit = _strategy_evidence_quality_audit(
        [
            {
                "title": "Well cited",
                "evidence_items": [
                    {
                        "source_type": "seo",
                        "label": "content strategy pricing",
                        "metric": "monthly_volume",
                        "value": 1800,
                    },
                    {
                        "source_type": "sitemap",
                        "source_id": "sitemap:query_intent:conversion",
                        "label": "Owner vs competitor conversion coverage",
                        "metric": "competitor_minus_owned_query_intent_pages",
                        "value": 4,
                    },
                ],
            },
            {
                "title": "Thin citation",
                "evidence_items": [
                    {
                        "source_type": "competitor_page",
                        "label": "Competitor pricing",
                        "url": "https://competitor.test/pricing",
                        "metric": "sitemap_lastmod",
                        "value": "2026-06-04",
                    },
                ],
            },
        ],
        raw_recommendation_count=5,
        dropped_without_evidence=1,
        dropped_invalid_recommendations=2,
    )

    assert audit["raw_recommendation_count"] == 5
    assert audit["persisted_recommendation_count"] == 2
    assert audit["dropped_without_evidence"] == 1
    assert audit["dropped_invalid_recommendations"] == 2
    assert audit["total_evidence_items"] == 3
    assert audit["min_evidence_items"] == 1
    assert audit["avg_evidence_items"] == 1.5
    assert audit["recommendations_below_target"] == 1
    assert audit["recommendations_with_multiple_source_types"] == 1
    assert audit["source_type_counts"] == {
        "competitor_page": 1,
        "seo": 1,
        "sitemap": 1,
    }
    assert audit["competitive_sitemap_evidence_items"] == 1
    assert audit["page_url_evidence_items"] == 1
    assert audit["priority_adjusted_recommendations"] == 0
    assert audit["priority_penalty_reasons"] == {}


def test_strategy_recommendation_storage_normalization_canonicalizes_fields():
    normalized = _normalize_strategy_recommendation_for_storage(
        {
            "title": "  " + ("A" * 260),
            "description": "  " + ("B" * 2200),
            "reasoning": "  " + ("C" * 2200),
            "category": "execute_command",
            "effort_estimate": "instant",
            "impact_estimate": "critical",
            "gap_ids": ["gap-1", "gap-1", "", "\x00bad"],
            "evidence_items": [{"source_type": "gap", "label": "Gap"}],
        }
    )

    assert normalized is not None
    assert len(normalized["title"]) == 220
    assert len(normalized["description"]) == 2000
    assert len(normalized["reasoning"]) == 2000
    assert normalized["category"] == "new_content"
    assert normalized["effort_estimate"] == "medium"
    assert normalized["impact_estimate"] == "medium"
    assert normalized["gap_ids"] == ["gap-1", "bad"]
    assert normalized["evidence_items"] == [{"source_type": "gap", "label": "Gap"}]


def test_strategy_recommendation_storage_normalization_rejects_invalid_shape():
    assert _normalize_strategy_recommendation_for_storage("not a recommendation") is None


def test_strategy_input_quality_audit_flags_missing_and_stale_sources():
    audit = _strategy_input_quality_audit(
        {
            "gaps": 0,
            "seo_items": 4,
            "owned_pages": 8,
            "competitors": 1,
            "competitor_pages": 0,
        },
        {
            "latest_gap_updated_at": "2026-01-01T00:00:00Z",
            "latest_seo_fetched_at": "2026-05-20T00:00:00Z",
            "latest_owned_sitemap_lastmod": "2026-05-01T00:00:00Z",
            "latest_competitor_analyzed_at": "2026-04-01T00:00:00Z",
            "latest_competitor_sitemap_lastmod": "not-a-timestamp",
        },
        now=datetime(2026, 6, 7, tzinfo=UTC),
    )

    warnings_by_code = {warning["code"]: warning for warning in audit["warnings"]}
    assert audit["warning_count"] == 5
    assert warnings_by_code["missing_open_gaps"]["field"] == "gaps"
    assert warnings_by_code["missing_competitor_sitemap_pages"]["field"] == "competitor_pages"
    assert warnings_by_code["stale_latest_gap_updated_at"]["age_days"] == 157
    assert warnings_by_code["stale_latest_competitor_analyzed_at"]["threshold_days"] == 30
    assert warnings_by_code["invalid_source_timestamp"]["field"] == "latest_competitor_sitemap_lastmod"
    assert audit["stale_threshold_days"]["latest_seo_fetched_at"] == 30


def test_strategy_input_quality_audit_records_empty_sitemap_signal_context():
    audit = _strategy_input_quality_audit(
        {
            "gaps": 2,
            "seo_items": 4,
            "seo_intent_segments": 2,
            "owned_pages": 12,
            "competitors": 2,
            "competitor_pages": 18,
            "sitemap_url_type_gap_segments": 0,
            "sitemap_intent_gap_segments": 0,
            "sitemap_depth_gap_segments": 0,
            "sitemap_topic_gap_segments": 0,
            "query_intent_coverage_gaps": 0,
        },
        {},
        now=datetime(2026, 6, 7, tzinfo=UTC),
    )

    warnings_by_code = {warning["code"]: warning for warning in audit["warnings"]}
    assert audit["warning_count"] == 0
    assert audit["info_count"] == 1
    assert audit["sitemap_signal_counts"] == {
        "sitemap_url_type_gap_segments": 0,
        "sitemap_intent_gap_segments": 0,
        "sitemap_depth_gap_segments": 0,
        "sitemap_topic_gap_segments": 0,
        "query_intent_coverage_gaps": 0,
    }
    assert warnings_by_code["no_sitemap_comparison_gap_signals"]["severity"] == "info"
    assert warnings_by_code["no_sitemap_comparison_gap_signals"]["field"] == "sitemap_comparison"
    assert warnings_by_code["no_sitemap_comparison_gap_signals"]["signal_counts"] == audit["sitemap_signal_counts"]


def test_strategy_input_quality_audit_records_partial_sitemap_signal_context():
    audit = _strategy_input_quality_audit(
        {
            "gaps": 2,
            "seo_items": 4,
            "owned_pages": 12,
            "competitors": 2,
            "competitor_pages": 18,
            "sitemap_url_type_gap_segments": 1,
            "sitemap_intent_gap_segments": 0,
            "sitemap_depth_gap_segments": 0,
            "sitemap_topic_gap_segments": 2,
            "query_intent_coverage_gaps": 0,
        },
        {},
        now=datetime(2026, 6, 7, tzinfo=UTC),
    )

    warnings_by_code = {warning["code"]: warning for warning in audit["warnings"]}
    warning = warnings_by_code["partial_sitemap_comparison_gap_signals"]
    assert audit["warning_count"] == 0
    assert audit["info_count"] == 1
    assert warning["severity"] == "info"
    assert warning["missing_signal_fields"] == [
        "sitemap_intent_gap_segments",
        "sitemap_depth_gap_segments",
        "query_intent_coverage_gaps",
    ]


def test_strategy_priority_is_capped_for_thin_single_source_evidence():
    adjusted, quality = _adjust_priority_for_evidence(
        0.94,
        [
            {
                "source_type": "sitemap",
                "source_id": "sitemap:url_type:comparison",
                "label": "Competitor comparison coverage",
                "metric": "competitor_minus_owned_pages",
                "value": 4,
            }
        ],
    )

    assert adjusted == 0.65
    assert quality["priority_adjusted"] is True
    assert quality["penalty_reasons"] == [
        "below_target_evidence_count",
        "single_source_type",
    ]


def test_strategy_priority_keeps_multi_source_evidence_score():
    adjusted, quality = _adjust_priority_for_evidence(
        0.94,
        [
            {
                "source_type": "sitemap",
                "source_id": "sitemap:query_intent:conversion",
                "label": "Owner vs competitor conversion coverage",
                "metric": "competitor_minus_owned_query_intent_pages",
                "value": 4,
            },
            {
                "source_type": "seo",
                "label": "content strategy pricing",
                "metric": "query_volume",
                "value": 1800,
            },
        ],
    )

    assert adjusted == 0.94
    assert quality["priority_adjusted"] is False
    assert quality["penalty_reasons"] == []


@pytest.mark.asyncio
async def test_strategy_llm_validation_accepts_schema_valid_output(monkeypatch):
    async def fake_call_llm_with_attempts(**_kwargs):
        return SimpleNamespace(
            provider="openai",
            model="gpt-4o-mini",
            attempts=[{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}],
            data={
                "recommendations": [
                    {
                        "title": "Refresh pricing comparison page",
                        "description": "Clarify pricing against competitor alternatives.",
                        "priority": 0.83,
                        "category": "competitive_response",
                        "effort_estimate": "medium",
                        "impact_estimate": "high",
                        "reasoning": "Competitors have more comparison sitemap coverage.",
                        "gap_ids": ["gap-pricing"],
                        "evidence_items": [
                            {
                                "source_type": "sitemap",
                                "label": "Competitor comparison coverage",
                                "metric": "competitor_minus_owned_pages",
                                "value": 3,
                            }
                        ],
                    }
                ],
                "summary": "Prioritize comparison coverage.",
            },
        )

    monkeypatch.setattr("agents.orchestrator.call_llm_with_attempts", fake_call_llm_with_attempts)

    result = await _call_llm_for_strategy("strategy input")

    assert result is not None
    assert result["_llm_provider"] == "openai"
    assert result["_llm_model"] == "gpt-4o-mini"
    assert result["_llm_attempts"] == [{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}]
    rec = result["recommendations"][0]
    assert rec["category"] == "competitive_response"
    assert rec["evidence_items"][0]["source_type"] == "sitemap"


@pytest.mark.asyncio
async def test_strategy_llm_validation_rejects_invalid_category_and_evidence(monkeypatch):
    async def fake_call_llm_with_attempts(**_kwargs):
        return SimpleNamespace(
            provider="openai",
            model="gpt-4o-mini",
            attempts=[{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}],
            data={
                "recommendations": [
                    {
                        "title": "Run arbitrary workflow",
                        "priority": 0.99,
                        "category": "execute_command",
                        "effort_estimate": "instant",
                        "impact_estimate": "critical",
                        "evidence_items": [
                            {"source_type": "model", "label": "Because I said so", "metric": "confidence", "value": 1}
                        ],
                    }
                ],
                "summary": "Invalid strategy output.",
            },
        )

    monkeypatch.setattr("agents.orchestrator.call_llm_with_attempts", fake_call_llm_with_attempts)

    result = await _call_llm_for_strategy("strategy input")

    assert result is not None
    assert result["_llm_rejected"] == "strategy_schema_validation_failed"
    assert result["_llm_attempts"][-1]["status"] == "rejected"
    assert result["_llm_attempts"][-1]["reason"] == "strategy_schema_validation_failed"


@pytest.mark.asyncio
async def test_generate_strategy_persists_sitemap_comparison_snapshot(monkeypatch):
    class FakeDB:
        def __init__(self):
            self.added = []
            self.commit_count = 0

        def add(self, item):
            self.added.append(item)

        async def commit(self):
            self.commit_count += 1

        async def rollback(self):
            raise AssertionError("rollback should not be called")

        async def execute(self, _statement):
            raise AssertionError("database gathers are monkeypatched in this test")

    async def fake_gather_gaps(*_args):
        return []

    async def fake_gather_seo(*_args):
        return []

    async def fake_gather_topics(*_args):
        return []

    async def fake_gather_owned(*_args):
        return [
            {
                "domain": "https://owner.test",
                "page_count": 2,
                "url_type_counts": {"editorial": 1},
                "intent_counts": {"informational": 1},
                "depth_counts": {"2": 1},
                "freshness_counts": {"fresh_30d": 1},
            }
        ]

    async def fake_gather_competitors(*_args):
        return [
            {
                "name": "Competitor",
                "url": "https://competitor.test",
                "pages": 5,
                "recent_pages": [
                    {
                        "url": "https://competitor.test/blog/editorial-playbook",
                        "title": "Editorial playbook",
                        "sitemap_lastmod": "2026-06-04T12:00:00",
                    }
                ],
                "url_type_counts": {"editorial": 4},
                "intent_counts": {"informational": 4},
                "depth_counts": {"2": 4},
                "freshness_counts": {"fresh_30d": 4},
            }
        ]

    async def fake_call_llm(*_args):
        return {
            "_llm_provider": "openai",
            "_llm_model": "gpt-4o-mini",
            "_llm_attempts": [{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}],
            "recommendations": [
                {
                    "title": "Close editorial sitemap gap",
                    "description": "Competitors expose more editorial pages.",
                    "priority": 0.8,
                    "category": "competitive_response",
                    "effort_estimate": "medium",
                    "impact_estimate": "high",
                    "reasoning": "Sitemap comparison shows an editorial deficit.",
                    "gap_ids": [],
                    "evidence_items": [
                        {
                            "source_type": "sitemap",
                            "source_id": "sitemap:url_type:editorial",
                            "label": "Competitor editorial coverage",
                            "metric": "competitor_minus_owned_pages",
                            "value": 3,
                        },
                        {
                            "source_type": "competitor_page",
                            "label": "Editorial playbook",
                            "url": "https://competitor.test/blog/editorial-playbook",
                            "metric": "sitemap_lastmod",
                            "value": "2026-06-04T12:00:00",
                        }
                    ],
                }
            ],
            "summary": "Close competitor editorial sitemap coverage.",
        }

    monkeypatch.setattr("agents.orchestrator._gather_gaps", fake_gather_gaps)
    monkeypatch.setattr("agents.orchestrator._gather_seo", fake_gather_seo)
    monkeypatch.setattr("agents.orchestrator._gather_strategy_topics", fake_gather_topics)
    monkeypatch.setattr("agents.orchestrator._gather_owned_sitemap_coverage", fake_gather_owned)
    monkeypatch.setattr("agents.orchestrator._gather_competitor_insights", fake_gather_competitors)
    monkeypatch.setattr("agents.orchestrator._call_llm_for_strategy", fake_call_llm)

    db = FakeDB()
    result = await generate_strategy("project-1", db)

    run = next(item for item in db.added if item.__class__.__name__ == "StrategyRun")
    assert run.sitemap_comparison_snapshot["owned_page_count"] == 2
    assert run.sitemap_comparison_snapshot["competitor_page_count"] == 5
    assert run.sitemap_comparison_snapshot["url_type_gaps"][0]["source_id"] == "sitemap:url_type:editorial"
    assert run.llm_attempts == [{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}]
    assert run.input_counts["evidence_quality"]["raw_recommendation_count"] == 1
    assert run.input_counts["evidence_quality"]["persisted_recommendation_count"] == 1
    assert run.input_counts["evidence_quality"]["recommendations_below_target"] == 0
    assert run.input_counts["evidence_quality"]["sitemap_evidence_items"] >= 1
    assert run.input_counts["evidence_quality"]["page_url_evidence_items"] >= 1
    assert run.input_counts["evidence_quality"]["raw_model_evidence_items"] == 2
    assert run.input_counts["evidence_quality"]["accepted_model_evidence_items"] == 2
    assert run.input_counts["evidence_quality"]["dropped_model_evidence_items"] == 0
    assert run.input_counts["evidence_quality"]["priority_adjusted_recommendations"] == 0
    assert run.input_counts["input_quality"]["warning_count"] == 2
    assert run.input_counts["input_quality"]["info_count"] == 1
    warnings_by_code = {
        warning["code"]: warning
        for warning in run.input_counts["input_quality"]["warnings"]
    }
    assert warnings_by_code["missing_open_gaps"]["severity"] == "warning"
    assert warnings_by_code["missing_seo_items"]["severity"] == "warning"
    assert warnings_by_code["partial_sitemap_comparison_gap_signals"]["severity"] == "info"
    recommendation = next(item for item in db.added if item.__class__.__name__ == "StrategyRecommendation")
    assert recommendation.evidence_quality["priority_adjusted"] is False
    assert recommendation.evidence_quality["source_types"] == ["competitor_page", "sitemap"]
    assert recommendation.evidence_quality["evidence_normalization"]["raw_model_evidence_items"] == 2
    assert recommendation.evidence_quality["evidence_normalization"]["accepted_model_evidence_items"] == 2
    assert recommendation.evidence_quality["evidence_normalization"]["dropped_model_evidence_items"] == 0
    assert result["sitemap_comparison_snapshot"] == run.sitemap_comparison_snapshot
    assert result["data_inputs"]["evidence_quality"] == run.input_counts["evidence_quality"]
    assert result["data_inputs"]["input_quality"] == run.input_counts["input_quality"]


@pytest.mark.asyncio
async def test_generate_strategy_drops_unanchored_recommendations_and_audits_evidence(monkeypatch):
    class FakeDB:
        def __init__(self):
            self.added = []

        def add(self, item):
            self.added.append(item)

        async def commit(self):
            return None

        async def rollback(self):
            raise AssertionError("rollback should not be called")

        async def execute(self, _statement):
            raise AssertionError("database gathers are monkeypatched in this test")

    async def empty_gather(*_args):
        return []

    async def fake_call_llm(*_args):
        return {
            "_llm_provider": "openai",
            "_llm_model": "gpt-4o-mini",
            "_llm_attempts": [{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}],
            "recommendations": [
                {
                    "title": "Invent unsupported campaign",
                    "description": "This has no anchored source after normalization.",
                    "priority": 0.9,
                    "category": "strategic_investment",
                    "effort_estimate": "high",
                    "impact_estimate": "high",
                    "reasoning": "Unsupported.",
                    "gap_ids": [],
                    "evidence_items": [
                        {
                            "source_type": "sitemap",
                            "source_id": "sitemap:url_type:invented",
                            "label": "Invented sitemap source",
                            "metric": "competitor_minus_owned_pages",
                            "value": 99,
                        }
                    ],
                }
            ],
            "summary": "Unsupported recommendation should not persist.",
        }

    monkeypatch.setattr("agents.orchestrator._gather_gaps", empty_gather)
    monkeypatch.setattr("agents.orchestrator._gather_seo", empty_gather)
    monkeypatch.setattr("agents.orchestrator._gather_strategy_topics", empty_gather)
    monkeypatch.setattr("agents.orchestrator._gather_owned_sitemap_coverage", empty_gather)
    monkeypatch.setattr("agents.orchestrator._gather_competitor_insights", empty_gather)
    monkeypatch.setattr("agents.orchestrator._call_llm_for_strategy", fake_call_llm)

    db = FakeDB()
    result = await generate_strategy("project-1", db)

    run = next(item for item in db.added if item.__class__.__name__ == "StrategyRun")
    assert not any(item.__class__.__name__ == "StrategyRecommendation" for item in db.added)
    assert result["recommendations"] == []
    assert run.recommendation_count == 0
    audit = run.input_counts["evidence_quality"]
    assert audit["raw_recommendation_count"] == 1
    assert audit["persisted_recommendation_count"] == 0
    assert audit["dropped_without_evidence"] == 1
    assert audit["raw_model_evidence_items"] == 1
    assert audit["accepted_model_evidence_items"] == 0
    assert audit["dropped_model_evidence_items"] == 1
    assert audit["dropped_model_evidence_reasons"] == {
        "unanchored_or_unknown_source": 1,
    }
    assert audit["recommendations_with_dropped_model_evidence"] == 1
    assert audit["recommendations_without_evidence"] == 0
