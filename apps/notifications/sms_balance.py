"""MiM SMS balance: read it regularly, warn before it runs out, and notice at once when it has.

On 9 Dec 2026 the balance ran out unnoticed and 400 confirmation SMS failed with "MiM SMS 216:
Insufficient Balance". Now:
* check() reads the balance (the worker calls it every minute; it asks MiM at most every 30 minutes) and
  keeps the reading in the cache, with a short history for the "about N SMS left" estimate;
* note_result() is told about every SMS sent: a balance failure marks SMS as out of balance straight away;
* status() is what the Overview and Email & SMS settings show;
* the Super Admins get an email when the balance is low, out, or about to expire (once per 6 hours each).
The threshold and the email switch are on SmsSettings (Dashboard -> Email & SMS settings).
"""
import logging
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.core.cache import cache
from django.utils import timezone

log = logging.getLogger(__name__)

STATE_KEY = "ws:sms_balance"              # the last reading (see check())
HISTORY_KEY = "ws:sms_balance_history"    # [(time, amount, SMS sent so far), ...] for the estimate
OUT_KEY = "ws:sms_out"                    # when the first "Insufficient Balance" failure happened
ALERTED_KEY = "ws:sms_alerted:{}"         # an alert email of this level was sent recently
CHECK_EVERY = timedelta(minutes=30)
ALERT_EVERY_SECONDS = 6 * 3600
EXPIRY_WARN_DAYS = 14
TTL = 14 * 24 * 3600
KEEP = 48                                 # readings kept (a day at one per 30 minutes)
MIN_SMS_FOR_ESTIMATE = 50
OUT_CLEARS_ABOVE = Decimal("10")          # a reading above this (Taka) means it was topped up
BALANCE_ERRORS = ("Insufficient Balance", "MiM SMS 216:")
OK_STATUSES = ("sent", "delivered")


def is_balance_error(error):
    return any(e in (error or "") for e in BALANCE_ERRORS)


def _settings():
    from .models import SmsSettings
    cfg = SmsSettings.active()
    return cfg if cfg and cfg.provider == SmsSettings.Provider.MIMSMS else None


def parse(text):
    """'9762.98 (valid until 10/12/2027)' -> (Decimal('9762.98'), date(2027, 12, 10)); (None, None) if unreadable."""
    m = re.match(r"\s*([0-9][0-9,]*(?:\.[0-9]+)?)", text or "")
    try:
        amount = Decimal(m.group(1).replace(",", "")) if m else None
    except InvalidOperation:
        amount = None
    expiry = None
    if e := re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", text or ""):
        try:
            expiry = date(int(e.group(3)), int(e.group(2)), int(e.group(1)))
        except ValueError:
            pass
    return amount, expiry


def _sms_sent():
    from .models import Channel, NotificationLog
    return NotificationLog.objects.filter(channel=Channel.SMS, status__in=OK_STATUSES).count()


def check(force=False, now=None):
    """Read the balance from MiM (at most every 30 minutes unless forced) and send any alert due.
    Returns the stored reading, or None when MiM SMS isn't the active SMS service."""
    cfg = _settings()
    if cfg is None:
        return None
    now = now or timezone.now()
    state = cache.get(STATE_KEY) or {}
    if not force and state.get("checked_at") and now - state["checked_at"] < CHECK_EVERY:
        return state
    provider = cfg.provider_instance()
    if not hasattr(provider, "balance"):
        return None
    try:
        ok, value = provider.balance()
    except Exception as exc:  # never let a balance check break the worker
        ok, value = False, f"Balance check failed: {exc}"
    amount, expiry = parse(value) if ok else (None, None)
    if ok and amount is None:
        ok, value = False, f"Couldn't read the balance from: {value}"[:300]
    state = {
        "checked_at": now, "ok": ok, "error": "" if ok else str(value)[:300],
        # a failed check keeps the last good reading
        "amount": amount if ok else state.get("amount"), "expiry": expiry if ok else state.get("expiry"),
        "read_at": now if ok else state.get("read_at"), "failures": 0 if ok else state.get("failures", 0) + 1,
    }
    cache.set(STATE_KEY, state, TTL)
    if ok:
        history = (cache.get(HISTORY_KEY) or [])[-(KEEP - 1):] + [(now, amount, _sms_sent())]
        cache.set(HISTORY_KEY, history, TTL)
        if amount > OUT_CLEARS_ABOVE:
            cache.delete(OUT_KEY)  # topped up
    _maybe_alert(cfg, now)
    return state


def note_result(log_row):
    """Called for every SMS sent (services._deliver). Never raises."""
    try:
        if log_row.status == "failed" and is_balance_error(log_row.error):
            if cache.add(OUT_KEY, timezone.now(), TTL):  # the first one: read the balance and alert now
                check(force=True)
        elif log_row.status in OK_STATUSES and cache.get(OUT_KEY):
            cache.delete(OUT_KEY)  # topped up: read the new balance now
            check(force=True)
    except Exception:
        log.exception("SMS balance bookkeeping failed")


def estimate(amount, history=None, per_day=None):
    """(cost per SMS, SMS left, days left at the last 7 days' pace); parts are None when unknown.
    Cost per SMS = the drop in balance / SMS sent between two readings with no top-up in between."""
    from .models import Channel, NotificationLog
    history = history if history is not None else (cache.get(HISTORY_KEY) or [])
    cost = sms_left = days = None
    if amount is not None and len(history) >= 2:
        newest = history[-1]
        oldest = newest
        for reading in reversed(history[:-1]):
            if reading[1] < oldest[1]:  # the balance went up after this reading: a top-up, stop here
                break
            oldest = reading
        sent, spent = newest[2] - oldest[2], oldest[1] - newest[1]
        if sent >= MIN_SMS_FOR_ESTIMATE and spent > 0:
            cost = spent / sent
            sms_left = int(amount / cost)
    if per_day is None:
        week = NotificationLog.objects.filter(channel=Channel.SMS, status__in=OK_STATUSES,
                                              created_at__gte=timezone.now() - timedelta(days=7)).count()
        per_day = week / 7
    if sms_left is not None and per_day:
        days = round(sms_left / per_day, 1)
    return cost, sms_left, days


def missed_confirmations():
    """Confirmation SMS that failed for lack of balance, to students (not archived) who haven't had an SMS
    since: neither a resend of it nor any later SMS."""
    from django.db.models import Exists, OuterRef, Q

    from .models import Channel, NotificationLog
    later = NotificationLog.objects.filter(channel=Channel.SMS, student_id=OuterRef("student_id"),
                                           status__in=OK_STATUSES, created_at__gt=OuterRef("created_at"))
    return (NotificationLog.objects
            .filter(channel=Channel.SMS, kind=NotificationLog.Kind.CONFIRMATION, status=NotificationLog.Status.FAILED,
                    student__is_deleted=False, student__is_test=False,
                    resend_of__isnull=True)  # a failed resend isn't another missed SMS: its original still counts
            .filter(Q(error__icontains=BALANCE_ERRORS[0]) | Q(error__contains=BALANCE_ERRORS[1]))
            .exclude(Exists(later)))


def status(now=None):
    """For the dashboard; None when MiM SMS isn't the active SMS service.
    level: ok, low, out, expiring, unknown (no reading yet, or checks keep failing)."""
    cfg = _settings()
    if cfg is None:
        return None
    now = now or timezone.now()
    state = cache.get(STATE_KEY) or {}
    out_since = cache.get(OUT_KEY)
    amount, expiry = state.get("amount"), state.get("expiry")
    expires_in = (expiry - timezone.localdate(now)).days if expiry else None
    if out_since:
        level = "out"
    elif amount is not None and amount < cfg.balance_alert_below:
        level = "low"
    elif expires_in is not None and expires_in <= EXPIRY_WARN_DAYS:
        level = "expiring"
    elif not state or state.get("failures", 0) >= 3:
        level = "unknown"
    else:
        level = "ok"
    cost, sms_left, days = estimate(amount)
    return {"level": level, "amount": amount, "expiry": expiry, "expires_in": expires_in,
            "checked_at": state.get("checked_at"), "read_at": state.get("read_at"), "error": state.get("error", ""),
            "out_since": out_since, "threshold": cfg.balance_alert_below, "email": cfg.balance_alert_email,
            "cost": cost, "sms_left": sms_left, "days": days, "missed": missed_confirmations().count()}


def _maybe_alert(cfg, now):
    st = status(now)
    if not st or st["level"] not in ("low", "out", "expiring") or not cfg.balance_alert_email:
        return
    if not cache.add(ALERTED_KEY.format(st["level"]), now.isoformat(), ALERT_EVERY_SECONDS):
        return  # already told within the last 6 hours
    subject, body = alert_text(st)
    from apps.core.models import Admin, Role

    from . import services
    from .models import NotificationLog
    for email in Admin.objects.filter(role=Role.SUPER_ADMIN, is_active=True, is_deleted=False) \
            .values_list("email", flat=True):
        services.send_transactional_email(NotificationLog.Kind.ALERT, email, subject, body)


def _taka(amount):
    return f"৳{amount:,.2f}" if amount is not None else "unknown"


def alert_text(st):
    """(subject, plain-text body) of the alert email."""
    from django.conf import settings
    when = lambda d: timezone.localtime(d).strftime("%-d %b %Y, %-I:%M %p") if d else "—"  # noqa: E731
    left = ""
    if st["sms_left"] is not None:
        left = f"That is about {st['sms_left']:,} SMS"
        left += f", about {st['days']} days at the last 7 days' pace." if st["days"] is not None else "."
    if st["level"] == "out":
        subject = "WikiScholar: SMS are not being sent (MiM SMS balance is empty)"
        lines = [f"MiM SMS has been refusing SMS for lack of balance since {when(st['out_since'])}.",
                 f"Balance at the last check: {_taka(st['amount'])}.",
                 f"Students who haven't had their registration SMS: {st['missed']}."]
        after = ("After topping up, open the dashboard Overview and click \"Resend them\" "
                 "to send their confirmation SMS.")
    elif st["level"] == "low":
        subject = f"WikiScholar: SMS balance is low ({_taka(st['amount'])})"
        lines = [f"The MiM SMS balance is {_taka(st['amount'])}, below the warning level of {_taka(st['threshold'])}.",
                 left]
        after = "Please top up before it runs out: registration confirmation SMS stop when it does."
    else:
        subject = f"WikiScholar: SMS balance expires on {st['expiry']:%-d %b %Y}"
        lines = [f"The MiM SMS balance of {_taka(st['amount'])} expires on {st['expiry']:%-d %b %Y} "
                 f"({st['expires_in']} days)."]
        after = "Top up or extend the validity in the MiM SMS panel before then."
    site = settings.WIKISCHOLAR.get("PUBLIC_URL", "")  # the registration site, where the dashboard is
    body = "\n\n".join(x for x in [
        "Hello,", *[x for x in lines if x], after, "Top up at https://www.mimsms.com (log in to the panel).",
        f"Email & SMS settings: {site.rstrip('/')}/dashboard/settings/email/" if site else "",
        f"(Checked {when(st['checked_at'])}. This warning is sent at most every 6 hours; change the level or "
        "turn the email off on Dashboard -> Email & SMS settings.)"] if x)
    return subject, body
