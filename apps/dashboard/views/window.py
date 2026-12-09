"""Dashboard -> Registration window: when the public form is open, the messages shown when it isn't,
the form's test mode, test registrations and late-registration invite links."""
import secrets
from datetime import timedelta

from django.contrib import messages
from django.db import models, transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core import audit
from apps.core.permissions import require_perm
from apps.notifications.models import NotificationLog
from apps.registration import services as reg
from apps.registration.models import EditHistory, EmailVerification, RegistrationInvite, RegistrationWindow, Student

from ..forms import RegistrationInviteForm, RegistrationWindowForm


def _status(window, now=None):
    """Plain words for the status card and the Overview."""
    now = now or timezone.now()
    state, close = window.state(now), window.close_time()
    left = None
    if state == "open" and close:
        d = close - now
        left = f"{d.days} day{'s' if d.days != 1 else ''} {d.seconds // 3600} h" if d.days else \
            f"{d.seconds // 3600} h {d.seconds % 3600 // 60} min"
    after = Student.objects.filter(created_at__gte=close).count() if state == "after" and close else 0
    return {"state": state, "opens": window.opens_at, "closes": close, "left": left, "override": window.override,
            "after_close": after}


def window_status():
    """For the Overview: None when no window is set (always open, as before)."""
    w = RegistrationWindow.current()
    if not (w.opens_at or w.closes_at or w.override != RegistrationWindow.Override.AUTO):
        return None
    return _status(w)


@require_perm("students.view")
def registration_window(request):
    window = RegistrationWindow.objects.filter(pk=1).first() or RegistrationWindow(pk=1)
    can_edit = request.user.has_perm_code("settings.manage")
    before = window.audit_view()
    old_override = window.override
    form = RegistrationWindowForm(request.POST if request.method == "POST" and can_edit else None, instance=window)
    if form.is_bound and form.is_valid():
        obj = form.save(commit=False)
        if obj.override == RegistrationWindow.Override.CLOSED and old_override != obj.override:
            obj.override_closed_at = timezone.now()  # the grace time counts from now
        elif obj.override != RegistrationWindow.Override.CLOSED:
            obj.override_closed_at = None
        obj.updated_by, obj.updated_at = request.user, timezone.now()
        obj.save()
        audit.record("registration.window_changed", request=request, entity=obj, before=before,
                     after=obj.audit_view())
        messages.success(request, "Registration window saved.")
        return redirect("dashboard:registration_window")
    invites = RegistrationInvite.objects.select_related("created_by")[:100]
    return render(request, "dashboard/registration_window.html", {
        "form": form, "window": window, "status": _status(window), "can_edit": can_edit,
        "can_test": request.user.has_perm_code("registration.test"),
        "test_until": reg.test_mode_until(request), "tests": Student.all_objects.filter(is_test=True).count(),
        "invites": invites, "invite_form": RegistrationInviteForm(),
        "public_url": request.build_absolute_uri("/"),
    })


@require_POST
@require_perm("students.view")
def registration_window_preview(request):
    """The closed page as students will see it, with the (unsaved) message from the form."""
    which = "before" if request.POST.get("which") == "before" else "after"
    window = RegistrationWindow.objects.filter(pk=1).first() or RegistrationWindow(pk=1)
    form = RegistrationWindowForm(request.POST, instance=window)
    form.is_valid()  # fills cleaned_data (messages cleaned) even if another field has an error
    draft = RegistrationWindow(pk=1, opens_at=form.cleaned_data.get("opens_at") or window.opens_at,
                               closes_at=form.cleaned_data.get("closes_at") or window.closes_at,
                               before_message_html=form.cleaned_data.get("before_message_html", ""),
                               after_message_html=form.cleaned_data.get("after_message_html", ""))
    return render(request, "registration/closed.html", {
        "message_html": reg.window_message(draft, which), "state": which, "preview": True})


# ---- Test mode ---------------------------------------------------------------------------------- #
@require_POST
@require_perm("registration.test")
def test_mode_start(request):
    until = timezone.now() + timedelta(minutes=reg.TEST_MODE_MINUTES)
    request.session[reg.TEST_UNTIL] = until.timestamp()
    audit.record("registration.test_mode_started", request=request, entity_type="registration_window",
                 entity_id="1", meta={"until": until.isoformat()})
    return redirect("registration:register")


def test_mode_stop(request):
    """Ends this browser's test mode (from the banner on the form, or the dashboard)."""
    if request.session.pop(reg.TEST_UNTIL, None) and request.user.is_authenticated:
        audit.record("registration.test_mode_ended", request=request, entity_type="registration_window", entity_id="1")
    if request.user.is_authenticated and request.user.has_perm_code("students.view"):
        messages.success(request, "Test mode ended.")
        return redirect("dashboard:registration_window")
    return redirect("registration:register")


@require_perm("registration.test")
def test_registrations(request):
    rows = Student.all_objects.filter(is_test=True).select_related("district", "school").order_by("-created_at")
    return render(request, "dashboard/test_registrations.html", {
        "rows": rows[:500], "total": rows.count(), "test_until": reg.test_mode_until(request),
        "can_delete": request.user.has_perm_code("students.delete")})


@require_POST
@require_perm("students.delete")
def test_registrations_delete(request):
    """Deletes every test registration for good, with its emails, verifications and edit history. The only
    hard delete of students: they never counted (see registration.models.StudentManager)."""
    with transaction.atomic():
        ids = list(Student.all_objects.filter(is_test=True).values_list("pk", flat=True))
        wsids = list(Student.all_objects.filter(pk__in=ids).values_list("wikischolar_id", flat=True))
        logs = NotificationLog.objects.filter(student_id__in=ids)
        NotificationLog.objects.filter(resend_of__in=logs).exclude(student_id__in=ids).update(resend_of=None)
        models.QuerySet.delete(logs)
        EmailVerification.objects.filter(student_id__in=ids).update(student=None)
        models.QuerySet.delete(EditHistory.objects.filter(student_id__in=ids))
        models.QuerySet.delete(Student.all_objects.filter(pk__in=ids))
        audit.record("registration.test_registrations_deleted", request=request, entity_type="students",
                     meta={"count": len(ids), "ids": wsids[:200]})
    messages.success(request, f"Deleted {len(ids)} test registration{'s' if len(ids) != 1 else ''}.")
    return redirect("dashboard:test_registrations")


# ---- Late-registration invite links --------------------------------------------------------------- #
@require_POST
@require_perm("settings.manage")
def invite_create(request):
    form = RegistrationInviteForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Fill in who the link is for, how long it lasts and how many registrations it allows.")
        return redirect(reverse("dashboard:registration_window") + "#invites")
    d = form.cleaned_data
    invite = RegistrationInvite.objects.create(
        token=secrets.token_urlsafe(24), note=d["note"], max_uses=d["max_uses"],
        expires_at=timezone.now() + timedelta(hours=d["hours"]), created_by=request.user)
    audit.record("registration.invite_created", request=request, entity=invite,
                 meta={"note": invite.note, "max_uses": invite.max_uses, "expires_at": invite.expires_at.isoformat()})
    link = request.build_absolute_uri("/") + f"?invite={invite.token}"
    messages.success(request, f"Invite link created. Send this to the student: {link}")
    return redirect(reverse("dashboard:registration_window") + "#invites")


@require_POST
@require_perm("settings.manage")
def invite_revoke(request, pk):
    invite = RegistrationInvite.objects.filter(pk=pk).first()
    if invite is None:
        raise Http404
    if not invite.revoked_at:
        invite.revoked_at = timezone.now()
        invite.save(update_fields=["revoked_at"])
        audit.record("registration.invite_revoked", request=request, entity=invite, meta={"note": invite.note})
    messages.success(request, "Invite link revoked.")
    return redirect(reverse("dashboard:registration_window") + "#invites")
