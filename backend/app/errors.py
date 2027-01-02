"""Application exception types with a defined HTTP mapping (see main.py error handlers)."""

from __future__ import annotations


class NotReadyError(RuntimeError):
    """Start-up has not yet produced data that a request needs (scenario not loaded, forecasts not generated).

    Mapped to 503 NOT_READY. Any other RuntimeError is a defect and is mapped to 500 INTERNAL_ERROR (audit finding F-05).
    Subclasses RuntimeError so existing `except RuntimeError` callers keep working.
    """
