from __future__ import annotations

import json
import logging
import re
from typing import Any

SENSITIVE_KEYS = {
    "authorization",
    "auth_token",
    "token",
    "secret",
    "password",
    "api_key",
    "birth_date",
    "contact_phone",
    "phone",
    "ssn",
    "email",
}


def redact_sensitive(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if key.casefold() in SENSITIVE_KEYS else redact_sensitive(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_sensitive(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_sensitive(item) for item in value)
    if isinstance(value, str):
        return re.sub(r"(?i)bearer\s+[a-z0-9._~-]+", "Bearer [REDACTED]", value)
    return value


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        try:
            message = json.dumps(redact_sensitive(json.loads(message)), sort_keys=True)
        except (json.JSONDecodeError, TypeError):
            message = redact_sensitive(message)
        record.msg = message
        record.args = ()
        return True
