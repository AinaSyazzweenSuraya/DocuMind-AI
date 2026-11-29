"""Structured JSON logging to stdout (design 14.5).

Document content is never logged: values of the keys in REDACTED_KEYS are
replaced with "<redacted>", including inside nested dicts and lists.
"""
import json
import logging as _logging
import sys
from datetime import datetime, timezone
from typing import Any

REDACTED_KEYS = frozenset(
    {
        "extracted_text",
        "extracted_json",
        "raw_output",
        "chunk_text",
        "question",
        "answer",
        "prompt",
        "content",
        "corrected_json",
    }
)
REDACTED = "<redacted>"
LOGGER_NAME = "documind"
_HANDLER_MARK = "_documind_json_handler"


def redact(value: Any) -> Any:
    """Return a copy of value with sensitive keys replaced, recursively."""
    if isinstance(value, dict):
        return {
            k: (REDACTED if isinstance(k, str) and k in REDACTED_KEYS else redact(v))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value


class JsonFormatter(_logging.Formatter):
    def format(self, record: _logging.LogRecord) -> str:
        fields = redact(getattr(record, "fields", {}) or {})
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": record.getMessage(),
            "fields": fields,
        }
        return json.dumps(payload, default=str, ensure_ascii=False)


class _StdoutHandler(_logging.StreamHandler):
    """Writes to the current sys.stdout (resolved at emit time)."""

    def __init__(self) -> None:
        super().__init__(sys.stdout)

    @property
    def stream(self):  # type: ignore[override]
        return sys.stdout

    @stream.setter
    def stream(self, value) -> None:
        pass


def configure_logging(level: str | int = "INFO") -> None:
    """Install one JSON stdout handler on the 'documind' logger. Idempotent."""
    logger = _logging.getLogger(LOGGER_NAME)
    if isinstance(level, str):
        level = _logging.getLevelName(level.upper())
        if not isinstance(level, int):
            level = _logging.INFO
    logger.setLevel(level)
    logger.propagate = False
    if not any(getattr(h, _HANDLER_MARK, False) for h in logger.handlers):
        handler = _StdoutHandler()
        handler.setFormatter(JsonFormatter())
        setattr(handler, _HANDLER_MARK, True)
        logger.addHandler(handler)


def log_event(name: str, level: str = "info", **fields: Any) -> None:
    """Log a structured event; sensitive field values are redacted."""
    lvl = _logging.getLevelName(level.upper())
    if not isinstance(lvl, int):
        lvl = _logging.INFO
    _logging.getLogger(LOGGER_NAME).log(lvl, name, extra={"fields": redact(fields)})
