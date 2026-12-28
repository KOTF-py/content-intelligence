"""Structured logging configuration for API and worker processes."""

from __future__ import annotations

import json
import logging
import sys
import time
from datetime import UTC, datetime
from typing import Any, Literal

_RESERVED_RECORD_ATTRS = set(logging.LogRecord(
    name="",
    level=0,
    pathname="",
    lineno=0,
    msg="",
    args=(),
    exc_info=None,
).__dict__) | {"asctime", "message"}


class JsonLogFormatter(logging.Formatter):
    """Format log records as compact JSON for production log collectors."""

    def format(self, record: logging.LogRecord) -> str:
        record.message = record.getMessage()
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC)
            .isoformat()
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.message,
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
        }
        if record.exc_info:
            exc_type = record.exc_info[0]
            payload["exception"] = {
                "type": exc_type.__name__ if exc_type else "Exception",
                "module": exc_type.__module__ if exc_type else None,
            }
        for key, value in record.__dict__.items():
            if key in _RESERVED_RECORD_ATTRS or key.startswith("_"):
                continue
            payload[key] = _json_safe(value)
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def _json_safe(value: Any) -> Any:
    try:
        json.dumps(value)
        return value
    except TypeError:
        return str(value)


def _resolve_level(debug: bool, log_level: str | None) -> int:
    if log_level:
        return getattr(logging, log_level.upper())
    return logging.DEBUG if debug else logging.INFO


def configure_logging(
    *,
    debug: bool,
    log_format: Literal["json", "text"] = "json",
    log_level: str | None = None,
    force: bool = False,
) -> None:
    """Configure root logging once for app and worker entrypoints."""

    level = _resolve_level(debug, log_level)
    if log_format == "json":
        formatter: logging.Formatter = JsonLogFormatter()
    else:
        formatter = logging.Formatter(
            "%(asctime)s %(levelname)s [%(name)s] %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%SZ",
        )
        formatter.converter = time.gmtime

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    handler.setLevel(level)

    root = logging.getLogger()
    if force or not root.handlers:
        root.handlers = [handler]
    else:
        for existing in root.handlers:
            existing.setFormatter(formatter)
            existing.setLevel(level)
    root.setLevel(level)
    logging.captureWarnings(True)
