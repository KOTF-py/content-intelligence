from datetime import UTC, datetime

from utils.time import utc_now


def test_utc_now_returns_naive_utc_timestamp():
    before = datetime.now(UTC).replace(tzinfo=None)

    value = utc_now()

    after = datetime.now(UTC).replace(tzinfo=None)
    assert value.tzinfo is None
    assert before <= value <= after
