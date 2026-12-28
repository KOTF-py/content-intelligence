import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from api import routes_gaps, routes_strategy
from api.schemas import RecommendationCommentCreate


def test_gap_comment_body_is_normalized_and_bounded():
    body = routes_gaps.GapCommentCreate(body="  Please review\nthis gap.  ")

    assert body.body == "Please review\nthis gap."

    for value in ("   ", "x" * 4001, "bad\x00comment"):
        with pytest.raises(ValidationError):
            routes_gaps.GapCommentCreate(body=value)


def test_gap_update_bounds_collaboration_fields():
    update = routes_gaps.GapUpdate(
        severity=0.75,
        suggested_doc_title="  Enterprise   migration   guide  ",
        assigned_to_user_id=" user-123 ",
    )

    assert update.severity == 0.75
    assert update.suggested_doc_title == "Enterprise migration guide"
    assert update.assigned_to_user_id == "user-123"

    invalid_payloads = (
        {"severity": -0.1},
        {"severity": 1.1},
        {"severity": float("nan")},
        {"suggested_doc_title": "x" * 501},
        {"assigned_to_user_id": "x" * 256},
        {"assigned_to_user_id": "user\x00id"},
    )
    for payload in invalid_payloads:
        with pytest.raises(ValidationError):
            routes_gaps.GapUpdate(**payload)


def test_recommendation_comment_body_is_normalized_and_bounded():
    comment = RecommendationCommentCreate(body="  Approved after legal review.  ")

    assert comment.body == "Approved after legal review."

    for value in ("   ", "x" * 4001, "bad\x00note"):
        with pytest.raises(ValidationError):
            RecommendationCommentCreate(body=value)


def test_recommendation_status_note_is_normalized_and_bounded():
    assert routes_strategy._normalize_review_note("  Ready for Q3.  ") == "Ready for Q3."
    assert routes_strategy._normalize_review_note(None) == ""

    with pytest.raises(HTTPException) as long_exc:
        routes_strategy._normalize_review_note("x" * 4001)
    assert long_exc.value.status_code == 400

    with pytest.raises(HTTPException) as control_exc:
        routes_strategy._normalize_review_note("bad\x00note")
    assert control_exc.value.status_code == 400
