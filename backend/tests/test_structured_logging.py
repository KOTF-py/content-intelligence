import json
import logging
import sys

import pytest

from config import Settings
from utils.logging_config import JsonLogFormatter, configure_logging


def test_json_log_formatter_emits_structured_fields_and_extra_context():
    record = logging.LogRecord(
        name="csip.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=12,
        msg="Project %s indexed",
        args=("proj-1",),
        exc_info=None,
    )
    record.project_id = "proj-1"
    record.page_count = 3

    payload = json.loads(JsonLogFormatter().format(record))

    assert payload["level"] == "INFO"
    assert payload["logger"] == "csip.test"
    assert payload["message"] == "Project proj-1 indexed"
    assert payload["project_id"] == "proj-1"
    assert payload["page_count"] == 3
    assert payload["timestamp"].endswith("Z")


def test_json_log_formatter_reports_exception_type_without_exception_message():
    try:
        raise ValueError("secret-token-123")
    except ValueError:
        record = logging.LogRecord(
            name="csip.test",
            level=logging.ERROR,
            pathname=__file__,
            lineno=25,
            msg="Task failed",
            args=(),
            exc_info=sys.exc_info(),
        )

    line = JsonLogFormatter().format(record)
    payload = json.loads(line)

    assert payload["exception"] == {"type": "ValueError", "module": "builtins"}
    assert "secret-token-123" not in line


def test_configure_logging_installs_json_or_text_formatter():
    root = logging.getLogger()
    old_handlers = root.handlers[:]
    old_level = root.level
    try:
        configure_logging(debug=False, log_format="json", log_level="WARNING", force=True)
        assert root.level == logging.WARNING
        assert len(root.handlers) == 1
        assert isinstance(root.handlers[0].formatter, JsonLogFormatter)

        configure_logging(debug=True, log_format="text", force=True)
        assert root.level == logging.DEBUG
        assert not isinstance(root.handlers[0].formatter, JsonLogFormatter)
    finally:
        root.handlers = old_handlers
        root.setLevel(old_level)


def test_settings_reject_invalid_log_level():
    with pytest.raises(ValueError, match="CSIP_LOG_LEVEL"):
        Settings(debug=True, log_level="VERBOSE")
