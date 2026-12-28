import importlib.util
import sys
from argparse import Namespace
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "smoke-test-strategy.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("strategy_smoke", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _args(**overrides):
    values = {
        "allow_non_openai": False,
        "expect_provider": "openai",
        "prompt_version": "strategy-v8",
        "min_recommendations": 1,
        "min_evidence_items": 1,
        "require_sitemap_evidence": False,
        "require_competitive_sitemap_evidence": False,
        "require_input_context": [],
        "skip_llm_attempt_check": False,
        "require_evidence_quality_audit": False,
        "require_input_quality_audit": False,
    }
    values.update(overrides)
    return Namespace(**values)


def test_strategy_smoke_validate_run_metadata_accepts_openai_default():
    module = _load_script()
    run = {
        "status": "completed",
        "llm_provider": "openai",
        "llm_model": "gpt-4o-mini",
        "prompt_version": "strategy-v8",
        "recommendation_count": 2,
        "llm_attempts": [{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}],
    }

    assert module.validate_run_metadata(run, _args()) == []


def test_strategy_smoke_require_response_id_returns_trimmed_id():
    module = _load_script()

    assert module.require_response_id({"task_id": " task-1 "}, "task_id", "strategy generate") == "task-1"


def test_strategy_smoke_require_response_id_rejects_missing_id():
    module = _load_script()

    with pytest.raises(RuntimeError, match="strategy generate response did not include task_id"):
        module.require_response_id({"strategy_run_id": "run-1"}, "task_id", "strategy generate")


def test_strategy_smoke_require_response_id_rejects_blank_id():
    module = _load_script()

    with pytest.raises(RuntimeError, match="strategy generate response did not include strategy_run_id"):
        module.require_response_id({"strategy_run_id": "  "}, "strategy_run_id", "strategy generate")


def test_strategy_smoke_validate_run_metadata_rejects_non_completed_run_status():
    module = _load_script()
    run = {
        "status": "running",
        "llm_provider": "openai",
        "llm_model": "gpt-4o-mini",
        "prompt_version": "strategy-v8",
        "recommendation_count": 1,
        "llm_attempts": [{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}],
    }

    assert module.validate_run_metadata(run, _args()) == [
        "expected completed strategy run, got status=running"
    ]


def test_strategy_smoke_validate_run_metadata_rejects_claude_for_openai_gate():
    module = _load_script()
    run = {
        "llm_provider": "anthropic",
        "llm_model": "claude-3-5-sonnet-latest",
        "prompt_version": "strategy-v8",
        "recommendation_count": 1,
        "llm_attempts": [{"provider": "anthropic", "model": "claude-3-5-sonnet-latest", "status": "succeeded"}],
    }

    assert module.validate_run_metadata(run, _args()) == [
        "expected openai-backed strategy run, got provider=anthropic",
        "expected OpenAI/GPT model for GPT smoke test, got model=claude-3-5-sonnet-latest",
        "expected llm_attempts to include a succeeded OpenAI/GPT attempt",
    ]


def test_strategy_smoke_validate_run_metadata_rejects_missing_openai_model():
    module = _load_script()
    run = {
        "llm_provider": "openai",
        "llm_model": "",
        "prompt_version": "strategy-v8",
        "recommendation_count": 1,
        "llm_attempts": [{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}],
    }

    assert module.validate_run_metadata(run, _args()) == [
        "expected OpenAI/GPT model for GPT smoke test, got model=missing"
    ]


def test_strategy_smoke_validate_run_metadata_rejects_unknown_openai_model_name():
    module = _load_script()
    run = {
        "llm_provider": "openai",
        "llm_model": "llama-3.1-70b",
        "prompt_version": "strategy-v8",
        "recommendation_count": 1,
        "llm_attempts": [{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}],
    }

    assert module.validate_run_metadata(run, _args()) == [
        "expected OpenAI/GPT model for GPT smoke test, got model=llama-3.1-70b"
    ]


def test_strategy_smoke_validate_run_metadata_allows_openai_o_series_model():
    module = _load_script()
    run = {
        "llm_provider": "openai",
        "llm_model": "o4-mini",
        "prompt_version": "strategy-v8",
        "recommendation_count": 1,
        "llm_attempts": [{"provider": "openai", "model": "o4-mini", "status": "succeeded"}],
    }

    assert module.validate_run_metadata(run, _args()) == []


def test_strategy_smoke_validate_run_metadata_accepts_heuristic_fallback_gate():
    module = _load_script()
    run = {
        "llm_provider": "heuristic",
        "llm_model": None,
        "prompt_version": "strategy-v8",
        "recommendation_count": 1,
        "llm_attempts": [{"provider": "heuristic", "model": None, "status": "succeeded"}],
    }

    assert module.validate_run_metadata(run, _args(expect_provider="heuristic")) == []


def test_strategy_smoke_validate_run_metadata_rejects_heuristic_with_model():
    module = _load_script()
    run = {
        "llm_provider": "heuristic",
        "llm_model": "gpt-4o-mini",
        "prompt_version": "strategy-v8",
        "recommendation_count": 1,
        "llm_attempts": [{"provider": "heuristic", "model": None, "status": "succeeded"}],
    }

    assert module.validate_run_metadata(run, _args(expect_provider="heuristic")) == [
        "expected heuristic fallback run to have no llm_model, got model=gpt-4o-mini"
    ]


def test_strategy_smoke_allow_non_openai_keeps_provider_flexible():
    module = _load_script()
    run = {
        "llm_provider": "anthropic",
        "llm_model": "claude-3-5-sonnet-latest",
        "prompt_version": "strategy-v8",
        "recommendation_count": 1,
        "llm_attempts": [{"provider": "anthropic", "model": "claude-3-5-sonnet-latest", "status": "succeeded"}],
    }

    assert module.validate_run_metadata(run, _args(allow_non_openai=True)) == []


def test_strategy_smoke_validate_run_metadata_requires_llm_attempt_trail():
    module = _load_script()
    run = {
        "llm_provider": "openai",
        "llm_model": "gpt-4o-mini",
        "prompt_version": "strategy-v8",
        "recommendation_count": 1,
        "llm_attempts": [{"provider": "openai", "model": "gpt-4o-mini", "status": "failed"}],
    }

    assert module.validate_run_metadata(run, _args()) == [
        "expected llm_attempts to include a succeeded OpenAI/GPT attempt"
    ]


def test_strategy_smoke_validate_run_metadata_rejects_openai_attempt_model_mismatch():
    module = _load_script()
    run = {
        "llm_provider": "openai",
        "llm_model": "gpt-4o-mini",
        "prompt_version": "strategy-v8",
        "recommendation_count": 1,
        "llm_attempts": [
            {"provider": "openai", "model": "gpt-4.1-mini", "status": "succeeded"},
            {"provider": "openai", "model": "gpt-4o-mini", "status": "failed"},
        ],
    }

    assert module.validate_run_metadata(run, _args()) == [
        "expected llm_attempts to include a succeeded openai attempt matching run llm_model=gpt-4o-mini, got gpt-4.1-mini"
    ]


def test_strategy_smoke_validate_run_metadata_accepts_matching_openai_attempt_among_other_attempts():
    module = _load_script()
    run = {
        "llm_provider": "openai",
        "llm_model": "gpt-4o-mini",
        "prompt_version": "strategy-v8",
        "recommendation_count": 1,
        "llm_attempts": [
            {"provider": "openai", "model": "gpt-4.1-mini", "status": "failed"},
            {"provider": "openai", "model": "gpt-4.1-mini", "status": "succeeded"},
            {"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"},
        ],
    }

    assert module.validate_run_metadata(run, _args()) == []


def test_strategy_smoke_validate_run_metadata_can_skip_llm_attempt_check():
    module = _load_script()
    run = {
        "llm_provider": "openai",
        "llm_model": "gpt-4o-mini",
        "prompt_version": "strategy-v8",
        "recommendation_count": 1,
        "llm_attempts": [],
    }

    assert module.validate_run_metadata(run, _args(skip_llm_attempt_check=True)) == []


def test_strategy_smoke_validate_run_metadata_requires_requested_input_context():
    module = _load_script()
    run = {
        "llm_provider": "openai",
        "llm_model": "gpt-4o-mini",
        "prompt_version": "strategy-v8",
        "recommendation_count": 1,
        "llm_attempts": [{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}],
        "input_counts": {
            "gaps": 2,
            "seo_items": 5,
            "seo_intent_segments": 2,
            "owned_domains": 1,
            "owned_pages": 12,
            "competitors": 1,
            "competitor_pages": 9,
        },
        "sitemap_comparison_snapshot": {
            "owned_page_count": 12,
            "competitor_page_count": 9,
            "query_intent_coverage": {"intent_demand": [{"intent": "comparison"}]},
        },
    }

    assert module.validate_run_metadata(
        run,
        _args(
            require_input_context=[
                "gaps",
                "seo",
                "seo_intent",
                "owned_sitemap",
                "competitor",
                "competitor_sitemap",
                "query_intent",
            ]
        ),
    ) == []


def test_strategy_smoke_validate_run_metadata_rejects_missing_requested_input_context():
    module = _load_script()
    run = {
        "llm_provider": "openai",
        "llm_model": "gpt-4o-mini",
        "prompt_version": "strategy-v8",
        "recommendation_count": 1,
        "llm_attempts": [{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}],
        "input_counts": {"gaps": 0, "seo_items": 0, "competitors": 1},
        "sitemap_comparison_snapshot": {"owned_page_count": 0, "competitor_page_count": 0},
    }

    assert module.validate_run_metadata(
        run,
        _args(require_input_context=["gaps", "seo", "owned_sitemap", "competitor_sitemap"]),
    ) == [
        "required strategy input context missing: gaps",
        "required strategy input context missing: seo",
        "required strategy input context missing: owned_sitemap",
        "required strategy input context missing: competitor_sitemap",
    ]


def test_strategy_smoke_validate_run_metadata_accepts_evidence_quality_audit():
    module = _load_script()
    run = {
        "llm_provider": "openai",
        "llm_model": "gpt-4o-mini",
        "prompt_version": "strategy-v8",
        "recommendation_count": 2,
        "llm_attempts": [{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}],
        "input_counts": {
            "evidence_quality": {
                "required_min_evidence_items": 1,
                "target_min_evidence_items": 2,
                "raw_recommendation_count": 3,
                "persisted_recommendation_count": 2,
                "dropped_without_evidence": 1,
                "dropped_invalid_recommendations": 0,
                "total_evidence_items": 3,
                "recommendations_without_evidence": 0,
                "raw_model_evidence_items": 4,
                "accepted_model_evidence_items": 3,
                "dropped_model_evidence_items": 1,
                "fallback_evidence_items": 2,
                "dropped_model_evidence_reasons": {"unanchored_or_unknown_source": 1},
            }
        },
    }

    assert module.validate_run_metadata(run, _args(require_evidence_quality_audit=True)) == []


def test_strategy_smoke_validate_run_metadata_accepts_input_quality_audit():
    module = _load_script()
    run = {
        "llm_provider": "openai",
        "llm_model": "gpt-4o-mini",
        "prompt_version": "strategy-v8",
        "recommendation_count": 2,
        "llm_attempts": [{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}],
        "input_counts": {
            "input_quality": {
                "warning_count": 1,
                "info_count": 2,
                "warnings": [
                    {
                        "code": "stale_latest_seo_fetched_at",
                        "severity": "warning",
                        "field": "latest_seo_fetched_at",
                        "message": "latest seo fetched at is 45 days old.",
                    },
                    {
                        "code": "missing_competitors",
                        "severity": "info",
                        "field": "competitors",
                        "message": "No competitor domains were available for competitive context.",
                    },
                    {
                        "code": "no_sitemap_comparison_gap_signals",
                        "severity": "info",
                        "field": "sitemap_comparison",
                        "message": "Owned and competitor sitemap pages were available, but no owner-vs-competitor sitemap gap segments were detected.",
                    },
                ],
                "sitemap_signal_counts": {
                    "sitemap_url_type_gap_segments": 0,
                    "sitemap_intent_gap_segments": 0,
                    "sitemap_depth_gap_segments": 0,
                    "sitemap_topic_gap_segments": 0,
                    "query_intent_coverage_gaps": 0,
                },
                "stale_threshold_days": {
                    "latest_gap_updated_at": 90,
                    "latest_seo_fetched_at": 30,
                },
            }
        },
    }

    assert module.validate_run_metadata(run, _args(require_input_quality_audit=True)) == []


def test_strategy_smoke_validate_run_metadata_rejects_invalid_evidence_quality_audit():
    module = _load_script()
    run = {
        "llm_provider": "openai",
        "llm_model": "gpt-4o-mini",
        "prompt_version": "strategy-v8",
        "recommendation_count": 2,
        "llm_attempts": [{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}],
        "input_counts": {
            "evidence_quality": {
                "required_min_evidence_items": 0,
                "target_min_evidence_items": 0,
                "raw_recommendation_count": 1,
                "persisted_recommendation_count": 3,
                "dropped_without_evidence": 2,
                "dropped_invalid_recommendations": 1,
                "total_evidence_items": 1,
                "recommendations_without_evidence": 1,
            }
        },
    }

    assert module.validate_run_metadata(run, _args(require_evidence_quality_audit=True)) == [
        "evidence_quality persisted_recommendation_count 3 does not match run recommendation_count 2",
        "evidence_quality raw_recommendation_count 1 below persisted count 3",
        "evidence_quality raw_recommendation_count 1 below persisted+dropped count 6",
        "evidence_quality required_min_evidence_items must be at least 1",
        "evidence_quality total_evidence_items 1 below recommendation_count 2",
        "evidence_quality reports 1 persisted recommendations without evidence",
        "evidence_quality raw_model_evidence_items is missing or invalid",
        "evidence_quality accepted_model_evidence_items is missing or invalid",
        "evidence_quality dropped_model_evidence_items is missing or invalid",
        "evidence_quality fallback_evidence_items is missing or invalid",
        "evidence_quality dropped_model_evidence_reasons must map reasons to non-negative integers",
    ]


def test_strategy_smoke_validate_run_metadata_rejects_invalid_input_quality_audit():
    module = _load_script()
    run = {
        "llm_provider": "openai",
        "llm_model": "gpt-4o-mini",
        "prompt_version": "strategy-v8",
        "recommendation_count": 1,
        "llm_attempts": [{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}],
        "input_counts": {
            "input_quality": {
                "warning_count": 2,
                "info_count": 1,
                "warnings": [
                    {
                        "code": "",
                        "severity": "notice",
                        "field": "",
                        "message": "",
                    },
                    "bad-warning",
                ],
                "sitemap_signal_counts": {"sitemap_url_type_gap_segments": -1},
                "stale_threshold_days": {"latest_seo_fetched_at": 0},
            }
        },
    }

    assert module.validate_run_metadata(run, _args(require_input_quality_audit=True)) == [
        "input_quality.warnings[0] missing code",
        "input_quality.warnings[0] has invalid severity=notice",
        "input_quality.warnings[0] missing field",
        "input_quality.warnings[0] missing message",
        "input_quality.warnings[1] must be an object",
        "input_quality warning_count 2 does not match warnings list 0",
        "input_quality info_count 1 does not match warnings list 0",
        "input_quality stale_threshold_days must map timestamp fields to positive day thresholds",
        "input_quality sitemap_signal_counts must map signal fields to non-negative integers",
    ]


def test_strategy_smoke_validate_recommendations_accepts_traceable_evidence():
    module = _load_script()
    recommendations = [
        {
            "title": "Refresh pricing comparison page",
            "priority": 0.8,
            "evidence_items": [
                {
                    "source_type": "gap",
                    "source_id": "gap-pricing",
                    "label": "pricing strategy",
                    "metric": "priority_score",
                    "value": 0.82,
                },
                {
                    "source_type": "seo",
                    "label": "content strategy pricing",
                    "metric": "monthly_volume",
                    "value": 1800,
                },
                {
                    "source_type": "owned_page",
                    "label": "Pricing",
                    "url": "https://owner.test/pricing",
                    "metric": "sitemap_lastmod",
                    "value": "2026-06-04",
                },
                {
                    "source_type": "competitor_page",
                    "label": "Competitor pricing",
                    "url": "https://competitor.test/pricing",
                    "metric": "competitor_sitemap_lastmod",
                    "value": "2026-06-04",
                },
                {
                    "source_type": "sitemap",
                    "source_id": "sitemap:url_type:comparison",
                    "label": "Competitor comparison coverage",
                    "metric": "competitor_minus_owned_pages",
                    "value": 3,
                },
            ],
        }
    ]

    assert module.validate_recommendations(recommendations, _args()) == []
    assert module.validate_recommendations(recommendations, _args(require_sitemap_evidence=True)) == []
    assert module.validate_recommendations(
        recommendations,
        _args(require_competitive_sitemap_evidence=True),
    ) == []


def test_strategy_smoke_validate_recommendations_accepts_evidence_quality_metadata():
    module = _load_script()
    recommendations = [
        {
            "title": "Refresh pricing comparison page",
            "priority": 0.65,
            "evidence_items": [
                {
                    "source_type": "sitemap",
                    "source_id": "sitemap:url_type:comparison",
                    "label": "Competitor comparison coverage",
                    "metric": "competitor_minus_owned_pages",
                    "value": 3,
                },
            ],
            "evidence_quality": {
                "base_priority": 0.94,
                "adjusted_priority": 0.65,
                "priority_adjusted": True,
                "penalty_reasons": ["below_target_evidence_count", "single_source_type"],
                "evidence_item_count": 1,
                "source_types": ["sitemap"],
                "evidence_normalization": {
                    "raw_model_evidence_items": 1,
                    "accepted_model_evidence_items": 1,
                    "dropped_model_evidence_items": 0,
                    "dropped_model_evidence_reasons": {},
                    "final_evidence_items": 1,
                },
            },
        }
    ]

    assert module.validate_recommendations(
        recommendations,
        _args(require_evidence_quality_audit=True),
    ) == []


def test_strategy_smoke_validate_recommendations_rejects_cross_run_recommendations():
    module = _load_script()
    recommendations = [
        {
            "strategy_run_id": "run-2",
            "title": "Refresh pricing comparison page",
            "priority": 0.8,
            "evidence_items": [
                {
                    "source_type": "sitemap",
                    "source_id": "sitemap:url_type:comparison",
                    "label": "Competitor comparison coverage",
                    "metric": "competitor_minus_owned_pages",
                    "value": 3,
                },
            ],
        }
    ]

    assert module.validate_recommendations(
        recommendations,
        _args(),
        expected_strategy_run_id="run-1",
    ) == [
        "recommendation[0] strategy_run_id did not match selected strategy run",
    ]


def test_strategy_smoke_validate_recommendations_rejects_invalid_evidence_quality_metadata():
    module = _load_script()
    recommendations = [
        {
            "title": "Refresh pricing comparison page",
            "priority": 0.8,
            "evidence_items": [
                {
                    "source_type": "sitemap",
                    "source_id": "sitemap:url_type:comparison",
                    "label": "Competitor comparison coverage",
                    "metric": "competitor_minus_owned_pages",
                    "value": 3,
                },
                {
                    "source_type": "seo",
                    "label": "content strategy pricing",
                    "metric": "query_volume",
                    "value": 1800,
                },
            ],
            "evidence_quality": {
                "base_priority": "bad",
                "adjusted_priority": 0.7,
                "priority_adjusted": True,
                "penalty_reasons": [],
                "evidence_item_count": 1,
                "source_types": "sitemap",
            },
        },
        {
            "title": "Build demo page",
            "priority": 0.7,
            "evidence_items": [
                {
                    "source_type": "seo",
                    "label": "content strategy demo",
                    "metric": "query_volume",
                    "value": 700,
                },
            ],
        },
    ]

    assert module.validate_recommendations(
        recommendations,
        _args(require_evidence_quality_audit=True),
    ) == [
        "recommendation[0] evidence_quality evidence_item_count 1 does not match evidence items 2",
        "recommendation[0] evidence_quality source_types is missing or invalid",
        "recommendation[0] evidence_quality base_priority is missing or invalid",
        "recommendation[0] evidence_quality adjusted_priority 0.7 does not match recommendation priority 0.8",
        "recommendation[0] evidence_quality priority_adjusted without penalty_reasons",
        "recommendation[0] evidence_quality evidence_normalization is missing or invalid",
        "recommendation[1] missing evidence_quality metadata",
    ]


def test_strategy_smoke_validate_recommendations_requires_sitemap_evidence_when_requested():
    module = _load_script()
    recommendations = [
        {
            "title": "Refresh pricing comparison page",
            "priority": 0.8,
            "evidence_items": [
                {
                    "source_type": "gap",
                    "source_id": "gap-pricing",
                    "label": "pricing strategy",
                    "metric": "priority_score",
                    "value": 0.82,
                },
                {
                    "source_type": "owned_page",
                    "label": "Pricing",
                    "url": "https://owner.test/pricing",
                    "metric": "sitemap_lastmod",
                    "value": "2026-06-04",
                },
            ],
        }
    ]

    assert module.validate_recommendations(recommendations, _args(require_sitemap_evidence=True)) == [
        "expected at least one traceable sitemap evidence citation across recommendations"
    ]


def test_strategy_smoke_validate_recommendations_requires_competitive_sitemap_evidence_when_requested():
    module = _load_script()
    recommendations = [
        {
            "title": "Refresh pricing comparison page",
            "priority": 0.8,
            "evidence_items": [
                {
                    "source_type": "sitemap",
                    "source_id": "sitemap:url_type:comparison",
                    "label": "Owned comparison coverage",
                    "metric": "owned_sitemap_pages",
                    "value": 0,
                },
            ],
        }
    ]

    assert module.validate_recommendations(
        recommendations,
        _args(require_competitive_sitemap_evidence=True),
    ) == [
        "expected at least one owner-vs-competitor sitemap evidence citation across recommendations"
    ]


def test_strategy_smoke_validate_recommendations_rejects_untraceable_evidence():
    module = _load_script()
    recommendations = [
        {
            "title": "Refresh pricing comparison page",
            "priority": 0.8,
            "evidence_items": [
                {"source_type": "gap", "label": "pricing strategy", "metric": "priority_score"},
                {"source_type": "seo", "label": "content strategy pricing"},
                {
                    "source_type": "owned_page",
                    "label": "Pricing",
                    "url": "file:///tmp/pricing",
                    "metric": "sitemap_lastmod",
                },
                {
                    "source_type": "competitor_page",
                    "label": "Competitor pricing",
                    "url": "",
                    "metric": "competitor_sitemap_lastmod",
                },
                {
                    "source_type": "sitemap",
                    "source_id": "invented",
                    "label": "Competitor comparison coverage",
                    "metric": "competitor_minus_owned_pages",
                },
            ],
        }
    ]

    assert module.validate_recommendations(recommendations, _args()) == [
        "recommendation[0].evidence[0] gap citation missing source_id",
        "recommendation[0].evidence[1] missing metric",
        "recommendation[0].evidence[2] owned_page citation missing valid url",
        "recommendation[0].evidence[3] competitor_page citation missing valid url",
        "recommendation[0].evidence[4] sitemap citation missing sitemap source_id",
    ]


def test_strategy_smoke_parse_args_supports_expect_provider_heuristic(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-strategy.py",
            "--project-id",
            "project-1",
            "--expect-provider",
            "heuristic",
        ],
    )

    args = module.parse_args()

    assert args.expect_provider == "heuristic"


def test_strategy_smoke_parse_args_supports_required_sitemap_evidence(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-strategy.py",
            "--project-id",
            "project-1",
            "--require-sitemap-evidence",
        ],
    )

    args = module.parse_args()

    assert args.require_sitemap_evidence is True


def test_strategy_smoke_parse_args_supports_required_competitive_sitemap_evidence(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-strategy.py",
            "--project-id",
            "project-1",
            "--require-competitive-sitemap-evidence",
        ],
    )

    args = module.parse_args()

    assert args.require_competitive_sitemap_evidence is True


def test_strategy_smoke_parse_args_supports_required_evidence_quality_audit(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-strategy.py",
            "--project-id",
            "project-1",
            "--require-evidence-quality-audit",
        ],
    )

    args = module.parse_args()

    assert args.require_evidence_quality_audit is True


def test_strategy_smoke_parse_args_supports_required_input_quality_audit(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-strategy.py",
            "--project-id",
            "project-1",
            "--require-input-quality-audit",
        ],
    )

    args = module.parse_args()

    assert args.require_input_quality_audit is True


def test_strategy_smoke_parse_args_supports_required_input_context(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-strategy.py",
            "--project-id",
            "project-1",
            "--require-input-context",
            "gaps",
            "seo",
            "owned_sitemap",
            "competitor_sitemap",
        ],
    )

    args = module.parse_args()

    assert args.require_input_context == ["gaps", "seo", "owned_sitemap", "competitor_sitemap"]


def test_strategy_smoke_parse_args_rejects_invalid_min_evidence(monkeypatch):
    module = _load_script()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "smoke-test-strategy.py",
            "--project-id",
            "project-1",
            "--min-evidence-items",
            "0",
        ],
    )

    with pytest.raises(SystemExit):
        module.parse_args()
