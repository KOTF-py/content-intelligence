"""Time helpers for CSIP.

The database schema currently uses SQLAlchemy ``DateTime`` columns without
timezone metadata. Keep writes as naive UTC until a dedicated migration moves
those columns to timezone-aware timestamps.
"""

from datetime import UTC, datetime


def utc_now() -> datetime:
    """Return the current time as naive UTC for existing DateTime columns."""
    return datetime.now(UTC).replace(tzinfo=None)


def parse_content_datetime(value: str | None, *, sitemap: bool = False) -> datetime | None:
    """Normalize external timestamps to the UTC convention of the page tables."""
    if not value or not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        if not sitemap:
            return None
        try:
            return datetime.strptime(value[:10], "%Y-%m-%d")
        except ValueError:
            return None
    if parsed.tzinfo is not None:
        try:
            return parsed.astimezone(UTC).replace(tzinfo=None)
        except OverflowError:
            return None
    return parsed
