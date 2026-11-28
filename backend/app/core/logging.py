"""Structured JSON logging with automatic scrubbing of private fields."""

from datetime import datetime, timezone
import json
import logging
import re
from typing import Any

SENSITIVE_KEYS = {
    "authorization",
    "cookie",
    "set-cookie",
    "description",
    "email",
    "lat",
    "lon",
    "lng",
    "location",
    "public_location",
    "object_key",
    "quarantine_key",
    "thumb_key",
    "token",
    "secret",
    "password",
    "push_token",
    "reporter_contact",
}

_STORAGE_PATH_RE = re.compile(r"(quarantine|sanitized|thumbs)/[A-Za-z0-9_./-]+")


def scrub_text(value: str) -> str:
    """Remove potential internal storage keys from log/error strings."""
    return _STORAGE_PATH_RE.sub("[REDACTED_STORAGE_KEY]", value)


def scrub_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Recursively mask private/sensitive fields before logging."""
    cleaned: dict[str, Any] = {}
    for key, val in data.items():
        if key.lower() in SENSITIVE_KEYS:
            cleaned[key] = "[REDACTED]"
        elif isinstance(val, dict):
            cleaned[key] = scrub_dict(val)
        elif isinstance(val, str):
            cleaned[key] = scrub_text(val)
        else:
            cleaned[key] = val
    return cleaned


class JsonFormatter(logging.Formatter):
    """Formats log records as single-line scrubbed JSON."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": scrub_text(record.getMessage()),
        }
        extra_fields = getattr(record, "extra_fields", None)
        if isinstance(extra_fields, dict):
            payload.update(scrub_dict(extra_fields))
        return json.dumps(payload, default=str)


def configure_logging() -> None:
    """Configure root civicfix logger."""
    root = logging.getLogger("civicfix")
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        root.addHandler(handler)
    root.setLevel(logging.INFO)
    root.propagate = False


def get_logger(name: str) -> logging.Logger:
    """Return a configured CivicFix logger."""
    configure_logging()
    return logging.getLogger(name)
