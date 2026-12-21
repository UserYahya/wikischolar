"""Public interface of the Registration module."""
import hashlib
import hmac
import logging
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import NamedTuple

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core import audit, ids
from apps.notifications import services as notify
from apps.notifications.models import Channel, NotificationLog
from apps.reference import services as reference

from . import emails
from .choices import FilledBy
from .models import PHONE_REGEX, EditHistory, EmailVerification, RegistrationWindow, Student
from .validators import normalize_phone

CFG = settings.WIKISCHOLAR
logger = logging.getLogger(__name__)


# ---- Email OTP -------------------------------------------------------------- #
EMAIL_TAKEN_MESSAGE = ("This email address is already registered for another student. "
                       "Please use a different email address.")


def email_registered(email):
    """True if an active (not archived) student already uses this email. Archived records free it."""
    return Student.objects.filter(email__iexact=(email or "").strip()).exists()


def _hash(code, verification_id):
    msg = f"{verification_id}:{code}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), msg, hashlib.sha256).hexdigest()


# ---- Registration window ----------------------------------------------------- #
# Whether the public form may be used now (Dashboard -> Registration window). The page and every API
# step ask form_access(request), so the window can't be skipped by calling the API directly.
FORM_STARTED = "ws_form_started"   # session: when this browser opened the form while it was open (grace)
TEST_UNTIL = "ws_test_until"       # session: an admin's test mode ends at this time (timestamp)
INVITE = "ws_invite"               # session: a late-registration invite token
TEST_MODE_MINUTES = 120


def test_mode_until(request):
    """When this admin's test mode ends (aware datetime), or None when it is off. Test mode needs the
    signed-in admin to still have the registration.test permission."""
    ts = request.session.get(TEST_UNTIL)
    user = getattr(request, "user", None)
    if not ts or not (user and user.is_authenticated and user.has_perm_code("registration.test")):
        return None
    until = datetime.fromtimestamp(ts, tz=dt_timezone.utc)
    return until if until > timezone.now() else None


def invite_for(request):
    from .models import RegistrationInvite
    token = request.session.get(INVITE)
    invite = RegistrationInvite.objects.filter(token=token).first() if token else None
    return invite if invite and invite.usable() else None


def grace_until(request, window=None, now=None):
    """End of the grace time for this browser (it opened the form before the close), or None."""
    window = window or RegistrationWindow.current()
    now = now or timezone.now()
    close, started = window.close_time(), request.session.get(FORM_STARTED)
    if not close or not started or window.state(now) != "after":
        return None
    started = datetime.fromtimestamp(started, tz=dt_timezone.utc)
    end = close + timedelta(minutes=window.grace_minutes)
    return end if started < close and now < end else None


def form_access(request):
    """"open", "test", "invite", "grace", "before" or "after"."""
    window = RegistrationWindow.current()
    if test_mode_until(request):
        return "test"
    state = window.state()
    if state == "open":
        return "open"
    if invite_for(request):
        return "invite"
    if state == "after" and grace_until(request, window):
        return "grace"
    return state


def note_form_opened(request):
    """The form page was shown while open: remember it (once), for the grace time after the close."""
    if not request.session.get(FORM_STARTED):
        request.session[FORM_STARTED] = timezone.now().timestamp()


# One way to write the closing time and the time left, on the form and on the dashboard alike.
WINDOW_DATE_FORMAT = "D j M Y, g:i A"      # Django template date format: "Sat 12 Dec 2026, 11:59 PM"
WINDOW_STRFTIME = "%a %-d %b %Y, %-I:%M %p"  # the same, for Python


def time_left(seconds):
    """(English, Bangla) words for a time left, to the minute and never rounded up:
    "2 days 8 hours", "8 hours 12 minutes", "12 minutes", "less than a minute"; Bangla with Bangla digits
    ("২ দিন ৮ ঘণ্টা")."""
    seconds = max(0, int(seconds))
    days, rest = divmod(seconds, 86400)
    hours, minutes = rest // 3600, rest % 3600 // 60

    def en(n, word):
        return f"{n} {word}{'' if n == 1 else 's'}"
    if days:
        parts = [(days, "day", "দিন"), (hours, "hour", "ঘণ্টা")]
    elif hours:
        parts = [(hours, "hour", "ঘণ্টা"), (minutes, "minute", "মিনিট")]
    elif minutes:
        parts = [(minutes, "minute", "মিনিট")]
    else:
        return "less than a minute", "এক মিনিটেরও কম"
    from apps.core.utils import to_bn_digits
    parts = [p for p in parts if p[0]] or parts[:1]
    return " ".join(en(n, w) for n, w, _ in parts), " ".join(f"{to_bn_digits(n)} {b}" for n, _, b in parts)


def window_message(window, which):
    """The admin's message for "before" or "after", cleaned, with {opens} / {closes} filled in (English)
    and {opens_bn} / {closes_bn} (Bangla: "শনিবার, ১২ ডিসেম্বর ২০২৬, রাত ১১:৫৯")."""
    from django.utils.html import escape

    from apps.core.richtext import clean
    from apps.core.utils import bn_datetime
    from .window_defaults import DEFAULT_AFTER, DEFAULT_BEFORE
    html = (window.before_message_html if which == "before" else window.after_message_html) or (
        DEFAULT_BEFORE if which == "before" else DEFAULT_AFTER)

    def fmt(d):
        return escape(timezone.localtime(d).strftime(WINDOW_STRFTIME)) if d else ""
    def fmt_bn(d):
        return escape(bn_datetime(d)) if d else ""
    opens, closes = window.opens_at, window.close_time()
    return (clean(html).replace("{opens_bn}", fmt_bn(opens)).replace("{closes_bn}", fmt_bn(closes))
            .replace("{opens}", fmt(opens)).replace("{closes}", fmt(closes)))


def start_email_verification(email, *, request):
    from apps.core.utils import client_ip
    EmailVerification.objects.filter(email=email, status=EmailVerification.Status.PENDING).update(
        status=EmailVerification.Status.SUPERSEDED)
    code = f"{secrets.randbelow(1_000_000):06d}"
    ev = EmailVerification(email=email, ip_address=client_ip(request),
                           expires_at=timezone.now() + timedelta(minutes=CFG["OTP_TTL_MINUTES"]))
    ev.id = uuid.uuid4()
    ev.code_hash = _hash(code, ev.id)
    ev.save()
    log = notify.send_system_email(emails.OTP, NotificationLog.Kind.OTP, email,
                                   {"code": code, "minutes": CFG["OTP_TTL_MINUTES"], "email": email},
                                   subject_prefix="[TEST] " if form_access(request) == "test" else "")
    return ev, code, log


# ---- Verification codes the receiving server blocked ------------------------------ #
# Gmail sometimes refuses mail from the main service (Postmark) for a while ("suspicious", an ISP block).
# The main service had already accepted the email, so the failover never saw a failure: the block
# arrives later by webhook and marks the log failed with "Blocked: ...". The student is still waiting
# on the form, so a new code for the same verification goes out through the backup service.
BLOCKED_CODE_WINDOW = timedelta(minutes=15)   # blocks reported later than this are not acted on
BLOCKED_CODE_MIN_LEFT = timedelta(minutes=2)  # too close to expiry: the student will ask for a new code


def retry_blocked_codes(now):
    """Resend, through the backup service, each verification code that was blocked when the main
    service sent it (run by send_queued every minute). Returns the number sent."""
    blocked = (NotificationLog.objects
               .filter(channel=Channel.EMAIL, kind=NotificationLog.Kind.OTP, status=NotificationLog.Status.FAILED,
                       provider="django-mail", error__startswith="Blocked:", resends__isnull=True,
                       created_at__gte=now - BLOCKED_CODE_WINDOW)
               .order_by("created_at"))
    sent = 0
    for log in blocked:
        with transaction.atomic():
            log = NotificationLog.objects.select_for_update().filter(pk=log.pk).first()
            if log is None or log.resends.exists():  # another worker got there first
                continue
            newer = NotificationLog.objects.filter(channel=Channel.EMAIL, kind=NotificationLog.Kind.OTP,
                                                   destination=log.destination, created_at__gt=log.created_at)
            if newer.exists():  # the student already asked for another code
                continue
            ev = (EmailVerification.objects.select_for_update()
                  .filter(email=log.destination, status=EmailVerification.Status.PENDING,
                          expires_at__gt=now + BLOCKED_CODE_MIN_LEFT).order_by("-created_at").first())
            if ev is None:
                continue
            # A new code on the same verification: the open form keeps working with its ID. The old
            # code never arrived, so nothing the student holds stops working.
            code = f"{secrets.randbelow(1_000_000):06d}"
            ev.code_hash = _hash(code, ev.id)
            ev.save(update_fields=["code_hash"])
            minutes = max(1, int((ev.expires_at - now).total_seconds() // 60))
            new = notify.send_system_email(emails.OTP, NotificationLog.Kind.OTP, log.destination,
                                           {"code": code, "minutes": minutes, "email": log.destination},
                                           resend_of=log, via_backup=True)
            if new.status == NotificationLog.Status.SENT:
                sent += 1
            else:
                logger.warning("Blocked verification code for log %s not resent: %s", log.pk, new.error)
    return sent


# ---- Did the code email bounce? (shown on the code screen) -------------------------- #
# Postmark reports a bounce about a minute after sending. Only bounces the student can act on are
# shown, in plain words: never the server's technical reply. An ISP block is not shown: the code is
# resent through the backup (retry_blocked_codes) and the student just waits for it.
CODE_BOUNCE_MESSAGES = {
    "hard_bounce": "We couldn't send your code: this email address doesn't exist. Please check the spelling, or use a different email address.",
    "soft_bounce": ("Your email inbox is full, so our code could not reach you. Please delete some old emails first, "
                    "then try again. Or use a different email address."),
}
INBOX_FULL_TIP = ("Open Gmail, delete old emails you don't need, then empty the Trash. Your photos and videos in "
                  "Google Photos use the same space, so deleting some of them also helps.")
# After an inbox-full bounce the same address waits before a new code: students were pressing "send"
# again straight away, and the full inbox bounced it again (up to 7 times). Each further bounce waits
# longer (4, 15, then 60 minutes by default), counted from the bounce report; after 5 the address goes
# on the bounced list (notifications.services.inbox_full_check). Settings: Dashboard -> Bounced emails.
INBOX_STILL_FULL_MESSAGE = ("Your email inbox is still full, so our code could not reach you again. Please use a "
                            "different email address. Or delete emails, empty the Trash, then try again later.")


def inbox_full_wait(email):
    """(seconds this address must still wait after its last inbox-full bounce, how many such bounces)."""
    from apps.notifications.models import InboxFullSettings
    rule = InboxFullSettings.current()
    bounces = notify.inbox_full_bounces(email, rule.within_hours)
    if not bounces:
        return 0, 0
    last = bounces[-1]
    since = (timezone.now() - (last.status_updated_at or last.created_at)).total_seconds()
    return max(0, int(rule.wait_minutes(len(bounces)) * 60 - since)), len(bounces)


def code_email_state(ev):
    """"hard_bounce", "soft_bounce" or "waiting" for the email that carried this verification's code."""
    log = (NotificationLog.objects
           .filter(channel=Channel.EMAIL, kind=NotificationLog.Kind.OTP, destination=ev.email,
                   created_at__gte=ev.created_at)
           .order_by("created_at").first())
    while log is not None and (newer := log.resends.order_by("-created_at").first()) is not None:
        log = newer  # a resend (e.g. through the backup) is what the student waits for now
    if log is None:
        return "waiting"
    if log.status == NotificationLog.Status.BOUNCED:
        return "hard_bounce"
    if log.status == NotificationLog.Status.FAILED and log.error.startswith("SoftBounce:"):
        return "soft_bounce"
    return "waiting"


def check_email_code(verification_id, code):
    """Returns (ok, error_code)."""
    ev = EmailVerification.objects.select_for_update().filter(pk=verification_id).first()
    if ev is None:
        return False, "not_found"
    if ev.status == EmailVerification.Status.VERIFIED:
        return True, ""
    if ev.status != EmailVerification.Status.PENDING:
        return False, ev.status
    if ev.is_expired:
        return False, "expired"
    ev.attempts += 1
    if hmac.compare_digest(ev.code_hash, _hash(code.strip(), ev.id)):
        ev.status, ev.verified_at = EmailVerification.Status.VERIFIED, timezone.now()
        ev.save(update_fields=["status", "verified_at", "attempts"])
        return True, ""
    if ev.attempts >= CFG["OTP_MAX_ATTEMPTS"]:
        ev.status = EmailVerification.Status.LOCKED
    ev.save(update_fields=["status", "attempts"])
    return False, "locked" if ev.status == EmailVerification.Status.LOCKED else "wrong_code"


def pending_verification(verification_id):
    """True when this code was sent and is still waiting to be entered."""
    return EmailVerification.objects.filter(pk=verification_id, status=EmailVerification.Status.PENDING).exists()


def verified_in_session(session_ids, verification_id, email):
    """True when `verification_id` was given to this browser (it is in `session_ids`) and verified
    `email` recently enough to register with it. Nothing is locked: register_student checks again."""
    try:
        vid = str(uuid.UUID(str(verification_id or "")))
    except ValueError:
        return False
    if vid not in session_ids:
        return False
    window = timezone.now() - timedelta(minutes=CFG["OTP_VERIFIED_WINDOW_MINUTES"])
    return EmailVerification.objects.filter(pk=vid, email=str(email or "").strip().lower(),
                                            status=EmailVerification.Status.VERIFIED, verified_at__gte=window).exists()


def usable_verification(verification_id, email):
    window = timezone.now() - timedelta(minutes=CFG["OTP_VERIFIED_WINDOW_MINUTES"])
    return (EmailVerification.objects.select_for_update()
            .filter(pk=verification_id, email=email, status=EmailVerification.Status.VERIFIED,
                    verified_at__gte=window).first())


# ---- Registration ---------------------------------------------------------- #
@transaction.atomic
def register_student(data, *, request):
    """`data` is RegistrationForm.cleaned_data. Raises ValueError('email_not_verified')."""
    from apps.core.utils import client_ip
    ev = usable_verification(data["verification_id"], data["email"])
    if ev is None:
        raise ValueError("email_not_verified")

    access = form_access(request)
    invite = None
    if access == "invite":  # a late-registration link: count the use (it may have just run out)
        from .models import RegistrationInvite
        invite = RegistrationInvite.objects.select_for_update().filter(token=request.session.get(INVITE)).first()
        if not invite or not invite.usable():
            raise ValueError("registration_closed")
        invite.uses += 1
        invite.save(update_fields=["uses"])
    elif access not in ("open", "test", "grace"):
        raise ValueError("registration_closed" if access == "after" else "not_open_yet")
    is_test = access == "test"

    school, how = reference.resolve_school(thana=data["thana"], typed_text=data["school_name"],
                                           school_id=data.get("school_id"))
    now = timezone.now()
    student = Student.objects.create(
        is_test=is_test, invite=invite,
        wikischolar_id=ids.next_test_id() if is_test else ids.next_wikischolar_id(),
        student_name=data["student_name"], gender=data["gender"],
        guardian_name=data["guardian_name"], guardian_relation=data["guardian_relation"],
        guardian_relation_other=data["guardian_relation_other"],
        district=data["district"], thana=data["thana"], school=school,
        school_name_as_entered=data["school_name"], school_resolution=how,
        current_class=data["current_class"], class_roll=data["class_roll"], student_id_sid=data["student_id_sid"],
        section=data["section"], heard_from=data["heard_from"],
        phone=data["phone"], email=data["email"], email_verified_at=ev.verified_at,
        policy_consent_at=now, policy_version=CFG["POLICY_VERSION"], updates_opt_in=data["updates_opt_in"],
        photo_consent=bool(data.get("photo_consent")), photo_consent_at=now if data.get("photo_consent") else None,
        filled_by=FilledBy.GUARDIAN if data.get("guardian_declaration") else FilledBy.STUDENT,
        guardian_declared_at=now if data.get("guardian_declaration") else None,
        source_ip=client_ip(request),
    )
    ev.status, ev.used_at, ev.student = EmailVerification.Status.USED, now, student
    ev.save(update_fields=["status", "used_at", "student"])
    audit.record("student.registered", request=request, actor_type="public", entity=student,
                 meta={"school_resolution": how, "school_id": school.pk, "filled_by": student.filled_by,
                       "access": access, **({"invite": invite.pk} if invite else {})})
    # After commit, as two independent callbacks: a failing SMS never stops the email, or the other way round.
    transaction.on_commit(lambda: send_confirmation(student), robust=True)
    if not is_test:  # a test registration gets its email (marked [TEST]) but no SMS
        transaction.on_commit(lambda: send_confirmation_sms(student), robust=True)
    return student


def summary(student):
    region = student.region
    return {
        "wikischolar_id": student.wikischolar_id,
        "student_name": student.student_name,
        "gender": student.get_gender_display(),
        "guardian": f"{student.guardian_name} ({student.guardian_relation_label})",
        "district": student.district.name,
        "region": region.name if region else "",
        "thana": student.thana.display_name,  # with its group heading, if it has a custom one
        "school": student.school.name,
        "school_pending": student.school.verification_status == "pending",
        "current_class": student.get_current_class_display(),
        "class_roll": student.class_roll,
        "student_id_sid": student.student_id_sid,
        "section": student.section,
        "heard_from": student.get_heard_from_display(),
        "phone": student.phone,
        "email": student.email,
        "filled_by": student.get_filled_by_display(),
        "registered_on": timezone.localtime(student.created_at).strftime("%d/%m/%Y"),
    }


def send_confirmation(student, resend_of=None):
    return notify.send_system_email(emails.CONFIRMATION, NotificationLog.Kind.CONFIRMATION, student.email,
                                    emails.confirmation_values(summary(student)), student=student,
                                    resend_of=resend_of, subject_prefix="[TEST] " if student.is_test else "")


# ---- Confirmation emails that didn't arrive ----------------------------------- #
# A confirmation email that wasn't delivered (rejected when sending, or reported later as a temporary
# bounce or a block by the receiving server, e.g. Gmail) is sent again after each of these waits,
# counted from the last failure: 4 retries over about a day and a half. A hard bounce (the address
# doesn't exist) is never retried: an admin fixes the address, then sends it again from the dashboard.
CONFIRMATION_RETRY_WAITS = (timedelta(minutes=30), timedelta(hours=2), timedelta(hours=8), timedelta(hours=24))
_CONFIRMATIONS = dict(channel=Channel.EMAIL, kind=NotificationLog.Kind.CONFIRMATION)
_RETRY_WINDOW = timedelta(days=3)  # failures older than this are past every wait


class ConfirmationIncident(NamedTuple):
    """One confirmation email that didn't arrive, with every try since (first, ..., latest)."""
    tries: list          # NotificationLog rows, oldest first
    state: str           # "retrying", "sent_on_retry", "gave_up", "hard_bounce", "archived"
    next_try_at: object  # when the next automatic try is due ("retrying" only), else None

    @property
    def first(self):
        return self.tries[0]

    @property
    def latest(self):
        return self.tries[-1]

    @property
    def student(self):
        return self.first.student

    @property
    def last_error(self):
        return next((t.error for t in reversed(self.tries) if t.error), "")


def _incident_state(tries, now):
    latest, student = tries[-1], tries[0].student
    if student is None or student.is_deleted:
        return "archived", None
    if latest.status in (NotificationLog.Status.SENT, NotificationLog.Status.DELIVERED, NotificationLog.Status.QUEUED):
        return "sent_on_retry", None
    if latest.status == NotificationLog.Status.BOUNCED or notify.suppression_for(student.email):
        return "hard_bounce", None
    if len(tries) > len(CONFIRMATION_RETRY_WAITS):
        return "gave_up", None
    return "retrying", (latest.status_updated_at or latest.created_at) + CONFIRMATION_RETRY_WAITS[len(tries) - 1]


def confirmation_incidents(since, now=None):
    """Confirmation emails first sent since `since` that weren't delivered, newest first, each with its retries."""
    now = now or timezone.now()
    # Only failures and their retries: the thousands that went out fine aren't read.
    logs = list(NotificationLog.objects.filter(**_CONFIRMATIONS, created_at__gte=since)
                .filter(Q(status__in=NotificationLog.NOT_DELIVERED) | Q(resend_of__isnull=False) | Q(resends__isnull=False))
                .distinct().select_related("student").order_by("created_at"))
    by_parent = {l.resend_of_id: l for l in logs if l.resend_of_id}
    incidents = []
    for log in logs:
        if log.resend_of_id or not (log.status in NotificationLog.NOT_DELIVERED or log.pk in by_parent):
            continue
        tries = [log]
        while tries[-1].pk in by_parent:
            tries.append(by_parent[tries[-1].pk])
        state, next_at = _incident_state(tries, now)
        incidents.append(ConfirmationIncident(tries, state, next_at))
    incidents.sort(key=lambda i: i.first.created_at, reverse=True)
    return incidents


def resend_confirmation(log, *, request=None):
    """Send the confirmation again as a retry of `log`, to the student's current address (an admin may
    have fixed it). None if there is nothing to do: `log` was already retried, the student is archived,
    or the address hard-bounced."""
    with transaction.atomic():
        log = NotificationLog.objects.select_for_update().filter(pk=log.pk, **_CONFIRMATIONS).first()
        if log is None or log.resends.exists():
            return None
        student = Student.objects.filter(pk=log.student_id).first()  # archived students are left out
        if student is None or notify.suppression_for(student.email):
            return None
        new = send_confirmation(student, resend_of=log)
    if request is not None:
        audit.record("messages.confirmation_resent", request=request, entity=student,
                     meta={"to": new.destination, "status": new.status, "retry_of": log.pk})
    return new


def retry_confirmations(now):
    """Send again every confirmation email whose wait is over (run by send_queued every minute)."""
    sent = 0
    for incident in confirmation_incidents(now - _RETRY_WINDOW, now):
        if incident.state == "retrying" and incident.next_try_at <= now:
            if resend_confirmation(incident.latest) is not None:
                sent += 1
    return sent


# One SMS segment: 160 characters, plain (GSM) letters only. A single non-GSM character (Bangla,
# curly quotes…) makes the whole SMS Unicode, where one segment holds only 70.
SMS_LIMIT = 160


def confirmation_sms_text(student):
    """The registration SMS: success, the WikiScholar ID, a reminder that exam announcements come by
    email, and where to send questions (no name: names vary in length and may need Unicode)."""
    text = (f"WikiScholar registration successful. Your ID: {student.wikischolar_id}. "
            "Check your email regularly for exam announcements.")
    with_contact = f"{text} Questions? Email {CFG['CONTACT_EMAIL']}"
    # An unusually long WS_CONTACT_EMAIL loses the contact part, never the ID or the reminder.
    return with_contact if len(with_contact) <= SMS_LIMIT else text


def send_confirmation_sms(student):
    notify.send_transactional_sms(NotificationLog.Kind.CONFIRMATION, student.phone,
                                  confirmation_sms_text(student), student=student)


RESEND_LOCK = "ws:sms_resend_lock"


def resend_missed_confirmation_sms(*, request=None, seconds=60):
    """Send the confirmation SMS again to students whose SMS failed because the MiM SMS balance ran out
    (notifications.sms_balance), to their current phone. Each new log points at the failed one. Stops at the
    first failure (the balance is still empty) and after `seconds` (a web request can't run for ever; click
    again for the rest). Returns {"sent", "failed", "skipped", "left"}, or None if a resend is already running."""
    import time

    from django.core.cache import cache

    from apps.notifications import sms_balance
    if not cache.add(RESEND_LOCK, 1, seconds + 60):
        return None
    sent = failed = skipped = 0
    try:
        start = time.monotonic()
        for log in sms_balance.missed_confirmations().order_by("created_at"):
            if time.monotonic() - start > seconds:
                break
            student = Student.objects.filter(pk=log.student_id).first()
            if student is None:  # archived meanwhile
                skipped += 1
                continue
            new = notify.send_transactional_sms(NotificationLog.Kind.CONFIRMATION, student.phone,
                                                confirmation_sms_text(student), student=student, resend_of=log)
            if new.status in sms_balance.OK_STATUSES:
                sent += 1
            else:
                failed += 1
                break
    finally:
        cache.delete(RESEND_LOCK)
    left = sms_balance.missed_confirmations().count()
    audit.record("messages.confirmation_sms_resent", request=request, entity_type="notification_logs",
                 meta={"reason": "MiM SMS balance ran out", "sent": sent, "failed": failed, "skipped": skipped,
                       "left": left})
    return {"sent": sent, "failed": failed, "skipped": skipped, "left": left}


# ---- Admin edits (every change → edit_history + audit_logs) ------------------ #
EDITABLE_FIELDS = ["student_name", "gender", "guardian_name", "guardian_relation",
                   "guardian_relation_other", "district", "thana", "school", "current_class", "class_roll",
                   "student_id_sid", "section", "phone", "email", "updates_opt_in", "photo_consent"]

# How each editable field is named in the change notice sent to the student.
FIELD_LABELS = {
    "student_name": "Name", "gender": "Gender", "guardian_name": "Guardian's name",
    "guardian_relation": "Guardian's relation", "guardian_relation_other": "Guardian's relation",
    "district": "District", "thana": "Thana / Upazila", "school": "School", "current_class": "Class",
    "class_roll": "Class roll", "student_id_sid": "Student ID", "section": "Section", "phone": "Phone",
    "email": "Email", "updates_opt_in": "Email updates", "photo_consent": "Photos at offline events allowed",
}


class Change(NamedTuple):
    """One changed field, with its old and new value as the student would read them."""
    field: str
    label: str
    old: str
    new: str


def _value(student, field):
    v = getattr(student, field)
    return v.pk if hasattr(v, "pk") else v


def _shown(student, field):
    """A field's value in words: names instead of IDs, labels instead of codes, Yes/No."""
    if field in ("guardian_relation", "guardian_relation_other"):
        return student.guardian_relation_label  # "Father", or what was typed for "other"
    value = getattr(student, field)
    if field == "thana":
        value = value.display_name
    elif hasattr(value, "pk"):
        value = value.name
    elif isinstance(value, bool):
        value = "Yes" if value else "No"
    elif hasattr(student, f"get_{field}_display"):
        value = getattr(student, f"get_{field}_display")()
    return str(value) if value not in ("", None) else "not given"


@transaction.atomic
def update_student(student, changes, *, request, reason=""):
    """Apply an admin's edits. Returns the list of Change (empty if nothing changed)."""
    student = Student.objects.select_for_update().get(pk=student.pk)
    fields = [f for f in EDITABLE_FIELDS
              if f in changes and _value(student, f) != getattr(changes[f], "pk", changes[f])]
    if not fields:
        return []
    old_shown = {f: _shown(student, f) for f in fields}  # before any change: one field's words can use another
    change_set, before, after, rows = uuid.uuid4(), {}, {}, []
    for field in fields:
        old, new = _value(student, field), changes[field]
        new_cmp = getattr(new, "pk", new)
        before[field], after[field] = old, new_cmp
        rows.append(EditHistory(student=student, change_set=change_set, field_name=field, old_value=old,
                                new_value=new_cmp, reason=reason, changed_by=request.user))
        setattr(student, field, new)
        if field == "school":
            student.school_resolution = Student.SchoolResolution.ADMIN
        if field == "photo_consent":  # e.g. a guardian gives or withdraws photo permission later
            student.photo_consent_at = timezone.now() if new else None
    student.save()
    EditHistory.objects.bulk_create(rows)
    audit.record("student.updated", request=request, entity=student, before=before, after=after,
                 meta={"change_set": str(change_set), "reason": reason})
    return [Change(f, FIELD_LABELS[f], old_shown[f], _shown(student, f)) for f in fields]


def send_change_notice(student, changes, *, request):
    """Email the student what an admin changed (the "Registration details changed" system email), to the
    address now saved. Call it after update_student() has committed. Returns the NotificationLog, or None
    if the email could not even be attempted (e.g. saved email settings that can't be read)."""
    student = Student.objects.select_related("district__region", "thana", "school").get(pk=student.pk)
    # Changing the relation to "other" changes two fields that read as one line ("Guardian's relation").
    rows = list(dict.fromkeys((c.label, c.old, c.new) for c in changes))
    try:
        log = notify.send_system_email(emails.CHANGED, NotificationLog.Kind.CHANGE, student.email,
                                       emails.change_values(summary(student), rows), student=student)
    except Exception:
        logger.exception("Change notice for %s not sent", student.wikischolar_id)
        log = None
    audit.record("student.notified", request=request, entity=student,
                 meta={"to": student.email, "fields": [c.field for c in changes],
                       "status": log.status if log else NotificationLog.Status.FAILED,
                       "error": log.error if log else "not attempted (see the server log)"})
    return log


def reassign_school(*, from_school, to_school, request, reason):
    """Used by the Reference module's merge tool (through this interface only)."""
    moved = []
    change_set = uuid.uuid4()
    rows = []
    for s in Student.all_objects.select_for_update().filter(school=from_school):
        rows.append(EditHistory(student=s, change_set=change_set, field_name="school", old_value=from_school.pk,
                                new_value=to_school.pk, reason=reason, changed_by=request.user))
        moved.append(s.wikischolar_id)
    Student.all_objects.filter(school=from_school).update(school=to_school, updated_at=timezone.now())
    EditHistory.objects.bulk_create(rows)
    return moved


@transaction.atomic
def archive_student(student, *, request, reason=""):
    student.soft_delete(by=request.user)
    audit.record("student.archived", request=request, entity=student, meta={"reason": reason})


@transaction.atomic
def restore_student(student, *, request):
    student.restore()
    audit.record("student.restored", request=request, entity=student)


def students_by_wikischolar_id(ids):
    """Read-only lookup for other modules (exams): registered students by WikiScholar ID, with the
    district, region and school loaded. Archived records are left out."""
    return list(Student.objects.filter(wikischolar_id__in=list(ids)).select_related("district__region", "school"))


def students_by_ids(ids):
    """For other modules (exams): live students by primary key, as a queryset (for example to hand
    to notifications.create_batch). Archived records are left out."""
    return Student.objects.filter(pk__in=ids)


def student_ids_by_contact(*, phone="", email=""):
    """For other modules (exam attendance, when a student forgot the ID): primary keys of the live
    students registered with exactly this guardian phone number or this email address. None when
    what was given is not a whole phone number or email address; nothing is looked up then."""
    if email:
        email = email.strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            return None
        return list(Student.objects.filter(email__iexact=email).values_list("pk", flat=True))
    number = normalize_phone(phone)
    if not re.fullmatch(PHONE_REGEX, number):
        return None
    return list(Student.objects.filter(phone=number).values_list("pk", flat=True))
