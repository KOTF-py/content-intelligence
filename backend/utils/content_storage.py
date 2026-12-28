"""Helpers for bounded retained text storage."""

from __future__ import annotations


def retained_text_preview(text: str | None, max_chars: int) -> str:
    """Return the text retained in SQL row storage, capped by configured size."""
    if not text:
        return ""
    return text if len(text) <= max_chars else text[:max_chars]
