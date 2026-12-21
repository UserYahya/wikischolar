import json
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from apps.core import ratelimit, turnstile
from apps.core.utils import client_ip
from apps.notifications import services as notify

from . import bangla, services
from .choices import Gender, GuardianRelation, HeardFrom
from .forms import RegistrationForm
from .models import EmailVerification
from .validators import (GMAIL_RULES_MESSAGE, email_domain_exists, gmail_local_problem, impossible_email_domain,
                         suggest_email_domain)

SESSION_KEY = "ws_email_verifications"
MESSAGES = {
    "rate_limited": "Too many attempts. Please wait a while and try again.",
    "invalid_email": "Enter a valid email address.",
    "wrong_code": "That code doesn't match. Check it and try again.",
    "expired": "This code has expired. Send a new one.",
    "locked": "Too many wrong codes. Send a new one.",
    "not_found": "Verification session not found. Send a new code.",
    "email_not_verified": "Your email isn't verified, or the verification expired. Please verify again.",
    "send_failed": "We couldn't send the code. Check the email address and try again.",
    "email_taken": services.EMAIL_TAKEN_MESSAGE,
    "security_check": "The security check didn't pass or has expired. Please do it again.",
    "email_impossible": "This email address can't be right: check the part after @.",
    "invalid_gmail": GMAIL_RULES_MESSAGE,
    "email_domain_missing": "This email domain doesn't exist. Check the part after @.",
    "email_bounced": "Emails to this address bounce back: it may be mistyped or may not exist. "
                     "Check it, or use a different email address.",
    "inbox_full_wait": "Your inbox was full a moment ago. Please delete some emails, then try again in {time}. "
                       "Or use a different email address.",
    "inbox_still_full_wait": "Your inbox is still full. Please use a different email address now. Or delete "
                             "emails, empty the Trash, then try again in {time}.",
    "registration_closed": "Registration has closed, so the form can't be sent any more.",
    "not_open_yet": "Registration hasn't opened yet. Please come back when it opens.",
    "invite_used": "This registration link has expired or has already been used.",
    "inbox_full_blocked": "Your inbox was full every time we sent you a code, so we have stopped sending to this "
                          "address. Please use a different email address.",
}


def _json(request):
    try:
        return json.loads(request.body or b"{}")
    except ValueError:
        return {}


def _err(code, status=400, **extra):
    return JsonResponse({"error": code, "message": MESSAGES.get(code, code), **extra}, status=status)


@require_GET
@ensure_csrf_cookie
def register_page(request):
    from django.shortcuts import redirect
    from django.utils import timezone

    from .models import RegistrationInvite, RegistrationWindow
    window = RegistrationWindow.current()
    bad_invite = False
    if token := request.GET.get("invite", "").strip():  # a late-registration link: keep it in the session
        invite = RegistrationInvite.objects.filter(token=token).first()
        if invite and invite.usable():
            request.session[services.INVITE] = token
            return redirect("registration:register")
        bad_invite = True
    access = services.form_access(request)
    if access in ("before", "after"):
        return render(request, "registration/closed.html", {
            "message_html": services.window_message(window, access), "state": access, "bad_invite": bad_invite})
    if access == "open":
        services.note_form_opened(request)
    now = timezone.now()
    countdown = None
    close = window.close_time()
    if access == "open" and close and window.countdown_days and close - now <= timedelta(days=window.countdown_days):
        seconds = int((close - now).total_seconds())
        left_en, left_bn = services.time_left(seconds)
        from apps.core.utils import bn_datetime
        countdown = {"closes": timezone.localtime(close), "closes_bn": bn_datetime(close), "seconds": seconds,
                     "left_en": left_en, "left_bn": left_bn}
    test_until = services.test_mode_until(request) if access == "test" else None
    grace = services.grace_until(request, window) if access == "grace" else None
    return render(request, "registration/register.html", {
        "genders": bangla.with_bangla(Gender.choices, bangla.GENDERS),
        "relations": bangla.with_bangla(GuardianRelation.choices, bangla.RELATIONS),
        "classes": bangla.class_choices(), "heard_from": bangla.with_bangla(HeardFrom.choices, bangla.HEARD_FROM),
        "bangla_messages": bangla.MESSAGES,
        "otp_ttl": settings.WIKISCHOLAR["OTP_TTL_MINUTES"],
        "access": access, "countdown": countdown, "test_until": test_until,
        "window_date_format": services.WINDOW_DATE_FORMAT,
        "grace_seconds": int((grace - now).total_seconds()) if grace else 0,
    })


def _window_closed(request):
    """The JSON refusal when the form may not be used now (see services.form_access), else None."""
    from .models import RegistrationWindow
    access = services.form_access(request)
    if access in ("open", "test", "invite", "grace"):
        return None
    code = "not_open_yet" if access == "before" else "registration_closed"
    return _err(code, 403, message_html=services.window_message(RegistrationWindow.current(), access))


def _typo(email, count=False):
    """{typo_suggestion, suggested_email, message} when the domain looks mistyped, else {}."""
    suggestion = suggest_email_domain(email, count=count)
    if not suggestion:
        return {}
    local = email.rsplit("@", 1)[0]
    return {"typo_suggestion": suggestion, "suggested_email": f"{local}@{suggestion}",
            "message": f"Did you mean {local}@{suggestion}?"}


def _impossible(email, count=False):
    """{error, message, typo_suggestion, suggested_email, must_fix} for an address that can't be real
    ("gamil.com", "gmail.compaulbd"), else {}. The student can't keep it (no "Keep" button)."""
    suggestion = impossible_email_domain(email, count=count)
    if not suggestion:
        return {}
    local = email.rsplit("@", 1)[0]
    return {"error": "email_impossible", "message": MESSAGES["email_impossible"], "must_fix": True,
            "typo_suggestion": suggestion, "suggested_email": f"{local}@{suggestion}"}


@require_GET
def check_email(request):
    """Instant hint while the user types; sends nothing and stores nothing."""
    if closed := _window_closed(request):
        return closed
    email = request.GET.get("email", "").strip().lower()[:254]
    if bad := _impossible(email):
        return JsonResponse(bad)
    if problem := gmail_local_problem(email):
        return JsonResponse({"error": "invalid_gmail", "message": problem})
    return JsonResponse(_typo(email))


@require_POST
def send_otp(request):
    if closed := _window_closed(request):
        return closed
    data = _json(request)
    email = str(data.get("email", "")).strip().lower()
    # An address that can't be real is refused even after "Keep" (it would only bounce)
    if bad := _impossible(email, count=True):  # counted on the dashboard's rules page (only here, not while typing)
        return JsonResponse(bad, status=400)
    # Typos first: "name@gmailcom" is invalid, but the useful answer is the suggestion.
    if not data.get("confirm_typo") and (typo := _typo(email, count=True)):
        return JsonResponse(typo)
    try:
        validate_email(email)
        if not email.isascii():
            raise ValidationError("not ascii")
    except ValidationError:
        return _err("invalid_email")
    if gmail_local_problem(email):
        return _err("invalid_gmail")
    # Cloudflare Turnstile (when configured): a fresh token for every code sent
    if not turnstile.verify(str(data.get("turnstile_token", "")), client_ip(request)):
        return _err("security_check")
    ip = client_ip(request) or "unknown"
    if not (ratelimit.allow("otp_per_ip", ip) and ratelimit.allow("otp_per_email", email)):
        return _err("rate_limited", 429)
    # One email per student: refuse before sending a code (checked after the rate limit, so the
    # form can't be used to test many addresses quickly).
    if services.email_registered(email):
        return _err("email_taken", 409)
    # A made-up domain (no DNS record at all) would only bounce. Looked up after the rate limit.
    if not email_domain_exists(email.rsplit("@", 1)[1]):
        return _err("email_domain_missing")
    # A hard bounce earlier (usually a typo): don't send again, ask for the right address
    if sup := notify.suppression_for(email):
        if sup.reason.startswith(notify.INBOX_FULL_REASON):  # full again and again: on the bounced list
            return _err("inbox_full_blocked", 409)
        return _err("email_bounced", 409)
    # Inbox full a moment ago: sending again at once only bounces again, so wait (longer each time)
    wait, bounces = services.inbox_full_wait(email)
    if wait:
        return _err("inbox_full_wait" if bounces < 2 else "inbox_still_full_wait", 429, retry_after=wait,
                    tip=services.INBOX_FULL_TIP)
    ev, code, log = services.start_email_verification(email, request=request)
    if log.status == "failed":
        return _err("send_failed", 502)
    request.session[SESSION_KEY] = (request.session.get(SESSION_KEY, []) + [str(ev.id)])[-5:]
    resp = {"verification_id": str(ev.id), "expires_in_minutes": settings.WIKISCHOLAR["OTP_TTL_MINUTES"]}
    if settings.DEBUG and settings.WIKISCHOLAR["OTP_DEBUG_ECHO"]:
        resp["debug_code"] = code
    return JsonResponse(resp)


@require_GET
def code_email_status(request):
    """Whether the email carrying this verification's code bounced, so the code screen can say so
    instead of leaving the student waiting: {"state": "hard_bounce" | "soft_bounce" | "waiting",
    "message"}. An ID this browser wasn't given answers "waiting" and reveals nothing."""
    try:
        vid = str(uuid.UUID(request.GET.get("verification_id", "")))
    except ValueError:
        return JsonResponse({"state": "waiting"})
    if vid not in request.session.get(SESSION_KEY, []) and not services.pending_verification(vid):
        return JsonResponse({"state": "waiting"})
    ev = EmailVerification.objects.filter(pk=vid).first()
    state = services.code_email_state(ev) if ev else "waiting"
    resp = {"state": state}
    if state in services.CODE_BOUNCE_MESSAGES:
        resp["message"] = services.CODE_BOUNCE_MESSAGES[state]
    if state == "soft_bounce":
        resp["tip"] = services.INBOX_FULL_TIP
        sup = notify.suppression_for(ev.email)
        if sup and sup.reason.startswith(notify.INBOX_FULL_REASON):
            resp["message"], resp["retry_after"] = MESSAGES["inbox_full_blocked"], 0
        else:
            wait, bounces = services.inbox_full_wait(ev.email)
            resp["retry_after"] = wait
            if bounces >= 2:
                resp["message"] = services.INBOX_STILL_FULL_MESSAGE
    return JsonResponse(resp)


@require_POST
def verify_otp(request):
    if closed := _window_closed(request):
        return closed
    data = _json(request)
    vid, code = str(data.get("verification_id", "")), str(data.get("code", ""))
    try:
        vid = str(uuid.UUID(vid))
    except ValueError:
        return _err("not_found")
    # The ID is normally in this session (send_otp put it there). A browser that was closed and
    # reopened may have lost the session cookie (Facebook's in-app browser restarts while the student
    # copies the code from their email app); the form keeps the ID, so the right code still counts.
    # The ID is a random UUID only that browser was given, and wrong codes still lock it. Only a code
    # still waiting to be entered can be taken up this way: an already verified one says "verified"
    # without checking the code again, so another session must not be able to claim it.
    known = request.session.get(SESSION_KEY, [])
    if vid not in known and not services.pending_verification(vid):
        return _err("not_found")
    with transaction.atomic():
        ok, error = services.check_email_code(vid, code)
    if not ok:
        return _err(error)
    if vid not in known:
        request.session[SESSION_KEY] = (known + [vid])[-5:]
    return JsonResponse({"verified": True})


@require_POST
def submit(request):
    if closed := _window_closed(request):
        return closed
    if not ratelimit.allow("register_per_ip", client_ip(request) or "unknown"):
        return _err("rate_limited", 429)
    data = _json(request)
    # First: this browser verified exactly this email address. Only then is the form checked, so the
    # form's answers (e.g. "this email is already registered") can't be used to test other people's
    # addresses without a code from their inbox.
    if not services.verified_in_session(request.session.get(SESSION_KEY, []), data.get("verification_id"),
                                        data.get("email")):
        return _err("email_not_verified")
    form = RegistrationForm(data)
    if not form.is_valid():
        if "website" in form.errors:  # honeypot: pretend success, store nothing
            return JsonResponse({"error": "rejected"}, status=400)
        return JsonResponse({"error": "validation", "errors": form.errors}, status=400)
    try:
        student = services.register_student(form.cleaned_data, request=request)
    except ValueError as exc:
        return _err(str(exc))
    request.session[SESSION_KEY] = []
    return JsonResponse({"ok": True, "summary": services.summary(student)}, status=201)
