"""
Time utilities with test override support.

Allows overriding datetime.now(timezone.utc) for testing.
Use set_now_override() in tests to simulate time passing.
"""

from datetime import datetime, timezone

_NOW_OVERRIDE: datetime | None = None


def now() -> datetime:
    """Return current UTC time, or override value if set."""
    if _NOW_OVERRIDE is not None:
        return _NOW_OVERRIDE
    return datetime.now(timezone.utc)


def set_now_override(dt: datetime | None) -> None:
    """Set override for now(). Pass None to clear override."""
    global _NOW_OVERRIDE
    _NOW_OVERRIDE = dt


def advance_now(minutes: float = 0, seconds: float = 0) -> datetime:
    """Advance the current now() by given minutes/seconds.
    Useful in tests: advance_now(minutes=5) then check behavior."""
    base = now()
    from datetime import timedelta
    return base + timedelta(minutes=minutes, seconds=seconds)
