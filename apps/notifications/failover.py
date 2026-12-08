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


# ---------------------------------------------------------------------------------------------------
# Cooldown after repeated blocks by the receiving servers.
#
# A block (e.g. Gmail: "Blocked from this ISP") is reported by the Postmark webhook a moment after the
# main service accepted the email, so the rest above never sees it. Instead, each reported block is
# counted (note_block): when the receiving provider (gmail, yahoo, microsoft or the domain itself) blocks
# `blocks` times within `window_minutes`, emails to that provider skip the main service for
# `cooldown_minutes` and go through the backup (cooling_for, used by providers/email.py). When several
# providers are cooling down at once, or the blocks of all providers together reach `all_blocks`, the
# main service is skipped for every address ("*"). Only blocks of emails created after the previous
# cooldown ended count, so late reports for emails sent earlier never extend or restart a cooldown.
# Settings: EmailCooldownSettings (Dashboard -> Email & SMS settings).
# ---------------------------------------------------------------------------------------------------
COOL_KEY = "ws:email:cooldown:"
GROUPS_KEY = "ws:email:cooldown_groups"
ALL = "*"
GROUP_NAMES = {"gmail": "Gmail", "yahoo": "Yahoo", "microsoft": "Outlook / Hotmail", ALL: "All providers"}


def mail_group(address):
    """The receiving provider of an address: gmail, yahoo, microsoft, or the domain itself."""
    domain = str(address).rsplit("@", 1)[-1].strip().lower()
    first = domain.split(".", 1)[0]
    if domain in ("gmail.com", "googlemail.com"):
        return "gmail"
    if first == "yahoo" or domain == "ymail.com":
        return "yahoo"
    if first in ("outlook", "hotmail", "live") or domain == "msn.com":
        return "microsoft"
    return domain


def group_name(group):
    return GROUP_NAMES.get(group, group)


def _cool_read(group):
    record = _guarded(lambda: cache.get(COOL_KEY + group), "read")
    return record if isinstance(record, dict) else None


def _cool_write(group, record):
    _guarded(lambda: cache.set(COOL_KEY + group, record, KEEP_SECONDS), "write")
    # written every time, so the list lives as long as the newest record (it expired a day after the
    # first cooldown when it was only written for a new group, and the dashboard lost every cooldown)
    groups = _guarded(lambda: cache.get(GROUPS_KEY), "read") or []
    _guarded(lambda: cache.set(GROUPS_KEY, groups if group in groups else [*groups, group], KEEP_SECONDS), "write")


def _groups():
    """The groups that may have a cooldown record: the stored list plus the named providers (in case the
    list was lost), each once."""
    stored = _guarded(lambda: cache.get(GROUPS_KEY), "read") or []
    return list(dict.fromkeys([*stored, *GROUP_NAMES]))


def _cooling(record, now):
    return bool(record) and record.get("until", 0) > now


def cooling_for(address):
    """The cooldown record that sends this address to the backup now (all providers first), or None."""
    now = time.time()
    for group in (ALL, mail_group(address)):
        record = _cool_read(group)
        if _cooling(record, now):
            return {**record, "group": group}
    return None


def backup_failed(group):
    """The backup failed during this cooldown too: shown on the dashboard."""
    record = _cool_read(group)
    if record:
        _cool_write(group, {**record, "backup_failed_at": time.time()})


def _start(group, rule, blocks, first_at, now):
    until = now + rule.cooldown_minutes * 60
    _cool_write(group, {"at": now, "until": until, "count_from": until, "blocks": blocks, "first_at": first_at,
                        "ended_at": None, "backup_failed_at": None})
    logger.warning("Email cooldown started for %s: %s blocks in %s min; the backup sends until %s",
                   group_name(group), blocks, rule.window_minutes, datetime.fromtimestamp(until))
    from apps.core import audit
    from apps.core.models import AuditLog
    audit.record("messages.email_cooldown_started", entity_type="email_settings", entity_id=group,
                 actor_type=AuditLog.ActorType.SYSTEM,
                 meta={"provider": group_name(group), "blocks": blocks, "minutes": rule.cooldown_minutes})


def note_block(log):
    """The webhook reported that a receiving server blocked an email the main service sent: count the
    recent blocks and start a cooldown when there are enough."""
    from django.utils import timezone
    from datetime import timedelta

    from .models import EmailCooldownSettings, EmailSettings, NotificationLog
    rule = EmailCooldownSettings.current()
    if not rule.enabled or EmailSettings.backup() is None:
        return
    now = time.time()
    group = mail_group(log.destination)
    since = timezone.now() - timedelta(minutes=rule.window_minutes)
    recent = list(NotificationLog.objects.filter(
        channel="email", provider="django-mail", status=NotificationLog.Status.FAILED,
        error__startswith="Blocked:", status_updated_at__gte=since).values_list("destination", "created_at"))

    def counted(rows, record):
        start = (record or {}).get("count_from") or 0
        return [created for _, created in rows if created.timestamp() > start]

    record = _cool_read(group)
    if not _cooling(record, now):
        mine = counted([r for r in recent if mail_group(r[0]) == group], record)
        if len(mine) >= rule.blocks:
            _start(group, rule, len(mine), min(mine).timestamp(), now)

    everyone = _cool_read(ALL)
    if _cooling(everyone, now):
        return
    cooling = [g for g in _groups() if g != ALL and _cooling(_cool_read(g), now)]
    # a block counts for "all providers" only if it also counts for its own provider (no late reports)
    starts = {}
    for address, _ in recent:
        g = mail_group(address)
        if g not in starts:
            starts[g] = (_cool_read(g) or {}).get("count_from") or 0
    total = counted([r for r in recent if r[1].timestamp() > starts[mail_group(r[0])]], everyone)
    if len(cooling) >= rule.all_providers_at or len(total) >= rule.all_blocks:
        _start(ALL, rule, len(total), min(total).timestamp() if total else now, now)


def cooldowns():
    """For the dashboard: the cooldowns of the last day, newest first, with aware datetimes."""
    now = time.time()

    def when(ts):
        return datetime.fromtimestamp(ts, tz=dt_timezone.utc) if ts else None
    rows = []
    for group in _groups():
        r = _cool_read(group)
        if r and r.get("at"):
            rows.append({"group": group, "name": group_name(group), "active": _cooling(r, now),
                         "blocks": r.get("blocks"), "at": when(r["at"]), "until": when(r["until"]),
                         "first_at": when(r.get("first_at")), "ended_at": when(r.get("ended_at")),
                         "backup_failed_at": when(r.get("backup_failed_at"))})
    return sorted(rows, key=lambda r: (not r["active"], -r["at"].timestamp()))


def end_cooldown(group):
    """An admin ends a cooldown now: the main service is used again and only new blocks count."""
    record = _cool_read(group)
    if record:
        now = time.time()
        _cool_write(group, {**record, "until": min(record["until"], now), "count_from": now, "ended_at": now})
