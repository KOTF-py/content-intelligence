from agents.seo_agent import classify_search_intent


def test_search_intent_classifier_uses_conversion_terms_and_serp_features():
    result = classify_search_intent(
        "content strategy platform pricing",
        serp_features=["shopping_results", {"type": "paid_ads"}],
        related_keywords=["content strategy demo", "content strategy cost"],
    )

    assert result["intent"] == "conversion"
    assert result["confidence"] >= 0.7
    assert "shopping_results" in result["signals"]["serp_features"]
    assert "conversion" in result["signals"]["matched_terms"]


def test_search_intent_classifier_handles_best_practices_as_informational():
    result = classify_search_intent("content governance best practices")

    assert result["intent"] == "informational"
    assert "best practices" in result["signals"]["matched_terms"]["informational"]
    assert "comparison" not in result["signals"]["matched_terms"]


def test_search_intent_classifier_surfaces_uncertain_queries_as_other():
    result = classify_search_intent("acme northstar")

    assert result["intent"] == "other"
    assert result["confidence"] == 0.1
