"""Public form header/links, school suggestions, reply-to, bulk sending and batch tracking."""
import io
import json
from unittest import mock

from django.conf import settings
from django.core import mail
from django.core.management import call_command
from django.test import override_settings

from apps.core.models import AuditLog
from apps.notifications import services as notify
from apps.notifications.models import EmailBatch, EmailSettings, NotificationLog, SmsBatch
from apps.reference.models import School

from .base import WSTestCase


def ws(**over):
    return {**settings.WIKISCHOLAR, **over}


class PublicPageTests(WSTestCase):
    def test_header_has_logo_and_back_link_to_main_site(self):
        page = self.client.get("/").content.decode()
        self.assertIn('img/wikischolar-logo-en.png', page)
        self.assertNotIn('img/wikischolar-logo-bn.png', page)  # English logo only in the header
        self.assertIn('img/favicon-32.png', page)
        self.assertIn('alt="WikiScholar"', page)
        self.assertNotIn("Wiki<span>Scholar</span>", page)
        self.assertIn('href="https://wikischolar.bd"', page)
        self.assertIn("Back to wikischolar.bd", page)

    @override_settings(WIKISCHOLAR=ws(SITE_URL="https://example.org/"))
    def test_back_link_follows_setting(self):
        page = self.client.get("/").content.decode()
        self.assertIn('href="https://example.org"', page)
        self.assertIn("Back to example.org", page)

    def test_otp_is_email_only_and_mentions_spam(self):
        page = self.client.get("/").content.decode()
        self.assertIn("by email only", page)
        self.assertIn("Spam", page)

    def test_login_page_uses_logo(self):
        r = self.client.get("/dashboard/login/")
        self.assertContains(r, "img/wikischolar-logo-en.png")
        self.assertContains(r, "img/favicon-32.png")


class SchoolSuggestionTests(WSTestCase):
    def test_public_typeahead_suggests_only_approved_schools(self):
        School.objects.create(name="TONGI PILOT SCHOOL", district=self.gazipur, thana=self.tongi,
                              verification_status="pending", source="registration")
        names = [s["name"] for s in self.client.get(
            "/api/reference/schools/", {"thana": self.tongi.pk, "q": "tongi"}).json()["schools"]]
        self.assertEqual(names, ["TONGI GOVERNMENT HIGH SCHOOL"])

    def test_suggestions_start_while_typing(self):
        for typed in ["ton", "tongi gov", "govt high", "high school"]:
            names = [s["name"] for s in self.client.get(
                "/api/reference/schools/", {"thana": self.tongi.pk, "q": typed}).json()["schools"]]
            self.assertIn("TONGI GOVERNMENT HIGH SCHOOL", names, typed)

    def test_dashboard_editor_still_lists_pending_schools(self):
        School.objects.create(name="TONGI PILOT SCHOOL", district=self.gazipur, thana=self.tongi,
                              verification_status="pending", source="registration")
        self.client.force_login(self.admin)
        names = [s["name"] for s in self.client.get(
            "/api/reference/schools/", {"thana": self.tongi.pk, "all": 1}).json()["schools"]]
        self.assertEqual(sorted(names), ["TONGI GOVERNMENT HIGH SCHOOL", "TONGI PILOT SCHOOL"])

    def test_approving_a_school_makes_it_suggested(self):
        pending = School.objects.create(name="TONGI PILOT SCHOOL", district=self.gazipur, thana=self.tongi,
                                        verification_status="pending", source="registration")
        self.client.force_login(self.admin)
        self.client.post(f"/dashboard/schools/{pending.pk}/", {"op": "verify"})
        self.client.logout()
        names = [s["name"] for s in self.client.get(
            "/api/reference/schools/", {"thana": self.tongi.pk, "q": "pilot"}).json()["schools"]]
        self.assertEqual(names, ["TONGI PILOT SCHOOL"])


class ReplyToTests(WSTestCase):
    def test_every_email_replies_to_info_by_default(self):
        s = self.register()  # OTP email (confirmation is sent on commit)
        self.assertEqual(mail.outbox[-1].reply_to, ["info@wikischolar.bd"])
        self.client.force_login(self.admin)
        mail.outbox.clear()
        self.client.post("/dashboard/messages/compose/", {
            "name": "Welcome", "channel": "email", "subject": "Hi", "body": "Hello {name}",
            "opted_in_only": "on", "confirm_count": 1})
        self.assertEqual([m.reply_to for m in mail.outbox], [["info@wikischolar.bd"]])
        self.assertTrue(s["wikischolar_id"])

    def test_confirmation_email_replies_to_info(self):
        vid = self.verify_email()
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.post_json("/api/registration/submit/", self.payload(vid))
        self.assertEqual(mail.outbox[-1].reply_to, ["info@wikischolar.bd"])

    def test_reply_to_from_email_settings_wins(self):
        self.client.force_login(self.super)
        page = self.client.get("/dashboard/settings/email/").content.decode()
        self.assertIn('value="info@wikischolar.bd"', page)  # pre-filled with the default
        self.client.post("/dashboard/settings/email/", {
            "op": "save", "provider": "console", "from_email": "noreply@wikimedia.org.bd", "from_name": "WS",
            "reply_to": "team@wikimedia.org.bd", "port": 587, "security": "starttls", "is_active": "on"})
        self.assertEqual(EmailSettings.active().reply_to, "team@wikimedia.org.bd")
        sent = []
        with mock.patch("django.core.mail.backends.console.EmailBackend.send_messages",
                        lambda backend, msgs: sent.extend(msgs) or len(msgs)):
            self.client.get("/")
            self.post_json("/api/registration/email/send-otp/", {"email": "rahim@gmail.com"})
        self.assertEqual(sent[-1].reply_to, ["team@wikimedia.org.bd"])

    @override_settings(WIKISCHOLAR=ws(REPLY_TO="replies@example.org"))
    def test_default_follows_setting(self):
        self.verify_email()
        self.assertEqual(mail.outbox[-1].reply_to, ["replies@example.org"])


class BulkSendingTests(WSTestCase):
    def setUp(self):
        super().setUp()
        self.ids = [self.register(email=f"s{i}@gmail.com")["wikischolar_id"] for i in range(3)]
        self.client.force_login(self.admin)
        mail.outbox.clear()

    def compose(self, **over):
        data = {"name": "Exam invite - Gazipur", "channel": "email", "subject": "Hi {name}",
                "body": "Dear {name}, your ID is {wikischolar_id}.", "opted_in_only": "on", "confirm_count": 3}
        data.update(over)
        return self.client.post("/dashboard/messages/compose/", data)

    def test_bulk_email_is_sent_named_and_personalised(self):
        r = self.compose()
        batch = EmailBatch.objects.get()
        self.assertRedirects(r, f"/dashboard/messages/{batch.batch_code}/", fetch_redirect_response=False)
        self.assertEqual((batch.name, batch.status, batch.recipient_count), ("Exam invite - Gazipur", "completed", 3))
        self.assertEqual(len(mail.outbox), 3)
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ["s0@gmail.com", "s1@gmail.com", "s2@gmail.com"])
        self.assertIn("Dear Rahim Uddin, your ID is WS-2027-", mail.outbox[0].body)
        self.assertEqual(set(batch.logs.values_list("status", flat=True)), {"sent"})

    def test_braces_in_the_message_do_not_break_sending(self):
        self.compose(body="Scores {50%} and a {typo} and {name}: see {https://x.org}", confirm_count=3)
        self.assertEqual(len(mail.outbox), 3)
        self.assertIn("{typo}", mail.outbox[0].body)
        self.assertIn("Rahim Uddin", mail.outbox[0].body)

    def test_name_is_required_and_english(self):
        r = self.compose(name="")
        self.assertIn("name", r.context["form"].errors)
        r = self.compose(name="পরীক্ষা")
        self.assertIn("name", r.context["form"].errors)
        self.assertFalse(EmailBatch.objects.exists())

    def test_zero_opted_in_explains_how_to_send(self):
        from apps.registration.models import Student
        Student.objects.update(updates_opt_in=False)
        r = self.client.get("/dashboard/messages/compose/")
        self.assertEqual(r.context["count"], 0)
        self.assertContains(r, "opted in to email updates")

    @override_settings(WIKISCHOLAR=ws(INLINE_DISPATCH_SECONDS=0))
    def test_sending_continues_in_chunks_until_done(self):
        r = self.compose()
        batch = EmailBatch.objects.get()
        self.assertEqual(r["Location"], f"/dashboard/messages/{batch.batch_code}/?continue=1")
        self.assertEqual(batch.logs.filter(status="queued").count(), 2)
        page = self.client.get(r["Location"])
        self.assertTrue(page.context["keep_sending"])
        self.assertContains(page, "sendRemaining")
        r = self.client.post(f"/dashboard/messages/{batch.batch_code}/send/")
        self.assertEqual(r["Location"], f"/dashboard/messages/{batch.batch_code}/?continue=1")
        r = self.client.post(f"/dashboard/messages/{batch.batch_code}/send/")
        self.assertEqual(r["Location"], f"/dashboard/messages/{batch.batch_code}/")
        batch.refresh_from_db()
        self.assertEqual(batch.status, "completed")
        self.assertEqual(len(mail.outbox), 3)

    @override_settings(WIKISCHOLAR=ws(INLINE_DISPATCH_MAX=1))
    def test_large_batch_is_queued_for_the_cron_job(self):
        self.compose()
        batch = EmailBatch.objects.get()
        self.assertEqual(batch.logs.filter(status="queued").count(), 3)
        self.assertEqual(len(mail.outbox), 0)
        out = io.StringIO()
        call_command("send_queued", stdout=out)
        self.assertIn(f"{batch.batch_code}: 0 still queued", out.getvalue())
        batch.refresh_from_db()
        self.assertEqual((batch.status, len(mail.outbox)), ("completed", 3))

    def test_nothing_is_sent_twice(self):
        self.compose()
        batch = EmailBatch.objects.get()
        self.assertEqual(notify.dispatch_batch(batch), 0)  # re-run: only queued rows are sent
        self.assertEqual(len(mail.outbox), 3)

    def test_provider_error_is_shown_and_recorded(self):
        from apps.notifications.providers.base import SendResult
        with mock.patch("apps.notifications.providers.email.DjangoMailProvider.send",
                        return_value=SendResult(ok=False, error="550 sender not verified")):
            r = self.compose()
        batch = EmailBatch.objects.get()
        self.assertEqual(set(batch.logs.values_list("status", flat=True)), {"failed"})
        flashes = [str(m) for m in r.wsgi_request._messages]
        self.assertTrue(any("3 failed" in m for m in flashes), flashes)
        self.assertTrue(any("550 sender not verified" in m for m in flashes), flashes)

    def test_brevo_api_message_id_is_stored_for_delivery_reports(self):
        self.client.force_login(self.super)
        self.client.post("/dashboard/settings/email/", {
            "op": "save", "provider": "brevo_api", "password": "xkeysib-abc", "from_email": "noreply@wikimedia.org.bd",
            "from_name": "WikiScholar", "reply_to": "", "port": 587, "security": "starttls", "is_active": "on"})
        with mock.patch("apps.notifications.backends.BrevoApiBackend._post",
                        side_effect=[{"messageId": f"<id{i}@smtp-relay.mailin.fr>"} for i in range(3)]) as post:
            self.compose()
        self.assertEqual(sorted(NotificationLog.objects.filter(kind="bulk").values_list("provider_message_id", flat=True)),
                         ["id0@smtp-relay.mailin.fr", "id1@smtp-relay.mailin.fr", "id2@smtp-relay.mailin.fr"])
        self.assertEqual(post.call_args.args[0]["replyTo"], {"email": "info@wikischolar.bd"})

    def test_works_without_server_side_cursors(self):
        """Pooled hosts (Neon "-pooler") need DISABLE_SERVER_SIDE_CURSORS; bulk sending must still work."""
        from django.db import connection
        with mock.patch.dict(connection.settings_dict, {"DISABLE_SERVER_SIDE_CURSORS": True}):
            self.compose()
            r = self.client.get(f"/dashboard/messages/{EmailBatch.objects.get().batch_code}/recipients.csv")
            self.assertEqual(b"".join(r.streaming_content).decode("utf-8-sig").count("@gmail.com"), 3)
        self.assertEqual(len(mail.outbox), 3)

    def test_pooled_host_turns_server_side_cursors_off(self):
        import importlib
        import os
        with mock.patch.dict(os.environ, {"DB_HOST": "ep-x-pooler.c-4.ap-southeast-1.aws.neon.tech"}):
            import config.settings as cfg
            importlib.reload(cfg)
            self.assertTrue(cfg.DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"])
        importlib.reload(cfg)
        self.assertFalse(cfg.DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"])


class BatchTrackingTests(WSTestCase):
    """Name batches, find them, see who got them and who didn't."""

    def setUp(self):
        super().setUp()
        self.ids = [self.register(email=f"t{i}@gmail.com")["wikischolar_id"] for i in range(3)]
        self.client.force_login(self.admin)
        self.client.post("/dashboard/messages/compose/", {
            "name": "Exam invite", "channel": "email", "subject": "Hi", "body": "Hello",
            "opted_in_only": "on", "confirm_count": 3})
        self.batch = EmailBatch.objects.get()
        self.bounced = self.batch.logs.get(wikischolar_id=self.ids[0])
        NotificationLog.objects.filter(pk=self.bounced.pk).update(status="bounced", error="mailbox full")

    def test_messages_list_search_and_problem_filter(self):
        self.client.post("/dashboard/messages/compose/", {
            "name": "Result notice", "channel": "sms", "body": "Results out", "confirm_count": 3})
        names = [b.name for b in self.client.get("/dashboard/messages/", {"q": "exam"}).context["batches"]]
        self.assertEqual(names, ["Exam invite"])
        names = [b.name for b in self.client.get("/dashboard/messages/", {"problems": "1"}).context["batches"]]
        self.assertEqual(names, ["Exam invite"])
        names = [b.name for b in self.client.get("/dashboard/messages/", {"channel": "sms"}).context["batches"]]
        self.assertEqual(names, ["Result notice"])
        page = self.client.get("/dashboard/messages/")
        self.assertContains(page, "?status=not_delivered")

    def test_batch_page_filters_not_delivered(self):
        url = f"/dashboard/messages/{self.batch.batch_code}/"
        r = self.client.get(url, {"status": "not_delivered"})
        self.assertEqual([l.wikischolar_id for l in r.context["page"]], [self.ids[0]])
        self.assertEqual(r.context["stats"]["not_delivered"], 1)
        r = self.client.get(url, {"status": "sent"})
        self.assertEqual(sorted(l.wikischolar_id for l in r.context["page"]), sorted(self.ids[1:]))
        r = self.client.get(url, {"q": self.ids[2]})
        self.assertEqual([l.wikischolar_id for l in r.context["page"]], [self.ids[2]])

    def test_recipients_csv_export_is_filtered_and_audited(self):
        r = self.client.get(f"/dashboard/messages/{self.batch.batch_code}/recipients.csv", {"status": "not_delivered"})
        body = b"".join(r.streaming_content).decode("utf-8-sig")
        self.assertIn("not_delivered", r["Content-Disposition"])
        self.assertIn(self.ids[0], body)
        self.assertIn("mailbox full", body)
        self.assertNotIn(self.ids[1], body)
        self.assertIn("Exam invite", body)
        self.assertTrue(AuditLog.objects.filter(action="messages.recipients_exported").exists())

    def test_students_filtered_by_message_history(self):
        from apps.registration.models import Student
        extra = self.register(email="late@gmail.com")["wikischolar_id"]  # registered after the batch
        code = self.batch.batch_code

        def ids(mode):
            r = self.client.get("/dashboard/students/", {"msg_batch": code, "msg_batch_mode": mode})
            return sorted(s.wikischolar_id for s in r.context["page"])
        self.assertEqual(ids("sent"), sorted(self.ids))
        self.assertEqual(ids("not_sent"), [extra])
        self.assertEqual(ids("not_delivered"), [self.ids[0]])
        # "not sent yet" + Message this group reaches exactly the missed student
        r = self.client.get("/dashboard/messages/compose/", {"msg_batch": code, "msg_batch_mode": "not_sent",
                                                            "opted_in_only": "0"})
        self.assertEqual(r.context["count"], 1)
        self.assertIn(("Message history", "Not sent: Exam invite"), r.context["filter_summary"])
        self.assertEqual(Student.objects.count(), 4)

    def test_resend_not_delivered(self):
        mail.outbox.clear()
        self.client.post(f"/dashboard/messages/{self.batch.batch_code}/resend/")
        retry = NotificationLog.objects.get(resend_of=self.bounced)
        self.assertEqual(retry.status, "sent")
        self.assertEqual([m.to for m in mail.outbox], [["t0@gmail.com"]])

    @override_settings(NOTIFICATIONS={**settings.NOTIFICATIONS, "WEBHOOK_TOKEN": "tok"})
    def test_brevo_webhook_marks_delivered_and_bounced(self):
        a, b = self.batch.logs.exclude(pk=self.bounced.pk).order_by("pk")
        NotificationLog.objects.filter(pk=a.pk).update(provider_message_id="m-a@wikimedia.org.bd")
        NotificationLog.objects.filter(pk=b.pk).update(provider_message_id="m-b@wikimedia.org.bd")
        for event, mid in [("delivered", "<m-a@wikimedia.org.bd>"), ("hard_bounce", "<m-b@wikimedia.org.bd>"),
                           ("opened", "<m-a@wikimedia.org.bd>")]:
            r = self.client.post("/notifications/webhook/email/?token=tok",
                                 json.dumps({"event": event, "email": "x@gmail.com", "message-id": mid,
                                             "reason": "user unknown" if event == "hard_bounce" else ""}),
                                 content_type="application/json")
            self.assertEqual(r.status_code, 200)
        a.refresh_from_db(), b.refresh_from_db()
        self.assertEqual((a.status, b.status, b.error), ("delivered", "bounced", "user unknown"))
        self.assertEqual(self.client.post("/notifications/webhook/email/?token=bad", "{}",
                                          content_type="application/json").status_code, 403)

    @override_settings(NOTIFICATIONS={**settings.NOTIFICATIONS, "WEBHOOK_TOKEN": "tok"})
    def test_postmark_webhook_marks_delivered_and_hard_bounced_only(self):
        a, b = self.batch.logs.exclude(pk=self.bounced.pk).order_by("pk")
        NotificationLog.objects.filter(pk=a.pk).update(provider_message_id="pm-a")
        NotificationLog.objects.filter(pk=b.pk).update(provider_message_id="pm-b")
        events = [{"RecordType": "Bounce", "Type": "Transient", "MessageID": "pm-a", "Description": "try later"},
                  {"RecordType": "Delivery", "MessageID": "pm-a", "Recipient": "x@gmail.com"},
                  {"RecordType": "Bounce", "Type": "HardBounce", "MessageID": "pm-b",
                   "Description": "The server was unable to deliver your message", "Details": "550 no such user"}]
        for e in events:
            r = self.client.post("/notifications/webhook/email/?token=tok", json.dumps(e),
                                 content_type="application/json")
            self.assertEqual(r.status_code, 200)
        a.refresh_from_db(), b.refresh_from_db()
        self.assertEqual((a.status, a.error, b.status), ("delivered", "", "bounced"))
        self.assertIn("550 no such user", b.error)

    def test_batch_name_shown_on_student_page(self):
        self.assertContains(self.client.get(f"/dashboard/students/{self.ids[1]}/"), "Exam invite")


@override_settings(NOTIFICATIONS={**settings.NOTIFICATIONS, "WEBHOOK_TOKEN": "tok"})
class BouncedEmailTests(WSTestCase):
    """A hard bounce (usually a mistyped address) stops all further email to that address."""

    def setUp(self):
        super().setUp()
        self.ids = [self.register(email=f"t{i}@gmail.com")["wikischolar_id"] for i in range(3)]
        self.client.force_login(self.admin)

    def send_batch(self, name):
        self.client.post("/dashboard/messages/compose/", {
            "name": name, "channel": "email", "subject": "Hi", "body": "Hello", "confirm_count": 3})
        return EmailBatch.objects.get(name=name)

    def webhook(self, event):
        r = self.client.post("/notifications/webhook/email/?token=tok", json.dumps(event),
                             content_type="application/json")
        self.assertEqual(r.status_code, 200)

    def test_hard_bounce_stops_further_email_and_soft_bounce_does_not(self):
        from apps.notifications.models import EmailSuppression
        first = self.send_batch("First")
        hard, soft, _ = first.logs.order_by("wikischolar_id")
        NotificationLog.objects.filter(pk=hard.pk).update(provider_message_id="pm-hard")
        NotificationLog.objects.filter(pk=soft.pk).update(provider_message_id="pm-soft")
        self.webhook({"RecordType": "Bounce", "Type": "Transient", "MessageID": "pm-soft", "Description": "later"})
        self.webhook({"RecordType": "Bounce", "Type": "HardBounce", "MessageID": "pm-hard",
                      "Description": "Unknown user", "Details": "550 5.1.1 no such user"})
        self.assertEqual(list(EmailSuppression.objects.values_list("email", flat=True)), [hard.destination])
        self.assertIn("550 5.1.1", EmailSuppression.objects.get().reason)

        mail.outbox.clear()
        second = self.send_batch("Second")
        self.assertEqual(sorted(m.to[0] for m in mail.outbox),
                         sorted(l.destination for l in first.logs.exclude(pk=hard.pk)))
        skipped = second.logs.get(destination=hard.destination)
        self.assertEqual(skipped.status, "failed")
        self.assertIn("hard-bounced", skipped.error)
        self.assertEqual(notify.batch_stats(second)["not_delivered"], 1)

    def test_brevo_hard_bounce_is_suppressed_too(self):
        from apps.notifications.models import EmailSuppression
        log = self.send_batch("First").logs.first()
        NotificationLog.objects.filter(pk=log.pk).update(provider_message_id="b-1@smtp-relay.mailin.fr")
        self.webhook({"event": "hard_bounce", "message-id": "<b-1@smtp-relay.mailin.fr>", "reason": "user unknown"})
        self.assertTrue(EmailSuppression.objects.filter(email=log.destination).exists())

    def test_registration_form_refuses_a_bounced_address(self):
        from apps.notifications.models import EmailSuppression
        EmailSuppression.objects.create(email="mistyped@yahoo.com", reason="no such domain")
        self.client.get("/")
        mail.outbox.clear()
        r = self.post_json("/api/registration/email/send-otp/", {"email": "Mistyped@yahoo.com", "confirm_typo": True})
        self.assertEqual((r.status_code, r.json()["error"]), (409, "email_bounced"))
        self.assertEqual(mail.outbox, [])

    def test_bounced_page_lists_and_admin_can_allow_again(self):
        from apps.notifications.models import EmailSuppression
        log = self.send_batch("First").logs.get(wikischolar_id=self.ids[1])
        sup = EmailSuppression.objects.create(email=log.destination, reason="mailbox gone", notification=log)
        self.client.force_login(self.viewer)
        page = self.client.get("/dashboard/messages/bounced/")
        self.assertContains(page, log.destination)
        self.assertContains(page, f"/dashboard/students/{self.ids[1]}/")
        self.assertNotContains(page, "Allow again")
        self.assertEqual(self.client.post(f"/dashboard/messages/bounced/{sup.pk}/remove/").status_code, 403)
        self.assertEqual(self.client.get("/dashboard/messages/bounced/", {"q": "nobody"}).context["page"].paginator.count, 0)

        self.client.force_login(self.admin)
        self.assertContains(self.client.get("/dashboard/messages/bounced/"), "Allow again")
        self.client.post(f"/dashboard/messages/bounced/{sup.pk}/remove/")
        self.assertFalse(EmailSuppression.objects.exists())
        self.assertTrue(AuditLog.objects.filter(action="messages.suppression_removed").exists())
        mail.outbox.clear()
        self.send_batch("After")
        self.assertEqual(len(mail.outbox), 3)


class SheetRows(WSTestCase):
    """Three registered students (two siblings on one phone) and a sheet tab like the Round 1 batches."""
    HEAD = ["WikiScholar ID", "Student name", "Email", "Time", "Access code", "Phone"]
    BODY = ("Round 1 Exam of WikiScholar 2027 for attendee {WikiScholar ID} will be held on December 19 at "
            "12:55 pm. For more details, check the email you registered with.")

    def setUp(self):
        super().setUp()
        self.a = self.register(email="a1@gmail.com")["wikischolar_id"]
        self.b = self.register(email="a2@gmail.com")["wikischolar_id"]  # sibling: same guardian phone
        self.c = self.register(email="a3@gmail.com", phone="01812345678")["wikischolar_id"]

    def write_csv(self, rows, head=None):
        import csv
        import tempfile
        fh = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, newline="", encoding="utf-8-sig")
        self.addCleanup(lambda: __import__("os").unlink(fh.name))
        with fh:
            writer = csv.writer(fh)
            writer.writerow(head or self.HEAD)
            writer.writerows(rows)
        return fh.name

    def rows(self):
        return [[self.a, "Rahim A", "a1@gmail.com", "দুপুর ১২টা ৫৫ মিনিটে", "CODE-A", "01712345678"],
                [self.b, "Rahim B", "a2@gmail.com", "দুপুর ১২টা ৫৫ মিনিটে", "CODE-B", "01712345678"],
                [self.c, "Rahim C", "a3@gmail.com", "দুপুর ১২টা ৫৫ মিনিটে", "CODE-C", "01999999999"],
                ["WS-2027-999999", "Ghost", "g@gmail.com", "", "CODE-X", "01711111111"],
                ["", "", "", "", "", ""]]



class SmsFromCsvTests(SheetRows):
    """queue_sms_from_csv: every column heading of an uploaded sheet is a placeholder."""

    def run_cmd(self, *args, body=None, user="admin@ws.test"):
        out = io.StringIO()
        call_command("queue_sms_from_csv", *args, "--body", body or self.BODY, "--name", "R1 SMS - Surma",
                     "--user", user, stdout=out)
        return out.getvalue()

    def test_render_fills_values_whatever_the_case_and_leaves_unknown_braces(self):
        values = {"access code": "HsFw", "student name": "Md Fahim"}
        self.assertEqual(notify.render("{Access code}/{ACCESS_CODE}/{student-name}/{nope}/{", None, values),
                         "HsFw/HsFw/Md Fahim/{nope}/{")

    def test_sms_segments(self):
        self.assertEqual(notify.sms_segments(self.BODY.replace("{WikiScholar ID}", "WS-2027-000468")), ("gsm", 1))
        self.assertEqual(notify.sms_segments("a" * 160), ("gsm", 1))
        self.assertEqual(notify.sms_segments("a" * 161), ("gsm", 2))
        self.assertEqual(notify.sms_segments("a" * 159 + "€"), ("gsm", 2))  # € takes two places
        self.assertEqual(notify.sms_segments("12:55 pm – 1:40 pm"), ("unicode", 1))  # en dash
        self.assertEqual(notify.sms_segments("দুপুর" * 15), ("unicode", 2))

    def test_dry_run_reports_and_saves_nothing(self):
        out = self.run_cmd(self.write_csv(self.rows()), "--dry-run")
        self.assertIn("recipients: 3", out)
        self.assertIn("no WikiScholar ID", out)
        self.assertIn("WS-2027-999999", out)
        self.assertIn(f"{self.c}: record 01812345678, CSV 01999999999", out)
        self.assertIn("total SMS credit needed: 3", out)
        self.assertIn(f"attendee {self.a} will be held", out)
        self.assertFalse(SmsBatch.objects.exists())

    def test_unknown_placeholder_is_refused(self):
        from django.core.management.base import CommandError
        with self.assertRaisesMessage(CommandError, "Unknown placeholder {Acess code}"):
            self.run_cmd(self.write_csv(self.rows()), body="Code: {Acess code}")

    def test_bangla_column_is_flagged_as_unicode(self):
        out = self.run_cmd(self.write_csv(self.rows()), "--dry-run", body="{WikiScholar ID} at {Time}")
        self.assertIn("3 message(s) are Unicode", out)

    def test_queues_one_batch_and_each_student_gets_their_own_values(self):
        out = self.run_cmd(self.write_csv(self.rows()), body="{WikiScholar ID} code {Access code}, {name}")
        batch = SmsBatch.objects.get()
        self.assertIn(f"Queued {batch.batch_code} (3 SMS)", out)
        self.assertEqual(batch.created_by, self.admin)
        logs = {l.wikischolar_id: l for l in batch.logs.all()}
        self.assertEqual(set(logs), {self.a, self.b, self.c})  # siblings on one phone both get theirs
        self.assertEqual(logs[self.a].values, {"wikischolar id": self.a, "access code": "CODE-A"})
        self.assertEqual(logs[self.c].destination, "01812345678")  # the number on record by default
        sent = []
        from apps.notifications.providers.base import SendResult
        with mock.patch("apps.notifications.providers.sms.ConsoleSmsProvider.send",
                        side_effect=lambda to, body, subject="": sent.append((to, body)) or SendResult(ok=True)):
            self.assertEqual(notify.dispatch_batch(batch), 0)
        self.assertIn(("01712345678", f"{self.a} code CODE-A, Rahim Uddin"), sent)
        self.assertIn(("01712345678", f"{self.b} code CODE-B, Rahim Uddin"), sent)
        self.assertTrue(AuditLog.objects.filter(action="messages.batch_created", actor=self.admin).exists())

    def test_phone_from_csv_is_for_super_admins_and_recorded(self):
        from django.core.management.base import CommandError
        with self.assertRaisesMessage(CommandError, "Only a Super Admin"):
            self.run_cmd(self.write_csv(self.rows()), "--phone-from-csv")
        self.run_cmd(self.write_csv(self.rows()), "--phone-from-csv", user="super@ws.test")
        batch = SmsBatch.objects.get()
        self.assertEqual(batch.logs.get(wikischolar_id=self.c).destination, "01999999999")
        self.assertEqual((batch.filter_snapshot["phone_from_csv"], batch.filter_snapshot["phone_overrides"]), (True, 1))
        audit = AuditLog.objects.get(action="messages.batch_created")
        self.assertEqual(audit.meta["filter"]["phone_overrides"], 1)

    def test_user_without_send_permission_is_refused(self):
        from django.core.management.base import CommandError
        with self.assertRaisesMessage(CommandError, "may not send messages"):
            self.run_cmd(self.write_csv(self.rows()), user="viewer@ws.test")

    def test_same_file_and_message_twice_needs_send_again(self):
        from django.core.management.base import CommandError
        path = self.write_csv(self.rows())
        self.run_cmd(path)
        with self.assertRaisesMessage(CommandError, "already sent as"):
            self.run_cmd(path)
        self.run_cmd(path, "--send-again")
        self.assertEqual(SmsBatch.objects.count(), 2)

    def test_sheet_cell_holding_a_placeholder_is_sent_as_typed(self):
        rows = self.rows()
        rows[0][4] = "{name} {wikischolar_id}"
        self.run_cmd(self.write_csv(rows), body="Code: {Access code}")
        log = SmsBatch.objects.get().logs.get(wikischolar_id=self.a)
        self.assertEqual(notify.render(SmsBatch.objects.get().body, log.student, log.values),
                         "Code: {name} {wikischolar_id}")

    def test_parser_problems_are_explained_never_crash(self):
        from apps.notifications import csv_batch
        head = "WikiScholar ID,Access code\n"
        cases = {
            "big cell": (head + f"{self.a},{'x' * 140000}\n", "can't be read"),
            "long cell": (head + f"{self.a},{'x' * 110000}\n", "quote mark"),
            "unclosed quote": (head + f'{self.a},"abc\n' + "".join(f"WS-2027-{i:06},code{'y' * 40}\n" for i in range(40)),
                               "quote mark"),
            "same heading twice": ("WikiScholar ID,Phone,phone \n" + f"{self.a},01711111111,01711111112\n",
                                   "both called"),
            "line break in a value": (head + f'{self.a},"ab\ncd"\n', "line break"),
            "value too long": (head + f"{self.a},{'z' * 201}\n", "201 characters"),
        }
        for label, (text, words) in cases.items():
            with self.subTest(label):
                with self.assertRaisesMessage(csv_batch.CsvBatchError, words):
                    csv_batch.prepare(text, "{Access code}")
        # Old Mac line endings (\r only) are read normally
        p = csv_batch.prepare(f"WikiScholar ID,Access code\r{self.a},C1\r{self.b},C2\r", "{Access code}")
        self.assertEqual(p.texts, ["C1", "C2"])

    def test_web_address_in_a_sheet_value_is_flagged_unless_it_is_a_link_column(self):
        from apps.notifications import csv_batch
        text = (f"WikiScholar ID,Access code,Exam link\n{self.a},Pay at bit.ly/x9,https://exam.test/1\n"
                f"{self.b},CODE-B,https://exam.test/2\n")
        p = csv_batch.prepare(text, "{Access code} {Exam link}")
        self.assertEqual([(w, h) for w, h, _ in p.flagged], [(self.a, "Access code")])
        self.assertIn(self.a, [wsid for _, wsid, _ in p.to_review(first=0)])

    def test_resend_keeps_the_values(self):
        self.run_cmd(self.write_csv(self.rows()), body="{Access code}")
        batch = SmsBatch.objects.get()
        batch.logs.filter(wikischolar_id=self.a).update(status="failed")
        new = notify.queue_resend_failed(batch, request=None)
        self.assertEqual(new.get().values, {"access code": "CODE-A"})


class SmsFromSheetPageTests(SheetRows):
    """Messages -> Send SMS from a sheet: upload, preview, then send exactly what was previewed."""
    URL = "/dashboard/messages/sms-from-sheet/"

    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def upload(self, op="preview", body=None, file=True, **extra):
        from django.core.files.uploadedfile import SimpleUploadedFile
        data = {"name": "R1 SMS - Surma", "body": body or self.BODY, "op": op, **extra}
        if file:
            with open(self.write_csv(self.rows()), "rb") as fh:
                data["file"] = SimpleUploadedFile("Surma.csv", fh.read(), content_type="text/csv")
        return self.client.post(self.URL, data)

    def test_messages_page_links_here_and_viewers_cannot_open_it(self):
        self.assertContains(self.client.get("/dashboard/messages/"), self.URL)
        self.client.force_login(self.viewer)
        self.assertNotContains(self.client.get("/dashboard/messages/"), self.URL)
        self.assertNotEqual(self.client.get(self.URL).status_code, 200)

    def test_preview_shows_counts_samples_and_placeholders_and_saves_nothing(self):
        r = self.upload(body="{WikiScholar ID} code {Access code}")
        p = r.context["prepared"]
        self.assertEqual((len(p.recipients), p.total_segments), (3, 3))
        self.assertContains(r, f"{self.a} code CODE-A")
        self.assertContains(r, 'data-insert="Access code"')
        self.assertContains(r, "WS-2027-999999")  # not found
        self.assertContains(r, "Send to 3 students")
        self.assertFalse(SmsBatch.objects.exists())

    def test_unknown_placeholder_is_explained(self):
        r = self.upload(body="{Acess code}")
        self.assertContains(r, "Unknown placeholder {Acess code}")
        self.assertNotIn("prepared", r.context)

    def send(self, preview, body=None, **extra):
        """Click Send on the page that `preview` returned."""
        ctx = preview.context
        return self.upload(op="send", body=body, file=False, fingerprint=ctx["fingerprint"],
                           recipients_hash=ctx["recipients_hash"], confirm_count=len(ctx["prepared"].recipients),
                           **extra)

    def test_send_after_preview_queues_and_sends(self):
        r = self.send(self.upload(body="{Access code}"), body="{Access code}")
        batch = SmsBatch.objects.get()
        self.assertRedirects(r, f"/dashboard/messages/{batch.batch_code}/", fetch_redirect_response=False)
        self.assertEqual(set(batch.logs.values_list("status", flat=True)), {"sent"})  # small: sent at once
        self.assertEqual(batch.filter_snapshot["file"], "Surma.csv")
        self.assertEqual(batch.created_by, self.admin)
        self.assertContains(self.client.get(f"/dashboard/messages/{batch.batch_code}/"), "Sheet: Surma.csv (5 rows")
        self.assertNotIn("sms_csv_token", self.client.session)

    def test_the_file_is_kept_in_the_cache_not_the_session(self):
        from django.core.cache import cache
        self.upload()
        token = self.client.session["sms_csv_token"]
        self.assertNotIn(self.a, json.dumps(dict(self.client.session)))
        self.assertIn(self.a, cache.get(f"sms_csv_upload:{token}")["text"])
        self.client.post(self.URL, {"op": "clear"})
        self.assertIsNone(cache.get(f"sms_csv_upload:{token}"))

    def test_another_admins_token_does_not_open_the_file(self):
        self.upload()
        token = self.client.session["sms_csv_token"]
        self.client.force_login(self.super)
        session = self.client.session
        session["sms_csv_token"] = token
        session.save()
        self.assertContains(self.upload(file=False), "Choose the CSV file")

    def test_double_click_sends_once(self):
        preview = self.upload()
        first = self.send(preview)
        second = self.send(preview)  # same click again, e.g. a second tab with the same preview
        self.assertEqual(SmsBatch.objects.count(), 1)
        self.assertEqual(first.status_code, 302)
        self.assertNotEqual(second.get("Location"), first["Location"])

    def test_lock_stops_two_requests_racing(self):
        from django.core.cache import cache
        preview = self.upload()
        fp = preview.context["fingerprint"]
        cache.add(f"sms_csv_send:{fp}:", 1, 60)  # another request is sending this right now
        r = self.send(preview)
        self.assertEqual(r["Location"], "/dashboard/messages/")
        self.assertFalse(SmsBatch.objects.exists())

    def test_sending_the_same_file_again_warns_and_needs_a_tick(self):
        self.send(self.upload())
        preview = self.upload()
        self.assertContains(preview, "already sent")
        self.assertContains(self.send(preview), "Tick “Send again anyway”")
        self.assertEqual(SmsBatch.objects.count(), 1)
        self.send(self.upload(), send_again="on")
        self.assertEqual(SmsBatch.objects.count(), 2)

    def test_recipients_changed_since_preview(self):
        from apps.registration.models import Student
        preview = self.upload()
        Student.objects.filter(wikischolar_id=self.c).update(phone="01811111111")  # same count, other number
        self.assertContains(self.send(preview), "changed since the preview")
        self.assertFalse(SmsBatch.objects.exists())

    def test_phone_from_file_is_super_admin_only_and_needs_a_tick(self):
        r = self.upload(phone_from_csv="on")
        self.assertContains(r, "Only a Super Admin")
        self.assertNotContains(self.client.get(self.URL), 'name="phone_from_csv"')
        self.client.force_login(self.super)
        preview = self.upload(phone_from_csv="on")
        self.assertContains(preview, "Yes, send to the 1 number from the file")
        self.assertContains(self.send(preview, phone_from_csv="on"), "Tick the box to confirm")
        self.send(preview, phone_from_csv="on", confirm_phones="on")
        batch = SmsBatch.objects.get()
        self.assertEqual(batch.logs.get(wikischolar_id=self.c).destination, "01999999999")
        self.assertContains(self.client.get(f"/dashboard/messages/{batch.batch_code}/"),
                            "from the file (1 differ from the records)")

    def test_unreadable_file_is_explained_and_the_page_still_opens(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        bad = f"WikiScholar ID,Access code\n{self.a},{'x' * 140000}\n".encode()
        r = self.client.post(self.URL, {"name": "x", "body": "{Access code}", "op": "preview",
                                        "file": SimpleUploadedFile("bad.csv", bad, content_type="text/csv")})
        self.assertContains(r, "of the file can")
        self.assertEqual(self.client.get(self.URL).status_code, 200)
        self.assertNotIn("sms_csv_token", self.client.session)  # a file that can't be read is not kept

    def test_upload_left_in_the_session_by_the_old_version_is_removed(self):
        session = self.client.session
        session["sms_csv_upload"] = {"text": "WikiScholar ID\nWS-1\n", "file": "old.csv"}
        session.save()
        self.client.get(self.URL)
        self.assertNotIn("sms_csv_upload", self.client.session)

    def test_message_changed_after_preview_is_not_sent(self):
        r = self.send(self.upload(body="{Access code}"), body="{Access code}!")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "changed since the preview")
        self.assertFalse(SmsBatch.objects.exists())

    @override_settings(WIKISCHOLAR=ws(INLINE_DISPATCH_MAX=1))
    def test_large_batch_is_left_for_the_cron_job(self):
        self.send(self.upload())
        self.assertEqual(SmsBatch.objects.get().logs.filter(status="queued").count(), 3)

    def test_remove_file(self):
        self.upload()
        self.client.post(self.URL, {"op": "clear"})
        r = self.upload(op="preview", file=False)
        self.assertContains(r, "Choose the CSV file")
