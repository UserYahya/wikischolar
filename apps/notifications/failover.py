"""
What we remember about the main email service failing, so the backup service can take over cleanly.

When a backup service is switched on (Dashboard -> Email & SMS settings) and the main service
returns an error, the email is retried through the backup (providers/email.py). This module keeps
one small record in the cache:

* after a failure the main service "rests" for WS_EMAIL_FAILOVER_REST_MINUTES (default 10): emails
  that may use the backup go straight to it, instead of every registrant waiting for a blocked or
  timing-out service first (and instead of hammering a service that asked us to slow down);
* when the rest is over the main service is tried again, and one success ends the incident;
* the record is kept for a day so the dashboard can show what happened.

The cache is shared by all web workers (Redis or the database cache in production). If the cache
itself fails, every function here answers "not resting": the main service is simply tried first.
"""
import logging
import time
from datetime import datetime, timezone as dt_timezone

from django.conf import settings
from django.core.cache import cache
from django.db import transaction

logger = logging.getLogger("apps.notifications.email")

KEY = "ws:email:main_failure"
KEEP_SECONDS = 24 * 3600


def rest_seconds():
    return max(0, int(settings.WIKISCHOLAR["EMAIL_FAILOVER_REST_MINUTES"])) * 60


def _guarded(action, what):
    """Run one cache call; a cache outage must never stop email. Bulk messages are sent inside a
    database transaction, and with the database cache a failed query would leave that transaction
    unusable even though the error is caught here, so inside a transaction the call gets its own
    savepoint."""
    try:
        if transaction.get_connection().in_atomic_block:
            with transaction.atomic():
                return action()
        return action()
    except Exception:
        logger.exception("Email failover: could not %s the cache", what)
        return None


def _read():
    record = _guarded(lambda: cache.get(KEY), "read")
    return record if isinstance(record, dict) and "until" in record else None


def _write(record):
    _guarded(lambda: cache.set(KEY, record, KEEP_SECONDS), "write")


def look():
    """(resting, known) in one cache read: `resting` is True while the main service should be skipped
    (it failed less than the rest time ago); `known` is True when a failure is on record at all."""
    record = _read()
    return bool(record) and record["until"] > time.time(), bool(record)


def main_is_resting():
    return look()[0]


def main_failed(error):
    """The main service returned an error: start (or extend) its rest and remember why."""
    now = time.time()
    record = _read() or {}
    first = record.get("at") if record.get("until", 0) > now else None  # same incident: keep its start
    _write({"at": first or now, "last_at": now, "until": now + rest_seconds(), "error": str(error)[:300],
            "recovered_at": None})


def main_ok():
    """The main service sent an email: end the rest (if any) and note the recovery."""
    record = _read()
    if record and not record.get("recovered_at"):
        now = time.time()
        _write({**record, "until": min(record["until"], now), "recovered_at": now})


def clear():
    """Forget the record (e.g. after the main service's settings were changed)."""
    _guarded(lambda: cache.delete(KEY), "clear")


def status():
    """None, or what the dashboard shows about the last failure of the main service:
    {"resting": bool, "error": str, "at", "last_at", "until", "recovered_at": aware datetimes or None}."""
    record = _read()
    if not record:
        return None

    def when(ts):
        return datetime.fromtimestamp(ts, tz=dt_timezone.utc) if ts else None
    return {"resting": record["until"] > time.time(), "error": record.get("error", ""),
            "at": when(record.get("at")), "last_at": when(record.get("last_at")), "until": when(record["until"]),
            "recovered_at": when(record.get("recovered_at"))}
