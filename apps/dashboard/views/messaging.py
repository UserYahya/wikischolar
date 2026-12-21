import csv
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.db.models import Q
from django.http import Http404, StreamingHttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core import audit
from apps.core.permissions import require_perm
from apps.core.utils import csv_row
from apps.notifications import csv_batch
from apps.notifications import services as notify
from apps.notifications.models import Channel, EmailSuppression, InboxFullSettings, NotificationLog
from apps.registration import services as registration

from .. import filters
from apps.registration import validators
from apps.registration.models import EmailDomainRule

from ..forms import ComposeForm, EmailDomainRuleForm, InboxFullForm, SmsCsvForm
from ._util import paginate

# Recipient filter on a batch page: a delivery status, or "not_delivered" (failed + bounced).
NOT_DELIVERED = "not_delivered"


def _get_batch(code):
    batch = notify.get_batch(code)
    if not batch:
        raise Http404
    return batch


def _batch_url(batch, keep_sending=False):
    return reverse("dashboard:batch", kwargs={"code": batch.batch_code}) + ("?continue=1" if keep_sending else "")


def _report(request, batch, remaining):
    """One flash message with what happened, plus the first provider error if anything failed."""
    stats = notify.batch_stats(batch)
    sent = stats["sent"] + stats["delivered"]
    text = f"“{batch.label}” ({batch.batch_code}): {sent} sent"
    if stats["not_delivered"]:
        text += f", {stats['not_delivered']} failed"
    if remaining:
        text += f", {remaining} still to send (sending continues on this page)"
    (messages.warning if stats["not_delivered"] else messages.success)(request, text + ".")
    if stats["not_delivered"]:
        error = (batch.logs.filter(status__in=NotificationLog.NOT_DELIVERED).exclude(error="")
                 .values_list("error", flat=True).first())
        if error:
            hint = ""
            if "535" in error or "uthentication" in error or "401" in error:
                hint = (" The email provider refused the login: check the username and password / key on "
                        "Email & SMS settings (for Brevo SMTP use the SMTP login and an SMTP key; for the Brevo API "
                        "an API key), then send a test email.")
            messages.error(request, f"Provider error: {error}{hint}")


def _start_sending(request, batch, count):
    """Small batches start sending in this request (and continue from the batch page); large ones are left
    for the send_queued job."""
    if count <= settings.WIKISCHOLAR["INLINE_DISPATCH_MAX"]:
        remaining = notify.dispatch_batch(batch, time_limit=settings.WIKISCHOLAR["INLINE_DISPATCH_SECONDS"])
        _report(request, batch, remaining)
        return redirect(_batch_url(batch, keep_sending=bool(remaining)))
    messages.success(request, f"“{batch.label}” ({batch.batch_code}) queued for {count} recipients. "
                              "The send_queued job delivers it; you can also send it from this page.")
    return redirect(_batch_url(batch))


@require_perm("messages.view")
def batch_list(request):
    f = {"q": request.GET.get("q", "").strip(), "channel": request.GET.get("channel", ""),
         "problems": request.GET.get("problems") == "1"}
    if f["channel"] not in Channel.values:
        f["channel"] = ""
    return render(request, "dashboard/batches.html", {
        "batches": notify.find_batches(q=f["q"], channel=f["channel"], problems=f["problems"]), "f": f,
        "channels": Channel.choices, "perms_send": request.user.has_perm_code("messages.send")})


@require_perm("messages.send")
def compose(request):
    source = request.POST if request.method == "POST" else request.GET
    p = filters.params_from(source)
    base = filters.apply(p)
    form = ComposeForm(request.POST or None, initial={"channel": Channel.EMAIL, "opted_in_only": True})
    if request.method == "POST":
        channel, opted = request.POST.get("channel") or Channel.EMAIL, request.POST.get("opted_in_only") == "on"
    else:
        channel, opted = request.GET.get("channel") or Channel.EMAIL, request.GET.get("opted_in_only", "1") != "0"
    if channel not in Channel.values:
        channel = Channel.EMAIL
    recipients = base.filter(updates_opt_in=True) if (channel == Channel.EMAIL and opted) else base
    count = recipients.count()
    if request.method == "POST" and form.is_valid():
        if form.cleaned_data["confirm_count"] != count:
            messages.error(request, f"The recipient count changed to {count}. Review and send again.")
        elif count == 0:
            messages.error(request, "No recipients match this filter.")
        else:
            d = form.cleaned_data
            batch = notify.create_batch(channel=d["channel"], students=recipients, body=d["body"],
                                        subject=d.get("subject", ""), name=d["name"],
                                        filter_snapshot=filters.snapshot(p),
                                        opted_in_only=d["channel"] == Channel.EMAIL and d["opted_in_only"],
                                        request=request)
            return _start_sending(request, batch, count)
    return render(request, "dashboard/compose.html", {
        "form": form, "p": p, "hidden": [(k, v) for k, vals in filters.snapshot(p).items()
                                         for v in (vals if isinstance(vals, list) else [vals])],
        "count": count, "total_in_filter": base.count(), "channel": channel, "opted": opted,
        "filter_summary": filters.describe(filters.snapshot(p)),
    })


CSV_SESSION_KEY = "sms_csv_token"  # the session holds only this token; the file itself waits in the cache
CSV_CACHE_SECONDS = 2 * 60 * 60
OLD_CSV_SESSION_KEY = "sms_csv_upload"  # before Dec 2026 the whole file sat in the (database) session


def _csv_upload(request):
    """The file this admin uploaded and hasn't sent yet: {"text", "file"}, or None."""
    token = request.session.get(CSV_SESSION_KEY)
    upload = cache.get(f"sms_csv_upload:{token}") if token else None
    if upload and upload.get("user") == request.user.pk:
        return upload
    return None


def _keep_csv_upload(request, text, file_name):
    _drop_csv_upload(request)
    token = secrets.token_urlsafe(24)
    cache.set(f"sms_csv_upload:{token}", {"text": text, "file": file_name, "user": request.user.pk},
              CSV_CACHE_SECONDS)
    request.session[CSV_SESSION_KEY] = token
    return {"text": text, "file": file_name}


def _drop_csv_upload(request):
    token = request.session.pop(CSV_SESSION_KEY, None)
    if token:
        cache.delete(f"sms_csv_upload:{token}")


@require_perm("messages.send")
def sms_from_csv(request):
    """Upload one sheet tab as CSV, write the message with {Column heading} placeholders, preview, then send.

    * The file waits in the cache for 2 hours under a random token kept in the session, never in the
      database (it holds students' details).
    * Send only works for exactly the file, message and recipients that were previewed (fingerprint +
      recipients hash), and only once: a lock in the cache stops a double click or a second tab from
      sending it twice, and a file and message already sent need "Send again anyway".
    * Sending to the file's phone numbers instead of the students' records is for Super Admins only and
      needs its own tick when numbers differ."""
    request.session.pop(OLD_CSV_SESSION_KEY, None)
    upload = _csv_upload(request)
    op = request.POST.get("op", "")
    if request.method == "POST" and op == "clear":
        _drop_csv_upload(request)
        return redirect("dashboard:sms_from_csv")
    can_override = request.user.has_perm_code("settings.manage")
    form = SmsCsvForm(request.POST or None, request.FILES or None)
    ctx = {"form": form, "max_mb": csv_batch.MAX_BYTES // (1024 * 1024), "can_override": can_override}
    if request.method == "POST" and form.is_valid():
        d, new_file = form.cleaned_data, request.FILES.get("file")
        phone_from_csv = d["phone_from_csv"] and can_override
        try:
            if d["phone_from_csv"] and not can_override:
                raise csv_batch.CsvBatchError("Only a Super Admin can send to the file's phone numbers.")
            if new_file:
                text = csv_batch.decode(new_file.read(csv_batch.MAX_BYTES + 1))
                csv_batch.read(text)  # a file that can't be read is never kept
                upload = _keep_csv_upload(request, text, new_file.name)
            elif not upload:
                raise csv_batch.CsvBatchError("Choose the CSV file (an upload is kept for 2 hours).")
            prepared = csv_batch.prepare(upload["text"], d["body"], phone_from_csv=phone_from_csv)
        except csv_batch.CsvBatchError as exc:
            ctx["file_error"] = str(exc)
        else:
            fp = csv_batch.fingerprint(upload["text"], d["body"].strip(), phone_from_csv)
            who = prepared.recipients_hash()
            earlier = list(csv_batch.earlier_batches(fp)[:5])
            ctx.update(prepared=prepared, fingerprint=fp, recipients_hash=who, earlier=earlier,
                       samples=prepared.to_review())
            if op == "send":
                problem = ""
                if new_file or d["fingerprint"] != fp or d["confirm_count"] != len(prepared.recipients) \
                        or request.POST.get("recipients_hash") != who:
                    problem = ("The file, the message or the recipients changed since the preview. "
                               "Check the preview below and send again.")
                elif earlier and request.POST.get("send_again") != "on":
                    problem = (f"This file and message were already sent as {earlier[0].batch_code}. "
                               "Tick “Send again anyway” if you really mean to send it again.")
                elif prepared.phone_overrides and request.POST.get("confirm_phones") != "on":
                    problem = (f"Tick the box to confirm sending to the {prepared.phone_overrides} phone "
                               "number(s) from the file that differ from the students' records.")
                if problem:
                    messages.error(request, problem)
                else:
                    # One send per file + message (+ the batch it repeats): a double click or a second tab
                    # arriving while the first is still sending is stopped here (atomic add in Redis).
                    lock = f"sms_csv_send:{fp}:{earlier[0].batch_code if earlier else ''}"
                    if not cache.add(lock, request.user.pk, 60 * 60):
                        messages.error(request, "This file and message are already being sent. Check Messages "
                                                "before sending anything again.")
                        return redirect("dashboard:batches")
                    try:
                        batch = csv_batch.queue(prepared, body=d["body"], name=d["name"],
                                                file_name=upload["file"], fingerprint=fp, request=request)
                    except Exception:
                        cache.delete(lock)
                        raise
                    _drop_csv_upload(request)
                    return _start_sending(request, batch, batch.recipient_count)
    if upload:
        try:
            headings = csv_batch.read(upload["text"])[0]
        except csv_batch.CsvBatchError:
            headings = {}
        ctx.update(upload_name=upload["file"], headings=list(headings.values()))
    return render(request, "dashboard/sms_from_csv.html", ctx)


def _recipients(request, batch):
    """The batch's recipient rows, filtered by ?status= (incl. not_delivered) and ?q=."""
    status, q = request.GET.get("status", ""), request.GET.get("q", "").strip()
    logs = batch.logs.select_related("student").order_by("-created_at", "-id")
    if status == NOT_DELIVERED:
        logs = logs.filter(status__in=NotificationLog.NOT_DELIVERED)
    elif status in NotificationLog.Status.values:
        logs = logs.filter(status=status)
    else:
        status = ""
    if q:
        logs = logs.filter(Q(wikischolar_id__iexact=q) | Q(destination__icontains=q)
                           | Q(student__student_name__icontains=q))
    return logs, status, q


@require_perm("messages.view")
def batch_detail(request, code):
    batch = _get_batch(code)
    logs, status, q = _recipients(request, batch)
    page, qstring = paginate(request, logs, 100)
    stats = notify.batch_stats(batch)
    return render(request, "dashboard/batch_detail.html", {
        "batch": batch, "stats": stats, "page": page, "qstring": qstring, "status": status, "q": q,
        "statuses": NotificationLog.Status.choices, "not_delivered": NOT_DELIVERED,
        "filter_summary": filters.describe(batch.filter_snapshot),
        "failed": batch.logs.filter(status__in=NotificationLog.NOT_DELIVERED, resends__isnull=True).count(),
        "keep_sending": request.GET.get("continue") == "1" and stats["queued"] > 0,
        "can_send": request.user.has_perm_code("messages.send"),
    })


class _Echo:
    def write(self, value):
        return value


@require_perm("messages.view")
def batch_recipients_csv(request, code):
    """Who the batch went to and what happened. The phone number / email address ("sent_to") is only in
    the file for admins who may export student data ("students.export"): a Viewer can follow delivery
    but can't take every recipient's contact details away in one file."""
    batch = _get_batch(code)
    logs, status, q = _recipients(request, batch)
    contacts = request.user.has_perm_code("students.export")
    audit.record("messages.recipients_exported", request=request, entity=batch,
                 meta={"status": status, "q": q, "rows": logs.count(), "contacts": contacts})
    writer = csv.writer(_Echo())
    heading = ["batch_code", "batch_name", "wikischolar_id", "student_name", "sent_to", "status",
               "attempts", "error", "sent_at", "status_updated_at", "resend"]
    if not contacts:
        heading.remove("sent_to")

    def rows():
        yield "\ufeff"  # BOM so Excel reads names correctly
        yield writer.writerow(heading)
        for log in logs.iterator(chunk_size=500):
            row = [batch.batch_code, batch.name, log.wikischolar_id,
                   log.student.student_name if log.student else "", log.destination, log.status,
                   log.attempts, log.error, log.sent_at.isoformat() if log.sent_at else "",
                   log.status_updated_at.isoformat() if log.status_updated_at else "",
                   "yes" if log.resend_of_id else ""]
            if not contacts:
                del row[4]
            yield writer.writerow(csv_row(row))

    resp = StreamingHttpResponse(rows(), content_type="text/csv; charset=utf-8")
    suffix = f"-{status}" if status else ""
    resp["Content-Disposition"] = f'attachment; filename="{batch.batch_code}-recipients{suffix}.csv"'
    return resp


@require_POST
@require_perm("messages.send")
def send_remaining(request, code):
    """Send the next chunk of queued messages (the batch page calls this repeatedly until done)."""
    batch = _get_batch(code)
    remaining = notify.dispatch_batch(batch, time_limit=settings.WIKISCHOLAR["INLINE_DISPATCH_SECONDS"])
    _report(request, batch, remaining)
    return redirect(_batch_url(batch, keep_sending=bool(remaining)))


@require_POST
@require_perm("messages.send")
def resend_failed(request, code):
    batch = _get_batch(code)
    new_logs = notify.queue_resend_failed(batch, request=request)
    count = new_logs.count()
    remaining = notify.dispatch_batch(batch, only_logs=new_logs,
                                      time_limit=settings.WIKISCHOLAR["INLINE_DISPATCH_SECONDS"])
    messages.success(request, f"Resending {count} message(s).")
    _report(request, batch, remaining)
    return redirect(_batch_url(batch, keep_sending=bool(remaining)))


@require_perm("messages.view")
def bounced_emails(request):
    """Addresses that hard-bounced: nothing is sent to them until an admin removes them here."""
    q = request.GET.get("q", "").strip()
    rows = EmailSuppression.objects.select_related("notification")
    if q:
        rows = rows.filter(Q(email__icontains=q) | Q(notification__wikischolar_id__iexact=q))
    page, qstring = paginate(request, rows, 100)
    can_change = request.user.has_perm_code("messages.send")
    rule = InboxFullSettings.current()
    before = rule.audit_view()
    form = InboxFullForm(request.POST if request.method == "POST" and can_change else None, instance=rule)
    if form.is_bound and form.is_valid():
        obj = form.save(commit=False)
        obj.updated_by, obj.updated_at = request.user, timezone.now()
        obj.save()
        audit.record("messages.inbox_full_settings_changed", request=request, entity=obj, before=before,
                     after=obj.audit_view())
        messages.success(request, "Inbox-full settings saved.")
        return redirect(reverse("dashboard:bounced_emails") + "#inboxFull")
    return render(request, "dashboard/bounced_emails.html", {
        "page": page, "qstring": qstring, "q": q, "total": EmailSuppression.objects.count(),
        "can_remove": can_change, "inbox_form": form, "inbox_rule": rule,
        "inbox_full_reason": notify.INBOX_FULL_REASON,
    })


@require_POST
@require_perm("messages.send")
def bounced_email_remove(request, pk):
    sup = EmailSuppression.objects.filter(pk=pk).first()
    if sup is None:
        raise Http404
    notify.remove_suppression(sup, request=request)
    messages.success(request, f"{sup.email} can receive email again.")
    return redirect("dashboard:bounced_emails")


SUGGEST_DAYS = 30


def _what_form_does(email):
    """Plain description of what the registration form does with this address (the "Test" box)."""
    email = email.strip().lower()
    if "@" not in email:
        email = f"name@{email.lstrip('@')}"
    if fix := validators.impossible_email_domain(email):
        return f"Blocked: the student must change it to …@{fix} (no code is sent)."
    if fix := validators.suggest_email_domain(email):
        return f"Asks “Did you mean …@{fix}?” (the student may keep it)."
    return "Accepted as it is."


def _uncovered_bounce_domains():
    """Domains of recent hard bounces that no rule covers and that aren't a real popular provider."""
    since = timezone.now() - timedelta(days=SUGGEST_DAYS)
    emails = set(EmailSuppression.objects.filter(created_at__gte=since).values_list("email", flat=True))
    emails |= set(NotificationLog.objects.filter(channel=Channel.EMAIL, status=NotificationLog.Status.BOUNCED,
                                                 created_at__gte=since).values_list("destination", flat=True))
    counts = {}
    for e in emails:
        d = e.rsplit("@", 1)[-1].lower()
        counts[d] = counts.get(d, 0) + 1
    rows = []
    for d, n in counts.items():
        if d in validators.POPULAR_DOMAINS or d.endswith("postmarkapp.com"):
            continue
        rule = validators.matching_rule(d)
        if rule and rule[0] == "block":
            continue  # already caught
        rows.append({"domain": d, "count": n, "guess": validators.suggest_email_domain(f"x@{d}") or "gmail.com",
                     "warned": bool(rule), "can_block": d not in validators.LEGIT_LOOKALIKES})
    return sorted(rows, key=lambda r: (-r["count"], r["domain"]))


@require_perm("messages.view")
def domain_rules(request):
    """Misspelt email domains the registration form catches: managed here, not in code."""
    q = request.GET.get("q", "").strip().lower()
    rules = EmailDomainRule.objects.select_related("created_by")
    if q:
        rules = rules.filter(Q(pattern__icontains=q) | Q(correct_to__icontains=q) | Q(note__icontains=q))
    test = request.GET.get("test", "").strip()
    return render(request, "dashboard/domain_rules.html", {
        "rules": rules, "q": q, "total": EmailDomainRule.objects.count(),
        "test": test, "test_result": _what_form_does(test) if test else "",
        "suggestions": _uncovered_bounce_domains(), "suggest_days": SUGGEST_DAYS,
        "can_edit": request.user.has_perm_code("messages.send"),
    })


@require_perm("messages.send")
def domain_rule_edit(request, pk=None):
    rule = EmailDomainRule.objects.filter(pk=pk).first() if pk else None
    if pk and rule is None:
        raise Http404
    before = audit.snapshot(rule) if rule else None
    initial = {k: request.GET[k] for k in ("pattern", "action", "correct_to") if request.GET.get(k)}
    form = EmailDomainRuleForm(request.POST or None, instance=rule, initial=initial)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not obj.pk:
            obj.created_by = request.user
        obj.save()
        audit.record("email_domain_rule.updated" if before else "email_domain_rule.created", request=request,
                     entity=obj, before=before, after=audit.snapshot(obj))
        messages.success(request, f"Saved: {obj.pattern}. The registration form uses it within a minute.")
        return redirect("dashboard:domain_rules")
    return render(request, "dashboard/domain_rule_form.html", {"form": form, "rule": rule})


@require_POST
@require_perm("messages.send")
def domain_rule_delete(request, pk):
    rule = EmailDomainRule.objects.filter(pk=pk).first()
    if rule is None:
        raise Http404
    before = audit.snapshot(rule)
    rule.delete()
    audit.record("email_domain_rule.deleted", request=request, entity_type="email_domain_rules", entity_id=pk,
                 before=before)
    messages.success(request, f"Deleted the rule for {before['pattern']}.")
    return redirect("dashboard:domain_rules")


UNDELIVERED_STATES = {
    "retrying": "Will try again", "sent_on_retry": "Sent again", "gave_up": "Gave up",
    "hard_bounce": "Address doesn't exist", "archived": "Student archived",
}
UNDELIVERED_DAYS = 30


def _waits_text(waits):
    """(30 min, 2 h, 8 h) -> "30 minutes, 2 hours and 8 hours"."""
    def one(w):
        minutes = int(w.total_seconds() // 60)
        if minutes % 60:
            return f"{minutes} minute{'s' if minutes != 1 else ''}"
        return f"{minutes // 60} hour{'s' if minutes != 60 else ''}"
    words = [one(w) for w in waits]
    return ", ".join(words[:-1]) + " and " + words[-1] if len(words) > 1 else "".join(words)


@require_perm("messages.view")
def undelivered_confirmations(request):
    """Registration confirmation emails that didn't arrive (rejected, a temporary bounce, or blocked by the
    receiving server), with each automatic or manual retry and how it ended."""
    state = request.GET.get("state", "")
    incidents = registration.confirmation_incidents(timezone.now() - timedelta(days=UNDELIVERED_DAYS))
    counts = {k: sum(1 for i in incidents if i.state == k) for k in UNDELIVERED_STATES}
    if state in UNDELIVERED_STATES:
        incidents = [i for i in incidents if i.state == state]
    page, qstring = paginate(request, incidents, 100)
    return render(request, "dashboard/undelivered_confirmations.html", {
        "page": page, "qstring": qstring, "state": state,
        "states": [(k, label, counts[k]) for k, label in UNDELIVERED_STATES.items()],
        "total": sum(counts.values()), "days": UNDELIVERED_DAYS, "waits": _waits_text(registration.CONFIRMATION_RETRY_WAITS),
        "can_send": request.user.has_perm_code("messages.send"),
        "can_edit": request.user.has_perm_code("students.edit"),
    })


@require_POST
@require_perm("messages.send")
def undelivered_confirmation_resend(request, pk):
    log = NotificationLog.objects.filter(pk=pk, channel=Channel.EMAIL, kind=NotificationLog.Kind.CONFIRMATION).first()
    if log is None:
        raise Http404
    new = registration.resend_confirmation(log, request=request)
    if new is None:
        messages.warning(request, "Not sent: it was already sent again, the student is archived, or the address "
                                  "hard-bounced (fix the student's email first).")
    elif new.status == NotificationLog.Status.FAILED:
        messages.warning(request, f"Could not send it to {new.destination}: {new.error}")
    else:
        messages.success(request, f"Confirmation sent again to {new.destination}.")
    return redirect(reverse("dashboard:undelivered_confirmations") + (f"?{request.GET.urlencode()}" if request.GET else ""))


@require_POST
@require_perm("messages.send")
def sms_resend_missed(request):
    """Overview -> "Resend them": confirmation SMS that failed because the MiM SMS balance ran out."""
    result = registration.resend_missed_confirmation_sms(request=request)
    if result is None:
        messages.error(request, "A resend is already running. Try again in a minute.")
    elif result["failed"]:
        messages.error(request, f"Sent {result['sent']}, then an SMS failed: is the balance topped up? "
                                f"{result['left']} still to send.")
    elif result["left"]:
        messages.success(request, f"Sent {result['sent']} SMS. {result['left']} still to send: click Resend them again.")
    else:
        messages.success(request, f"Sent {result['sent']} SMS. Every missed registration SMS has now been sent.")
    return redirect("dashboard:home")
