"""Backup email service: when the main service fails to send (e.g. Google answers 550 or 421), the
email is retried through the backup service, so registration keeps working during a block.

The two services are faked at the wire: the main one is Google Mail over SMTP (Django's SMTP backend
is patched), the backup is Brevo's HTTPS API (urlopen is patched)."""
import contextlib
import io
import json
import smtplib
import time
import urllib.error
from unittest import mock

from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.test import override_settings

from apps.core.models import AuditLog
from apps.notifications import failover
from apps.notifications import services as notify
from apps.notifications.models import EmailBatch, EmailSettings, NotificationLog
from apps.registration import services as registration
from apps.registration.models import Student

from .base import WSTestCase

LIMIT = smtplib.SMTPDataError(550, b"5.4.5 Daily user sending limit exceeded. w12sm1234567")
LATER = smtplib.SMTPServerDisconnected("421 4.7.0 Try again later, closing connection.")
BREVO_DOWN = urllib.error.HTTPError("u", 401, "Unauthorized", {}, io.BytesIO(b'{"message": "Key not found"}'))


def service(pk, provider, **over):
    row = EmailSettings(pk=pk, provider=provider, from_name="WikiScholar", is_active=True, **over)
    row.set_password("secret")
    row.save()
    return row


class Wire:
    """Records what reached each service and makes it answer as told (None = accept the email)."""

    def __init__(self, main=None, backup=None):
        self.main, self.backup = main, backup
        self.main_sent, self.backup_sent, self.order = [], [], []

    def smtp(self, backend, messages):
        self.order.append("main")
        if self.main is not None:
            raise self.main
        self.main_sent.extend(messages)
        return len(messages)

    def brevo(self, req, timeout):
        self.order.append("backup")
        if self.backup is not None:
            raise self.backup
        self.backup_sent.append(json.loads(req.data))

        class Resp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b'{"messageId": "<brevo-1@smtp-relay.mailin.fr>"}'
        return Resp()

    @contextlib.contextmanager
    def on(self):
        # a plain function, so Django's SMTP backend passes itself as the first argument
        def smtp(backend, messages):
            return self.smtp(backend, messages)
        with mock.patch("django.core.mail.backends.smtp.EmailBackend.send_messages", smtp), \
                mock.patch("apps.notifications.backends.urllib.request.urlopen", self.brevo):
            yield self


class FailoverCase(WSTestCase):
    def setUp(self):
        super().setUp()
        self.main = service(1, "gmail", username="ws@gmail.com", from_email="ws@gmail.com",
                            reply_to="help@wikimedia.org.bd")
        self.backup = service(2, "brevo_api", from_email="noreply@wikischolar.bd")
        self.n = 0

    def send_otp(self, email=None):
        """Ask for a verification code as the public form does; returns (response, the log row)."""
        self.n += 1
        email = email or f"guardian{self.n}@gmail.com"
        self.client.get("/")
        r = self.post_json("/api/registration/email/send-otp/", {"email": email})
        return r, NotificationLog.objects.filter(destination=email, kind="otp").order_by("-pk").first()


class RegistrationEmailTests(FailoverCase):
    def test_550_from_google_is_retried_through_the_backup(self):
        with Wire(main=LIMIT).on() as wire:
            r, log = self.send_otp("rahim@gmail.com")
        self.assertEqual(r.status_code, 200, r.content)  # the registrant gets the code
        self.assertEqual(wire.order, ["main", "backup"])
        self.assertEqual((log.status, log.provider, log.error), ("sent", "django-mail-backup", ""))
        self.assertEqual(log.provider_message_id, "brevo-1@smtp-relay.mailin.fr")  # Brevo's delivery reports match
        sent = wire.backup_sent[0]
        self.assertEqual(sent["to"], [{"email": "rahim@gmail.com"}])
        self.assertEqual(sent["sender"], {"email": "noreply@wikischolar.bd", "name": "WikiScholar"})  # the backup's own
        self.assertEqual(sent["replyTo"], {"email": "help@wikimedia.org.bd"})  # the main service's Reply-to
        self.assertRegex(sent["textContent"], r"\b\d{6}\b")  # the same email, code included
        status = failover.status()
        self.assertTrue(status["resting"])
        self.assertIn("Daily user sending limit exceeded", status["error"])

    def test_421_from_google_is_retried_too(self):
        with Wire(main=LATER).on() as wire:
            r, log = self.send_otp()
        self.assertEqual((r.status_code, log.status, log.provider), (200, "sent", "django-mail-backup"))
        self.assertEqual(wire.order, ["main", "backup"])
        self.assertIn("421", failover.status()["error"])

    def test_any_other_failure_is_retried_too(self):
        for error in (smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted"),
                      TimeoutError("timed out"), OSError(101, "Network is unreachable")):
            cache.clear()
            with Wire(main=error).on() as wire:
                r, log = self.send_otp()
            self.assertEqual((r.status_code, log.status, wire.order), (200, "sent", ["main", "backup"]), error)

    def test_main_service_rests_then_is_tried_again(self):
        with Wire(main=LIMIT).on():
            self.send_otp()
        # during the rest: straight to the backup, the blocked service isn't asked
        with Wire(main=LIMIT).on() as wire:
            r, log = self.send_otp()
        self.assertEqual((r.status_code, wire.order, log.provider), (200, ["backup"], "django-mail-backup"))
        # 10 minutes later the main service is tried again; it works, so the incident is over
        later = time.time() + 10 * 60 + 1
        with mock.patch("apps.notifications.failover.time.time", return_value=later), Wire().on() as wire:
            r, log = self.send_otp()
            self.assertEqual((r.status_code, wire.order, log.provider), (200, ["main"], "django-mail"))
            status = failover.status()
            self.assertFalse(status["resting"])
            self.assertIsNotNone(status["recovered_at"])
            self.assertEqual(wire.main_sent[0].reply_to, ["help@wikimedia.org.bd"])
        # ...and if it had still been blocked, the backup would have taken over again
        cache.clear()
        with Wire(main=LIMIT).on():
            self.send_otp()
        with mock.patch("apps.notifications.failover.time.time", return_value=later), Wire(main=LIMIT).on() as wire:
            r, log = self.send_otp()
            self.assertEqual((r.status_code, wire.order, log.provider), (200, ["main", "backup"], "django-mail-backup"))
            self.assertTrue(failover.status()["resting"])

    def test_both_services_failing_is_reported_with_both_reasons(self):
        with Wire(main=LIMIT, backup=BREVO_DOWN).on() as wire:
            r, log = self.send_otp()
        self.assertEqual(r.status_code, 502)
        self.assertEqual(r.json()["error"], "send_failed")
        self.assertEqual(wire.order, ["main", "backup"])
        self.assertEqual(log.status, "failed")
        self.assertIn("Main service: (550", log.error)
        self.assertIn("Backup service: Brevo API error 401: Key not found", log.error)

    def test_while_resting_the_main_service_is_still_the_last_resort(self):
        failover.main_failed("550 limit")
        with Wire(backup=BREVO_DOWN).on() as wire:  # the backup breaks; the main service works again
            r, log = self.send_otp()
        self.assertEqual((r.status_code, wire.order), (200, ["backup", "main"]))
        self.assertEqual((log.status, log.provider), ("sent", "django-mail"))
        self.assertFalse(failover.main_is_resting())  # it answered, so it is used first again
        failover.main_failed("550 limit")
        with Wire(main=LIMIT, backup=BREVO_DOWN).on() as wire:
            r, log = self.send_otp()
        self.assertEqual((r.status_code, wire.order, log.status), (502, ["backup", "main"], "failed"))
        self.assertIn("Backup service:", log.error)
        self.assertIn("Main service:", log.error)

    def test_an_address_the_server_refuses_does_not_rest_the_main_service(self):
        unknown = smtplib.SMTPRecipientsRefused({"nobody@example.org": (550, b"5.1.1 The email account does not exist")})
        with Wire(main=unknown).on() as wire:
            r, log = self.send_otp("nobody@example.org")
        self.assertEqual((r.status_code, wire.order, log.provider), (200, ["main", "backup"], "django-mail-backup"))
        self.assertIsNone(failover.status())
        # a refusal at the same stage that is about the service (the sending limit) does rest it
        limit = smtplib.SMTPRecipientsRefused({"a@example.org": (550, b"5.4.5 Daily user sending limit exceeded")})
        with Wire(main=limit).on():
            self.send_otp()
        self.assertTrue(failover.main_is_resting())

    def test_confirmation_and_change_notice_use_the_backup(self):
        EmailSettings.objects.all().delete()
        student = Student.objects.get(wikischolar_id=self.register()["wikischolar_id"])
        self.main, self.backup = service(1, "gmail", username="ws@gmail.com", from_email="ws@gmail.com"), \
            service(2, "brevo_api", from_email="noreply@wikischolar.bd")
        with Wire(main=LIMIT).on() as wire:
            registration.send_confirmation(student)
        log = student.notifications.get(kind="confirmation", channel="email", provider="django-mail-backup")
        self.assertEqual(log.status, "sent")
        self.assertIn(student.wikischolar_id, wire.backup_sent[0]["textContent"])
        self.assertEqual(wire.backup_sent[0]["replyTo"], {"email": "info@wikischolar.bd"})  # no saved Reply-to: default

    def test_main_settings_that_cannot_be_used_also_fall_back(self):
        real = EmailSettings.connection

        def connection(row):
            if row.pk == EmailSettings.MAIN_PK:
                raise RuntimeError("cannot build the connection")
            return real(row)
        with mock.patch.object(EmailSettings, "connection", connection), Wire().on() as wire:
            r, log = self.send_otp()
            self.assertEqual((r.status_code, wire.order, log.provider), (200, ["backup"], "django-mail-backup"))
            self.assertIn("Email settings could not be used: cannot build the connection", failover.status()["error"])
            # without a backup service such an error is raised, exactly as it always was
            EmailSettings.objects.filter(pk=2).update(is_active=False)
            cache.clear()
            with self.assertRaises(RuntimeError):
                self.send_otp()

    @override_settings(WIKISCHOLAR={**settings.WIKISCHOLAR, "EMAIL_FAILOVER_REST_MINUTES": 0})
    def test_rest_can_be_switched_off(self):
        with Wire(main=LIMIT).on():
            self.send_otp()
        with Wire(main=LIMIT).on() as wire:
            r, _ = self.send_otp()
        self.assertEqual((r.status_code, wire.order), (200, ["main", "backup"]))  # always the main service first

    def test_cache_outage_never_stops_email(self):
        with mock.patch("apps.notifications.failover.cache") as broken, Wire(main=LIMIT).on() as wire:
            broken.get.side_effect = broken.set.side_effect = ConnectionError("cache down")
            with self.assertLogs("apps.notifications.email", level="ERROR"):
                r, log = self.send_otp()
        self.assertEqual((r.status_code, wire.order, log.status), (200, ["main", "backup"], "sent"))


    def test_failed_cache_query_does_not_break_a_surrounding_transaction(self):
        """Bulk messages are sent inside a transaction; with the database cache a failing cache query
        must not leave that transaction unusable."""
        from django.db import connection, transaction

        def bad_query(key):
            with connection.cursor() as cursor:
                cursor.execute("SELECT * FROM no_such_cache_table")
        with mock.patch("apps.notifications.failover.cache") as broken:
            broken.get.side_effect = bad_query
            with transaction.atomic(), self.assertLogs("apps.notifications.email", level="ERROR"):
                self.assertFalse(failover.main_is_resting())
                self.assertTrue(EmailSettings.objects.filter(pk=1).exists())  # the transaction still works

    def test_short_names(self):
        self.assertEqual((self.main.short_name, self.backup.short_name), ("Google Mail", "Brevo (API)"))
        self.assertEqual(EmailSettings(provider="smtp", host="mail.example.org").short_name, "mail.example.org")


class WithoutBackupTests(FailoverCase):
    """No backup service (none saved, or switched off): everything behaves exactly as before."""

    def test_no_backup_row(self):
        EmailSettings.objects.filter(pk=2).delete()
        with Wire(main=LIMIT).on() as wire:
            r, log = self.send_otp()
        self.assertEqual((r.status_code, wire.order), (502, ["main"]))
        self.assertEqual((log.status, log.provider), ("failed", "django-mail"))
        self.assertIn("Daily user sending limit exceeded", log.error)
        self.assertIsNone(failover.status())

    def test_backup_switched_off_or_console(self):
        for change in ({"is_active": False}, {"provider": "console"}):
            EmailSettings.objects.filter(pk=2).update(is_active=True, provider="brevo_api")
            EmailSettings.objects.filter(pk=2).update(**change)
            self.assertIsNone(EmailSettings.backup())
            with Wire(main=LIMIT).on() as wire:
                r, _ = self.send_otp()
            self.assertEqual((r.status_code, wire.order), (502, ["main"]), change)

    def test_main_service_working_never_touches_the_backup(self):
        with Wire().on() as wire:
            r, log = self.send_otp()
        self.assertEqual((r.status_code, wire.order, log.provider), (200, ["main"], "django-mail"))
        self.assertIsNone(failover.status())

    def test_backup_also_covers_the_server_default_email(self):
        EmailSettings.objects.filter(pk=1).update(is_active=False)  # main = the server's EMAIL_* settings
        with mock.patch("django.core.mail.backends.locmem.EmailBackend.send_messages",
                        side_effect=smtplib.SMTPDataError(421, b"4.7.0 Try again later")), Wire().on() as wire:
            r, log = self.send_otp()
        self.assertEqual((r.status_code, wire.order, log.provider), (200, ["backup"], "django-mail-backup"))
        self.assertEqual(wire.backup_sent[0]["replyTo"], {"email": "info@wikischolar.bd"})


class BulkTests(WSTestCase):
    def setUp(self):
        super().setUp()
        for i in range(3):
            self.register(email=f"s{i}@gmail.com")
        service(1, "gmail", username="ws@gmail.com", from_email="ws@gmail.com")
        service(2, "brevo_api", from_email="noreply@wikischolar.bd")
        self.client.force_login(self.admin)

    def compose(self):
        return self.client.post("/dashboard/messages/compose/", {
            "name": "Exam invite", "channel": "email", "subject": "Hi {name}", "body": "Dear {name}",
            "opted_in_only": "on", "confirm_count": 3})

    def test_bulk_messages_do_not_use_the_backup_by_default(self):
        with Wire(main=LIMIT).on() as wire:
            self.compose()
        self.assertEqual(wire.order, ["main"] * 3)  # the backup's quota is kept for registration
        logs = EmailBatch.objects.get().logs
        self.assertEqual(set(logs.values_list("status", "provider")), {("failed", "django-mail")})
        self.assertIsNone(failover.status())
        # a registrant asking for a code right now still gets it through the backup
        self.client.logout()
        self.client.get("/")
        with Wire(main=LIMIT).on() as wire:
            r = self.post_json("/api/registration/email/send-otp/", {"email": "new@gmail.com"})
        self.assertEqual((r.status_code, wire.order), (200, ["main", "backup"]))

    def test_bulk_messages_use_the_backup_when_allowed(self):
        EmailSettings.objects.filter(pk=2).update(backup_for_bulk=True)
        with Wire(main=LIMIT).on() as wire:
            self.compose()
        self.assertEqual(wire.order, ["main", "backup", "backup", "backup"])  # the main service rests after one failure
        self.assertEqual(set(EmailBatch.objects.get().logs.values_list("status", "provider")),
                         {("sent", "django-mail-backup")})
        self.assertEqual(len(wire.backup_sent), 3)


class DashboardTests(WSTestCase):
    URL = "/dashboard/settings/email/"

    def setUp(self):
        super().setUp()
        self.client.force_login(self.super)
        service(1, "gmail", username="ws@gmail.com", from_email="ws@gmail.com")

    def backup_form(self, **over):
        data = {"op": "backup_save", "backup-provider": "brevo_api", "backup-username": "",
                "backup-password": "xkeysib-backup-secret", "backup-from_email": "noreply@wikischolar.bd",
                "backup-from_name": "WikiScholar", "backup-host": "", "backup-port": 587,
                "backup-security": "starttls", "backup-is_active": "on"}
        data.update(over)
        return data

    def test_save_backup_service(self):
        r = self.client.post(self.URL, self.backup_form())
        self.assertRedirects(r, self.URL + "#backup", fetch_redirect_response=False)
        backup = EmailSettings.backup()
        self.assertEqual((backup.pk, backup.provider, backup.backup_for_bulk), (2, "brevo_api", False))
        self.assertNotIn("xkeysib-backup-secret", backup.password_encrypted)
        self.assertEqual(backup.connection().api_key, "xkeysib-backup-secret")
        main = EmailSettings.active()
        self.assertEqual((main.pk, main.provider, main.username), (1, "gmail", "ws@gmail.com"))  # untouched
        log = AuditLog.objects.get(action="settings.email_backup_updated")
        self.assertEqual(log.after["role"], "backup")
        self.assertNotIn("xkeysib-backup-secret", str(log.after) + str(log.meta))
        # a blank key on a later save keeps the stored one; the bulk option is saved
        self.client.post(self.URL, self.backup_form(**{"backup-password": "", "backup-backup_for_bulk": "on"}))
        backup = EmailSettings.backup()
        self.assertEqual((backup.connection().api_key, backup.backup_for_bulk), ("xkeysib-backup-secret", True))
        page = self.client.get(self.URL)
        self.assertContains(page, "Backup: Brevo (API)")
        self.assertContains(page, 'id="backupSettings"')

    def test_backup_form_rules(self):
        r = self.client.post(self.URL, self.backup_form(**{"backup-provider": "console"}))
        self.assertIn("provider", r.context["backup_form"].errors)  # the console is not a backup
        r = self.client.post(self.URL, self.backup_form(**{"backup-provider": "gmail", "backup-username": "WS@gmail.com",
                                                           "backup-password": "app-password"}))
        self.assertIn("main service's own account", r.context["backup_form"].errors["username"][0])
        r = self.client.post(self.URL, self.backup_form(**{"backup-password": ""}))
        self.assertIn("password", r.context["backup_form"].errors)  # nothing saved yet
        self.assertFalse(EmailSettings.objects.filter(pk=2).exists())
        r = self.client.post(self.URL, self.backup_form(**{"backup-provider": "gmail", "backup-username": "other@gmail.com",
                                                           "backup-password": "app-password"}))
        self.assertEqual(r.status_code, 302)  # another Google account is fine
        self.assertFalse(r.context)

    def test_tests_use_one_service_only(self):
        self.client.post(self.URL, self.backup_form())
        with Wire(main=LIMIT).on() as wire:
            r = self.client.post(self.URL, {"op": "test", "to": "me@example.org"}, follow=True)
        self.assertEqual(wire.order, ["main"])  # a test of the main service shows its own error
        self.assertContains(r, "Daily user sending limit exceeded")
        with Wire(main=LIMIT).on() as wire:
            r = self.client.post(self.URL, {"op": "backup_test", "backup_test-to": "me@example.org"}, follow=True)
        self.assertEqual(wire.order, ["backup"])
        self.assertContains(r, "through the backup service")
        self.assertEqual(wire.backup_sent[0]["to"], [{"email": "me@example.org"}])
        self.assertTrue(AuditLog.objects.filter(action="settings.email_backup_tested", meta__ok=True).exists())
        with Wire(main=LIMIT).on() as wire:  # Dashboard -> System emails -> Send test to me
            self.client.post("/dashboard/settings/system-emails/", {"op": "test", "key": "registration.otp"})
        self.assertEqual(wire.order, ["main"])
        self.assertIsNone(failover.status())  # tests never start a rest

    def test_failure_is_shown_and_can_be_reset(self):
        self.client.post(self.URL, self.backup_form())
        self.assertNotContains(self.client.get(self.URL), 'id="failoverStatus"')
        self.client.logout()
        self.client.get("/")
        with Wire(main=LIMIT).on():
            self.post_json("/api/registration/email/send-otp/", {"email": "rahim@gmail.com"})
        self.client.force_login(self.super)
        page = self.client.get(self.URL)
        self.assertContains(page, "The main email service is failing.")
        self.assertContains(page, "Daily user sending limit exceeded")
        self.assertContains(page, "Try the main service again now")
        self.assertContains(self.client.get("/dashboard/"), "The main email service is failing")
        self.client.force_login(self.viewer)  # a viewer sees the notice, without the settings link
        self.assertNotContains(self.client.get("/dashboard/"), "/dashboard/settings/email/")
        self.client.force_login(self.super)
        self.client.post(self.URL, {"op": "failover_reset"})
        self.assertIsNone(failover.status())
        self.assertTrue(AuditLog.objects.filter(action="settings.email_failover_reset").exists())
        self.assertNotContains(self.client.get("/dashboard/"), "The main email service is failing")

    def test_saving_the_main_settings_ends_the_rest(self):
        self.client.post(self.URL, self.backup_form())
        failover.main_failed("550 limit")
        self.client.post(self.URL, {"op": "save", "provider": "gmail", "username": "ws@gmail.com", "password": "",
                                    "from_email": "ws@gmail.com", "from_name": "WikiScholar", "host": "", "port": 587,
                                    "security": "starttls", "is_active": "on"})
        self.assertFalse(failover.main_is_resting())

    def test_only_super_admin_can_change_the_backup(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(self.URL, self.backup_form()).status_code, 403)
        self.assertFalse(EmailSettings.objects.filter(pk=2).exists())

    def test_recovered_notice(self):
        self.client.post(self.URL, self.backup_form())
        failover.main_failed("421 try later")
        failover.main_ok()
        self.assertContains(self.client.get(self.URL), "has been working again since")
        self.assertNotContains(self.client.get("/dashboard/"), "The main email service is failing")


class OldBehaviourTests(WSTestCase):
    def test_no_saved_services_at_all(self):
        self.client.get("/")
        r = self.post_json("/api/registration/email/send-otp/", {"email": "rahim@gmail.com"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        log = NotificationLog.objects.get(kind="otp")
        self.assertEqual((log.status, log.provider), ("sent", "django-mail"))
        self.assertEqual(notify.email_backup_status(), {"backup": None, "failure": None, "cooldowns": [], "cooling": []})


class PostmarkAndBounceWithBackupTests(WSTestCase):
    def test_postmark_inactive_recipient_is_about_the_address_not_the_service(self):
        import io
        import urllib.error
        from unittest import mock

        from apps.notifications.backends import PostmarkApiBackend, RecipientRefused
        from apps.notifications.providers.email import _about_the_address
        err = urllib.error.HTTPError("u", 422, "Unprocessable", {}, io.BytesIO(
            b'{"ErrorCode": 406, "Message": "You tried to send to recipient(s) that have been marked as inactive."}'))
        with mock.patch("apps.notifications.backends.urllib.request.urlopen", side_effect=err):
            with self.assertRaises(RecipientRefused) as ctx:
                PostmarkApiBackend(api_key="t")._post({})
        self.assertTrue(_about_the_address(ctx.exception))
        self.assertFalse(_about_the_address(RuntimeError("Postmark API error 401: bad token")))

    def test_bounced_address_is_not_sent_through_the_backup_either(self):
        from unittest import mock

        from apps.notifications import services as notify
        from apps.notifications.models import EmailSuppression
        EmailSuppression.objects.create(email="gone@gmail.com", reason="no such user")
        with mock.patch("apps.notifications.providers.email.DjangoMailProvider.send") as send:
            log = notify.send_transactional_email("otp", "gone@gmail.com", "Code", "123456")
        send.assert_not_called()
        self.assertEqual(log.status, "failed")
        self.assertIn("hard-bounced", log.error)


class BlockedCodeResendTests(FailoverCase):
    """Gmail blocks a code the main service (Postmark) had already accepted: the block arrives later by
    webhook, and a new code for the same verification goes out through the backup service."""

    def block(self, log, kind="Blocked"):
        notify.apply_delivery_event("email", *notify.normalize_event({
            "RecordType": "Bounce", "Type": kind, "MessageID": log.provider_message_id,
            "Description": "Gmail blocked it", "Details": "500 4.7.0 suspicious"}))
        log.refresh_from_db()

    def code_in(self, payload):
        import re
        return re.search(r"\b(\d{6})\b", payload["textContent"]).group(1)

    def send_code(self, wire):
        r, log = self.send_otp()
        self.assertEqual((r.status_code, log.provider, wire.backup_sent), (200, "django-mail", []))
        old = __import__("re").search(r"\b(\d{6})\b", wire.main_sent[-1].body).group(1)
        return r.json()["verification_id"], log, old

    def verify(self, vid, code):
        return self.post_json("/api/registration/email/verify-otp/", {"verification_id": vid, "code": code}).json()

    def test_blocked_code_is_resent_through_the_backup_with_a_new_code(self):
        with Wire().on() as wire:
            vid, log, old = self.send_code(wire)
            self.block(log)
            self.assertEqual(log.status, "failed")
            self.assertEqual(notify.run_retries(), 1)
            self.assertEqual(notify.run_retries(), 0)  # only once
        (payload,) = wire.backup_sent
        self.assertEqual(payload["to"], [{"email": log.destination}])
        new = self.code_in(payload)
        resent = NotificationLog.objects.get(resend_of=log)
        self.assertEqual((resent.provider, resent.status, resent.kind), ("django-mail-backup", "sent", "otp"))
        self.assertFalse(failover.look()[0])  # the main service is not rested for it
        if new != old:
            self.assertEqual(self.verify(vid, old)["error"], "wrong_code")
        self.assertEqual(self.verify(vid, new), {"verified": True})

    def test_no_resend_without_a_backup_or_for_other_bounces(self):
        with Wire().on() as wire:
            _, log, _ = self.send_code(wire)
            self.block(log, kind="SoftBounce")  # inbox full: sending again won't help
            self.assertEqual(notify.run_retries(), 0)
            self.backup.is_active = False
            self.backup.save()
            _, log2, _ = self.send_code(wire)
            self.block(log2)
            self.assertEqual(notify.run_retries(), 0)
        self.assertEqual(wire.backup_sent, [])
        self.assertIn("No backup", NotificationLog.objects.get(resend_of=log2).error)

    def test_no_resend_when_a_newer_code_exists_or_the_code_is_used_up(self):
        with Wire().on() as wire:
            _, log, _ = self.send_code(wire)
            self.client.get("/")
            self.post_json("/api/registration/email/send-otp/", {"email": log.destination})  # asked again
            self.block(log)
            self.assertEqual(notify.run_retries(), 0)
            vid, log2, old = self.send_code(wire)
            self.assertEqual(self.verify(vid, old), {"verified": True})
            self.block(log2)
            self.assertEqual(notify.run_retries(), 0)
        self.assertEqual(wire.backup_sent, [])

    def test_a_block_of_the_backups_own_email_is_not_resent(self):
        with Wire().on() as wire:
            _, log, _ = self.send_code(wire)
            NotificationLog.objects.filter(pk=log.pk).update(provider="django-mail-backup")
            self.block(log)
            self.assertEqual(notify.run_retries(), 0)
        self.assertEqual(wire.backup_sent, [])
