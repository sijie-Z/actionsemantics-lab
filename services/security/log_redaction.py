"""Log-record redaction for run-scoped capabilities and database URLs (Gate 6).

The run proxy URL carries a run-scoped capability in its query string. It is a
credential: access logs, error logs and component logs must never persist it in
clear text. The control plane installs a logging record factory at import time
so every record is redacted before any handler formats it, regardless of which
logger or handler produced it.
"""

from __future__ import annotations

import logging
import re
from typing import Any

_PATTERNS = (
    (re.compile(r"(asl_proxy_token=)[^&\s\"']+"), r"\1[redacted]"),
    (re.compile(r"(asl_component_token=)[^&\s\"']+"), r"\1[redacted]"),
    (re.compile(r"(ASL_[A-Z0-9_]*TOKEN=)[^\s\"']+"), r"\1[redacted]"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE), r"\1[redacted]"),
    (re.compile(r"(postgresql(?:\+\w+)?://[^:/@\s]+:)[^@\s]+@"), r"\1[redacted]@"),
)

_installed = False
_previous_factory: Any = None


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _redact_argument(value: Any) -> Any:
    return redact(value) if isinstance(value, str) else value


def _redacting_factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
    record = _previous_factory(*args, **kwargs)
    if record.args:
        # Format first: a secret may be assembled across arguments, and a
        # template such as "asl_component_token=%s" would lose its placeholder
        # if the template itself were redacted. The formatted string is
        # exactly what the handler would emit, so redacting it is sufficient.
        try:
            formatted = record.getMessage()
        except Exception:  # noqa: BLE001 - malformed records still get per-arg redaction
            formatted = None
        if formatted is not None:
            record.msg = redact(formatted)
            record.args = ()
            return record
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_redact_argument(item) for item in record.args)
        elif isinstance(record.args, dict):
            record.args = {key: _redact_argument(item) for key, item in record.args.items()}
        return record
    if isinstance(record.msg, str):
        record.msg = redact(record.msg)
    return record


def install() -> None:
    """Install the redacting record factory once for this process."""
    global _installed, _previous_factory
    if _installed:
        return
    _previous_factory = logging.getLogRecordFactory()
    logging.setLogRecordFactory(_redacting_factory)
    _installed = True


install()
