import importlib.util
import sys
from argparse import Namespace
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "smoke-test-sitemap-analysis.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("sitemap_analysis_smoke", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_sitemap_smoke_auth_headers_fall_back_to_shared_api_token(monkeypatch):
    module = _load_script()
    monkeypatch.setenv("CSIP_API_TOKEN", "shared-token")
    args = Namespace(api_key=None, bearer_token=None)

    assert module.auth_headers(args) == {"X-API-Key": "shared-token"}


def test_sitemap_smoke_choose_domain_uses_requested_id():
    module = _load_script()
    domains = [{"id": "domain-1"}, {"id": "domain-2"}]

    assert module.choose_domain(domains, "domain-2") == {"id": "domain-2"}


def test_sitemap_smoke_choose_competitor_uses_first_when_not_requested():
    module = _load_script()
    competitors = [{}, {"id": "comp-1", "url": "https://competitor.test"}]

    assert module.choose_competitor(competitors) == {
        "id": "comp-1",
        "url": "https://competitor.test",
    }


def test_sitemap_smoke_identifies_owned_sitemap_document():
    module = _load_script()
    document = {
        "domain_id": "domain-1",
        "source_type": "crawl",
        "sitemap_url": "https://example.test/sitemap.xml",
    }

    assert module.is_owned_sitemap_document(document, domain_id="domain-1") is True
    assert module.is_owned_sitemap_document(document, domain_id="domain-2") is False


def test_sitemap_smoke_validate_owned_documents_accepts_sitemap_provenance():
    module = _load_script()
    documents = [
        {
            "domain_id": "domain-1",
            "source_type": "crawl",
            "sitemap_url": "https://example.test/sitemap.xml",
            "chunk_count": 3,
            "created_by_user_id": "user-editor",
            "rag_added_at": "2026-06-04T12:00:00Z",
            "sitemap_lastmod": "2026-06-03T00:00:00",
        }
    ]

    assert module.validate_owned_sitemap_documents(
        documents,
        domain_id="domain-1",
        min_pages=1,
        min_sitemap_url_pages=1,
        min_chunked_pages=1,
        min_lastmod_pages=1,
    ) == []


def test_sitemap_smoke_validate_owned_documents_rejects_missing_sitemap_url():
    module = _load_script()
    documents = [
        {
            "domain_id": "domain-1",
            "source_type": "crawl",
            "sitemap_url": None,
            "chunk_count": 3,
            "created_by_user_id": "user-editor",
            "rag_added_at": "2026-06-04T12:00:00Z",
            "sitemap_lastmod": "2026-06-03T00:00:00",
        }
    ]

    assert module.validate_owned_sitemap_documents(
        documents,
        domain_id="domain-1",
        min_pages=1,
        min_sitemap_url_pages=1,
        min_chunked_pages=1,
        min_lastmod_pages=1,
    ) == ["expected at least 1 owned sitemap documents with sitemap_url, got 0"]


def test_sitemap_smoke_validate_owned_documents_rejects_missing_user_provenance():
    module = _load_script()
    documents = [
        {
            "domain_id": "domain-1",
            "source_type": "crawl",
            "sitemap_url": "https://example.test/sitemap.xml",
            "chunk_count": 3,
            "created_by_user_id": None,
            "rag_added_at": "2026-06-04T12:00:00Z",
            "sitemap_lastmod": "2026-06-03T00:00:00",
        }
    ]

    assert module.validate_owned_sitemap_documents(
        documents,
        domain_id="domain-1",
        min_pages=1,
        min_sitemap_url_pages=1,
        min_chunked_pages=1,
        min_lastmod_pages=1,
    ) == ["one or more owned sitemap documents are missing created_by_user_id provenance"]


def test_sitemap_smoke_validate_owned_documents_rejects_missing_rag_added_at():
    module = _load_script()
    documents = [
        {
            "domain_id": "domain-1",
            "source_type": "crawl",
            "sitemap_url": "https://example.test/sitemap.xml",
            "chunk_count": 3,
            "created_by_user_id": "user-editor",
            "rag_added_at": None,
            "sitemap_lastmod": "2026-06-03T00:00:00",
        },
        {
            "domain_id": "domain-1",
            "source_type": "crawl",
            "sitemap_url": "https://example.test/sitemap.xml",
            "chunk_count": 3,
            "created_by_user_id": "user-editor",
            "rag_added_at": "not-a-date",
            "sitemap_lastmod": "2026-06-03T00:00:00",
        },
    ]

    assert module.validate_owned_sitemap_documents(
        documents,
        domain_id="domain-1",
        min_pages=1,
        min_sitemap_url_pages=1,
        min_chunked_pages=1,
        min_lastmod_pages=1,
    ) == ["one or more owned sitemap documents are missing valid rag_added_at timestamps"]


def test_sitemap_smoke_validate_owned_documents_rejects_missing_lastmod():
    module = _load_script()
    documents = [
        {
            "domain_id": "domain-1",
            "source_type": "crawl",
            "sitemap_url": "https://example.test/sitemap.xml",
            "chunk_count": 3,
            "created_by_user_id": "user-editor",
            "rag_added_at": "2026-06-04T12:00:00Z",
            "sitemap_lastmod": None,
        },
        {
            "domain_id": "domain-1",
            "source_type": "crawl",
            "sitemap_url": "https://example.test/sitemap.xml",
            "chunk_count": 3,
            "created_by_user_id": "user-editor",
            "rag_added_at": "2026-06-04T12:00:00Z",
            "sitemap_lastmod": "not-a-date",
        },
    ]

    assert module.validate_owned_sitemap_documents(
        documents,
        domain_id="domain-1",
        min_pages=1,
        min_sitemap_url_pages=1,
        min_chunked_pages=1,
        min_lastmod_pages=1,
    ) == ["expected at least 1 owned sitemap documents with sitemap_lastmod, got 0"]


def test_sitemap_smoke_latest_iso_timestamp_ignores_invalid_values():
    module = _load_script()

    assert module._latest_iso_timestamp([
        None,
        "not-a-date",
        "2026-06-04T12:00:00Z",
        "2026-06-05T08:00:00+00:00",
    ]) == "2026-06-05T08:00:00+00:00"


def test_sitemap_smoke_require_response_id_returns_trimmed_id():
    module = _load_script()

    assert module.require_response_id({"task_id": " task-1 "}, "task_id", "owner crawl") == "task-1"


def test_sitemap_smoke_require_response_id_rejects_missing_id():
    module = _load_script()

    with pytest.raises(RuntimeError, match="owner crawl response did not include crawl_run_id"):
        module.require_response_id({"task_id": "task-1"}, "crawl_run_id", "owner crawl")


def test_sitemap_smoke_require_response_id_rejects_blank_id():
    module = _load_script()

    with pytest.raises(RuntimeError, match="competitor analysis response did not include task_id"):
        module.require_response_id({"task_id": "  "}, "task_id", "competitor analysis")


def test_sitemap_smoke_find_competitor_summary():
    module = _load_script()
    summary = {"competitors": [{"competitor_id": "comp-1"}, {"competitor_id": "comp-2"}]}

    assert module.find_competitor_summary(summary, "comp-2") == {"competitor_id": "comp-2"}


def test_sitemap_smoke_validate_competitor_summary_accepts_sitemap_lastmod():
    module = _load_script()
    summary = {
        "competitor_id": "comp-1",
        "sitemap_url": "https://competitor.test/sitemap.xml",
        "pages_indexed": 5,
        "sitemap_summary": {
            "pages_with_sitemap_metadata": 5,
            "pages_with_sitemap_url": 5,
            "pages_with_sitemap_lastmod": 2,
            "latest_sitemap_lastmod": "2026-06-05T00:00:00",
            "sitemap_urls": ["https://competitor.test/sitemap.xml"],
        },
    }

    assert module.validate_competitor_sitemap_summary(
        summary,
        competitor_id="comp-1",
        min_pages_indexed=1,
        min_sitemap_metadata_pages=1,
        min_sitemap_url_pages=1,
        min_sitemap_lastmod_pages=1,
    ) == []


def test_sitemap_smoke_validate_competitor_summary_rejects_missing_sitemap_urls():
    module = _load_script()
    summary = {
        "competitor_id": "comp-1",
        "pages_indexed": 5,
        "sitemap_summary": {
            "pages_with_sitemap_metadata": 1,
            "pages_with_sitemap_url": 0,
            "pages_with_sitemap_lastmod": 1,
            "latest_sitemap_lastmod": "2026-06-05T00:00:00",
            "sitemap_urls": [],
        },
    }

    assert module.validate_competitor_sitemap_summary(
        summary,
        competitor_id="comp-1",
        min_pages_indexed=1,
        min_sitemap_metadata_pages=1,
        min_sitemap_url_pages=1,
        min_sitemap_lastmod_pages=1,
    ) == [
        "expected competitor pages_with_sitemap_url >= 1, got 0",
        "competitor sitemap summary is missing page-level sitemap_urls",
        "competitor summary is missing configured or discovered sitemap_url",
    ]


def test_sitemap_smoke_validate_competitor_summary_rejects_invalid_latest_lastmod():
    module = _load_script()
    summary = {
        "competitor_id": "comp-1",
        "sitemap_url": "https://competitor.test/sitemap.xml",
        "pages_indexed": 5,
        "sitemap_summary": {
            "pages_with_sitemap_metadata": 1,
            "pages_with_sitemap_url": 1,
            "pages_with_sitemap_lastmod": 1,
            "latest_sitemap_lastmod": "not-a-date",
            "sitemap_urls": ["https://competitor.test/sitemap.xml"],
        },
    }

    assert module.validate_competitor_sitemap_summary(
        summary,
        competitor_id="comp-1",
        min_pages_indexed=1,
        min_sitemap_metadata_pages=1,
        min_sitemap_url_pages=1,
        min_sitemap_lastmod_pages=1,
    ) == ["competitor sitemap summary has invalid latest_sitemap_lastmod"]


def test_sitemap_smoke_validate_competitor_summary_rejects_missing_summary():
    module = _load_script()

    assert module.validate_competitor_sitemap_summary(
        None,
        competitor_id="comp-1",
        min_pages_indexed=1,
        min_sitemap_metadata_pages=1,
        min_sitemap_url_pages=1,
        min_sitemap_lastmod_pages=1,
    ) == ["competitor summary missing for 'comp-1'"]


def test_sitemap_smoke_choose_strategy_run_uses_requested_id():
    module = _load_script()
    runs = [{"id": "run-1"}, {"id": "run-2"}]

    assert module.choose_strategy_run(runs, "run-2") == {"id": "run-2"}


def test_sitemap_smoke_choose_strategy_run_uses_first_available_run():
    module = _load_script()
    runs = [{}, {"id": "run-1", "status": "completed"}]

    assert module.choose_strategy_run(runs) == {"id": "run-1", "status": "completed"}


def test_sitemap_smoke_choose_strategy_run_prefers_completed_run():
    module = _load_script()
    runs = [
        {"id": "run-running", "status": "running"},
        {"id": "run-complete", "status": "completed"},
    ]

    assert module.choose_strategy_run(runs) == {"id": "run-complete", "status": "completed"}


def test_sitemap_smoke_validate_strategy_sitemap_context_accepts_owned_and_competitor_inputs():
    module = _load_script()
    run = {
        "status": "completed",
        "input_counts": {
            "owned_domains": 1,
            "owned_pages": 12,
            "competitors": 2,
            "competitor_pages": 30,
        },
        "sitemap_comparison_snapshot": {
            "owned_page_count": 12,
            "competitor_page_count": 30,
        },
    }

    assert module.validate_strategy_sitemap_context(run) == []


def test_sitemap_smoke_validate_strategy_sitemap_context_accepts_required_gap_evidence():
    module = _load_script()
    run = {
        "status": "completed",
        "input_counts": {
            "owned_domains": 1,
            "owned_pages": 12,
            "competitors": 2,
            "competitor_pages": 30,
        },
        "sitemap_comparison_snapshot": {
            "owned_page_count": 12,
            "competitor_page_count": 30,
            "topic_coverage_gaps": [{"source_id": "sitemap:topic:pricing"}],
            "intent_gaps": [{"source_id": "sitemap:intent:comparison"}],
            "query_intent_coverage": {
                "gaps": [{"source_id": "sitemap:query-intent:comparison"}],
            },
        },
    }

    assert module.validate_strategy_sitemap_context(
        run,
        require_topic_gaps=True,
        require_intent_gaps=True,
        require_query_intent_gaps=True,
    ) == []


def test_sitemap_smoke_validate_strategy_sitemap_context_accepts_required_source_ledger():
    module = _load_script()
    run = {
        "status": "completed",
        "input_counts": {
            "owned_domains": 1,
            "owned_pages": 12,
            "competitors": 2,
            "competitor_pages": 30,
        },
        "sitemap_comparison_snapshot": {
            "owned_page_count": 12,
            "competitor_page_count": 30,
            "owned_sitemap_sources": [
                {
                    "source_id": "sitemap:source:owned:https-owner-test",
                    "url": "https://owner.test",
                    "sitemap_url": "https://owner.test/sitemap.xml",
                    "pages_with_sitemap_metadata": 12,
                    "pages_with_sitemap_url": 12,
                    "pages_with_sitemap_lastmod": 3,
                    "latest_sitemap_lastmod": "2026-06-05T00:00:00",
                }
            ],
            "competitor_sitemap_sources": [
                {
                    "source_id": "sitemap:source:competitor:https-competitor-test",
                    "url": "https://competitor.test",
                    "sitemap_url": "https://competitor.test/sitemap.xml",
                    "pages_with_sitemap_metadata": 30,
                    "pages_with_sitemap_url": 30,
                    "pages_with_sitemap_lastmod": 4,
                    "latest_sitemap_lastmod": "2026-06-05T00:00:00",
                }
            ],
        },
    }

    assert module.validate_strategy_sitemap_context(
        run,
        owned_domain_url="https://owner.test",
        competitor_url="https://competitor.test",
        require_source_ledger=True,
    ) == []


def test_sitemap_smoke_validate_strategy_sitemap_context_accepts_selected_source_ids():
    module = _load_script()
    run = {
        "status": "completed",
        "input_counts": {
            "owned_domains": 1,
            "owned_pages": 12,
            "competitors": 1,
            "competitor_pages": 30,
        },
        "sitemap_comparison_snapshot": {
            "owned_page_count": 12,
            "competitor_page_count": 30,
            "owned_sitemap_sources": [
                {
                    "source_id": "sitemap:source:owned:https-owner-test",
                    "url": "https://owner.test/",
                    "sitemap_url": "https://owner.test/sitemap.xml",
                    "pages_with_sitemap_metadata": 12,
                    "pages_with_sitemap_url": 12,
                    "pages_with_sitemap_lastmod": 3,
                    "latest_sitemap_lastmod": "2026-06-05T00:00:00",
                }
            ],
            "competitor_sitemap_sources": [
                {
                    "source_id": "sitemap:source:competitor:https-competitor-test",
                    "url": "https://competitor.test/",
                    "sitemap_url": "https://competitor.test/sitemap.xml",
                    "pages_with_sitemap_metadata": 30,
                    "pages_with_sitemap_url": 30,
                    "pages_with_sitemap_lastmod": 4,
                    "latest_sitemap_lastmod": "2026-06-05T00:00:00",
                }
            ],
        },
    }

    assert module.validate_strategy_sitemap_context(
        run,
        owned_domain_url="https://owner.test",
        competitor_url="https://competitor.test",
        require_source_ledger=True,
    ) == []


def test_sitemap_smoke_validate_strategy_sitemap_context_accepts_future_raw_resource_ids():
    module = _load_script()
    run = {
        "status": "completed",
        "input_counts": {
            "owned_domains": 1,
            "owned_pages": 12,
            "competitors": 1,
            "competitor_pages": 30,
        },
        "sitemap_comparison_snapshot": {
            "owned_page_count": 12,
            "competitor_page_count": 30,
            "owned_sitemap_sources": [
                {
                    "source_id": "sitemap:source:owned:owner",
                    "domain_id": "domain-1",
                    "url": "https://other-owner.test",
                    "sitemap_url": "https://other-owner.test/sitemap.xml",
                    "pages_with_sitemap_metadata": 12,
                    "pages_with_sitemap_url": 12,
                    "pages_with_sitemap_lastmod": 3,
                    "latest_sitemap_lastmod": "2026-06-05T00:00:00",
                }
            ],
            "competitor_sitemap_sources": [
                {
                    "source_id": "sitemap:source:competitor:competitor",
                    "competitor_domain_id": "comp-1",
                    "url": "https://other-competitor.test",
                    "sitemap_url": "https://other-competitor.test/sitemap.xml",
                    "pages_with_sitemap_metadata": 30,
                    "pages_with_sitemap_url": 30,
                    "pages_with_sitemap_lastmod": 4,
                    "latest_sitemap_lastmod": "2026-06-05T00:00:00",
                }
            ],
        },
    }

    assert module.validate_strategy_sitemap_context(
        run,
        owned_domain_id="domain-1",
        owned_domain_url="https://owner.test",
        competitor_id="comp-1",
        competitor_url="https://competitor.test",
        require_source_ledger=True,
    ) == []


def test_sitemap_smoke_validate_strategy_sitemap_context_requires_selected_resource_ids_when_available():
    module = _load_script()
    run = {
        "status": "completed",
        "input_counts": {
            "owned_domains": 1,
            "owned_pages": 12,
            "competitors": 1,
            "competitor_pages": 30,
        },
        "sitemap_comparison_snapshot": {
            "owned_page_count": 12,
            "competitor_page_count": 30,
            "owned_sitemap_sources": [
                {
                    "source_id": "sitemap:source:owned:https-owner-test",
                    "url": "https://owner.test",
                    "sitemap_url": "https://owner.test/sitemap.xml",
                    "pages_with_sitemap_metadata": 12,
                    "pages_with_sitemap_url": 12,
                    "pages_with_sitemap_lastmod": 3,
                    "latest_sitemap_lastmod": "2026-06-05T00:00:00",
                }
            ],
            "competitor_sitemap_sources": [
                {
                    "source_id": "sitemap:source:competitor:https-competitor-test",
                    "url": "https://competitor.test",
                    "sitemap_url": "https://competitor.test/sitemap.xml",
                    "pages_with_sitemap_metadata": 30,
                    "pages_with_sitemap_url": 30,
                    "pages_with_sitemap_lastmod": 4,
                    "latest_sitemap_lastmod": "2026-06-05T00:00:00",
                }
            ],
        },
    }

    assert module.validate_strategy_sitemap_context(
        run,
        owned_domain_id="domain-1",
        owned_domain_url="https://owner.test",
        competitor_id="comp-1",
        competitor_url="https://competitor.test",
        require_source_ledger=True,
    ) == [
        "strategy run sitemap snapshot missing selected owned domain in owned_sitemap_sources",
        "strategy run sitemap snapshot missing selected competitor in competitor_sitemap_sources",
    ]


def test_sitemap_smoke_validate_strategy_sitemap_context_rejects_unselected_source_ledger_rows():
    module = _load_script()
    run = {
        "status": "completed",
        "input_counts": {
            "owned_domains": 1,
            "owned_pages": 12,
            "competitors": 1,
            "competitor_pages": 30,
        },
        "sitemap_comparison_snapshot": {
            "owned_page_count": 12,
            "competitor_page_count": 30,
            "owned_sitemap_sources": [
                {
                    "source_id": "sitemap:source:owned:https-other-owner-test",
                    "url": "https://other-owner.test",
                    "sitemap_url": "https://other-owner.test/sitemap.xml",
                    "pages_with_sitemap_metadata": 12,
                    "pages_with_sitemap_url": 12,
                    "pages_with_sitemap_lastmod": 3,
                    "latest_sitemap_lastmod": "2026-06-05T00:00:00",
                }
            ],
            "competitor_sitemap_sources": [
                {
                    "source_id": "sitemap:source:competitor:https-other-competitor-test",
                    "url": "https://other-competitor.test",
                    "sitemap_url": "https://other-competitor.test/sitemap.xml",
                    "pages_with_sitemap_metadata": 30,
                    "pages_with_sitemap_url": 30,
                    "pages_with_sitemap_lastmod": 4,
                    "latest_sitemap_lastmod": "2026-06-05T00:00:00",
                }
            ],
        },
    }

    assert module.validate_strategy_sitemap_context(
        run,
        owned_domain_id="domain-1",
        owned_domain_url="https://owner.test",
        competitor_id="comp-1",
        competitor_url="https://competitor.test",
        require_source_ledger=True,
    ) == [
        "strategy run sitemap snapshot missing selected owned domain in owned_sitemap_sources",
        "strategy run sitemap snapshot missing selected competitor in competitor_sitemap_sources",
    ]


def test_sitemap_smoke_validate_strategy_sitemap_context_rejects_missing_required_gap_evidence():
    module = _load_script()
    run = {
        "status": "completed",
        "input_counts": {
            "owned_domains": 1,
            "owned_pages": 12,
            "competitors": 2,
            "competitor_pages": 30,
        },
        "sitemap_comparison_snapshot": {
            "owned_page_count": 12,
            "competitor_page_count": 30,
            "topic_coverage_gaps": [],
            "intent_gaps": [],
            "query_intent_coverage": {"gaps": []},
        },
    }

    assert module.validate_strategy_sitemap_context(
        run,
        require_topic_gaps=True,
        require_intent_gaps=True,
        require_query_intent_gaps=True,
    ) == [
        "strategy run sitemap snapshot missing topic_coverage_gaps",
        "strategy run sitemap snapshot missing intent_gaps",
        "strategy run sitemap snapshot missing query_intent_coverage.gaps",
    ]


def test_sitemap_smoke_validate_strategy_sitemap_context_rejects_missing_source_ledger():
    module = _load_script()
    run = {
        "status": "completed",
        "input_counts": {
            "owned_domains": 1,
            "owned_pages": 12,
            "competitors": 2,
            "competitor_pages": 30,
        },
        "sitemap_comparison_snapshot": {
            "owned_page_count": 12,
            "competitor_page_count": 30,
            "owned_sitemap_sources": [
                {
                    "source_id": "sitemap:source:owned:https-owner-test",
                    "url": "https://owner.test",
                    "pages_with_sitemap_metadata": 0,
                }
            ],
            "competitor_sitemap_sources": [],
        },
    }

    assert module.validate_strategy_sitemap_context(
        run,
        owned_domain_id="domain-1",
        owned_domain_url="https://owner.test",
        competitor_id="comp-1",
        competitor_url="https://competitor.test",
        require_source_ledger=True,
    ) == [
        "strategy run sitemap snapshot missing owned_sitemap_sources",
        "strategy run sitemap snapshot missing competitor_sitemap_sources",
    ]


def test_sitemap_smoke_validate_strategy_sitemap_context_rejects_url_only_source_ledger_rows():
    module = _load_script()
    run = {
        "status": "completed",
        "input_counts": {
            "owned_domains": 1,
            "owned_pages": 12,
            "competitors": 1,
            "competitor_pages": 30,
        },
        "sitemap_comparison_snapshot": {
            "owned_page_count": 12,
            "competitor_page_count": 30,
            "owned_sitemap_sources": [
                {
                    "source_id": "sitemap:source:owned:https-owner-test",
                    "url": "https://owner.test",
                    "pages_with_sitemap_metadata": 12,
                }
            ],
            "competitor_sitemap_sources": [
                {
                    "source_id": "sitemap:source:competitor:https-competitor-test",
                    "url": "https://competitor.test",
                    "pages_with_sitemap_metadata": 30,
                    "sitemap_url": "https://competitor.test/sitemap.xml",
                    "pages_with_sitemap_url": 30,
                    "pages_with_sitemap_lastmod": 0,
                    "latest_sitemap_lastmod": None,
                }
            ],
        },
    }

    assert module.validate_strategy_sitemap_context(
        run,
        owned_domain_url="https://owner.test",
        competitor_url="https://competitor.test",
        require_source_ledger=True,
    ) == [
        "strategy run sitemap snapshot missing owned_sitemap_sources",
        "strategy run sitemap snapshot missing competitor_sitemap_sources",
    ]


def test_sitemap_smoke_validate_strategy_sitemap_context_requires_selected_source_context():
    module = _load_script()
    run = {
        "status": "completed",
        "input_counts": {
            "owned_domains": 1,
            "owned_pages": 12,
            "competitors": 1,
            "competitor_pages": 30,
        },
        "sitemap_comparison_snapshot": {
            "owned_page_count": 12,
            "competitor_page_count": 30,
            "owned_sitemap_sources": [
                {
                    "source_id": "sitemap:source:owned:https-owner-test",
                    "url": "https://owner.test",
                    "sitemap_url": "https://owner.test/sitemap.xml",
                    "pages_with_sitemap_metadata": 12,
                    "pages_with_sitemap_url": 12,
                    "pages_with_sitemap_lastmod": 3,
                    "latest_sitemap_lastmod": "2026-06-05T00:00:00",
                }
            ],
            "competitor_sitemap_sources": [
                {
                    "source_id": "sitemap:source:competitor:https-competitor-test",
                    "url": "https://competitor.test",
                    "sitemap_url": "https://competitor.test/sitemap.xml",
                    "pages_with_sitemap_metadata": 30,
                    "pages_with_sitemap_url": 30,
                    "pages_with_sitemap_lastmod": 4,
                    "latest_sitemap_lastmod": "2026-06-05T00:00:00",
                }
            ],
        },
    }

    assert module.validate_strategy_sitemap_context(run, require_source_ledger=True) == [
        "strategy sitemap source-ledger check missing selected owned domain context",
        "strategy sitemap source-ledger check missing selected competitor context",
    ]


def test_sitemap_smoke_validate_strategy_sitemap_context_rejects_running_run():
    module = _load_script()
    run = {
        "status": "running",
        "input_counts": {
            "owned_domains": 1,
            "owned_pages": 12,
            "competitors": 2,
            "competitor_pages": 30,
        },
        "sitemap_comparison_snapshot": {
            "owned_page_count": 12,
            "competitor_page_count": 30,
        },
    }

    assert module.validate_strategy_sitemap_context(run) == [
        "strategy run is not completed: status=running"
    ]


def test_sitemap_smoke_validate_strategy_sitemap_context_rejects_missing_inputs():
    module = _load_script()
    run = {
        "input_counts": {
            "owned_domains": 1,
            "owned_pages": 0,
            "competitors": 0,
            "competitor_pages": 0,
        },
        "sitemap_comparison_snapshot": {
            "owned_page_count": 0,
            "competitor_page_count": 0,
        },
    }

    assert module.validate_strategy_sitemap_context(run) == [
        "strategy run input_counts missing owned_pages",
        "strategy run sitemap snapshot missing owned_page_count",
        "strategy run input_counts missing competitors",
        "strategy run input_counts missing competitor_pages",
        "strategy run sitemap snapshot missing competitor_page_count",
    ]


def test_sitemap_smoke_validate_strategy_sitemap_context_rejects_missing_run():
    module = _load_script()

    assert module.validate_strategy_sitemap_context(None) == [
        "strategy sitemap context check could not find a strategy run"
    ]


def test_sitemap_smoke_parse_args_rejects_skipping_everything(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-sitemap-analysis.py",
            "--project-id",
            "project-1",
            "--skip-owned",
            "--skip-competitor",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_sitemap_smoke_parse_args_supports_strategy_sitemap_context(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-sitemap-analysis.py",
            "--project-id",
            "project-1",
            "--require-strategy-sitemap-context",
            "--strategy-run-id",
            "run-1",
            "--strategy-run-limit",
            "10",
        ],
    )

    args = module.parse_args()

    assert args.require_strategy_sitemap_context is True
    assert args.strategy_run_id == "run-1"
    assert args.strategy_run_limit == 10


def test_sitemap_smoke_parse_args_gap_flags_enable_strategy_sitemap_context(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-sitemap-analysis.py",
            "--project-id",
            "project-1",
            "--require-strategy-topic-sitemap-gaps",
            "--require-strategy-intent-sitemap-gaps",
            "--require-strategy-query-intent-gaps",
            "--require-strategy-sitemap-source-ledger",
        ],
    )

    args = module.parse_args()

    assert args.require_strategy_sitemap_context is True
    assert args.require_strategy_topic_sitemap_gaps is True
    assert args.require_strategy_intent_sitemap_gaps is True
    assert args.require_strategy_query_intent_gaps is True
    assert args.require_strategy_sitemap_source_ledger is True


def test_sitemap_smoke_parse_args_rejects_invalid_strategy_run_limit(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-sitemap-analysis.py",
            "--project-id",
            "project-1",
            "--strategy-run-limit",
            "101",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_sitemap_smoke_parse_args_rejects_invalid_document_limit(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-sitemap-analysis.py",
            "--project-id",
            "project-1",
            "--document-limit",
            "0",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_sitemap_smoke_parse_args_rejects_invalid_owned_lastmod_threshold(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-sitemap-analysis.py",
            "--project-id",
            "project-1",
            "--min-owned-sitemap-lastmod-pages",
            "-1",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()


def test_sitemap_smoke_parse_args_rejects_invalid_competitor_metadata_threshold(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-sitemap-analysis.py",
            "--project-id",
            "project-1",
            "--min-competitor-sitemap-metadata-pages",
            "-1",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()
