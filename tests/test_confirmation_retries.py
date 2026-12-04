"""Registration confirmation emails that didn't arrive: temporary bounces and blocks are logged, retried on a
schedule, and listed on Dashboard -> Undelivered confirmations with a "Resend now" button."""
import json
from datetime import timedelta

from django.conf import settings
from django.core import mail
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone

from apps.core.models import AuditLog
from apps.notifications import services as notify
from apps.notifications.models import EmailSuppression, NotificationLog
from apps.registration import services as registration
from apps.registration.models import Student

from .base import WSTestCase

GMAIL_BLOCK = ("Gmail has detected that this message is suspicious due to the nature of the content and/or the "
               "links within.")
URL = "/dashboard/messages/undelivered-confirmations/"


def confirmation_of(student):
    return NotificationLog.objects.filter(student=student, channel="email", kind="confirmation").order_by("pk")


def fail(log, at, error="Blocked: " + GMAIL_BLOCK):
    NotificationLog.objects.filter(pk=log.pk).update(status="failed", error=error, status_updated_at=at)
    log.refresh_from_db()
    return log


@override_settings(NOTIFICATIONS={**settings.NOTIFICATIONS, "WEBHOOK_TOKEN": "tok"})
class FailureReportTests(WSTestCase):
    def setUp(self):
        super().setUp()
        with self.captureOnCommitCallbacks(execute=True):
            self.student = Student.objects.get(wikischolar_id=self.register()["wikischolar_id"])
        self.log = confirmation_of(self.student).get()
        NotificationLog.objects.filter(pk=self.log.pk).update(provider_message_id="pm-1")

    def webhook(self, event):
        r = self.client.post("/notifications/webhook/email/?token=tok", json.dumps({"MessageID": "pm-1", **event}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.log.refresh_from_db()

    def test_gmail_block_is_logged_as_failed_and_not_suppressed(self):
        self.webhook({"RecordType": "Bounce", "Type": "Blocked", "Description": "Blocked", "Details": GMAIL_BLOCK})
        self.assertEqual(self.log.status, "failed")
        self.assertTrue(self.log.error.startswith("Blocked: "))
        self.assertIn("suspicious", self.log.error)
        self.assertFalse(EmailSuppression.objects.exists())  # the address itself is fine

    def test_soft_bounce_is_logged_and_transient_is_not(self):
        self.webhook({"RecordType": "Bounce", "Type": "Transient", "Description": "delayed"})
        self.assertEqual(self.log.status, "sent")  # Postmark is still trying
        self.webhook({"RecordType": "Bounce", "Type": "SoftBounce", "Description": "Mailbox full"})
        self.assertEqual((self.log.status, self.log.error), ("failed", "SoftBounce: Mailbox full"))

    def test_late_failure_report_never_undoes_a_delivery(self):
        self.webhook({"RecordType": "Delivery"})
        self.webhook({"RecordType": "Bounce", "Type": "SoftBounce", "Description": "Mailbox full"})
        self.assertEqual(self.log.status, "delivered")


class RetryTests(WSTestCase):
    def setUp(self):
        super().setUp()
        with self.captureOnCommitCallbacks(execute=True):
            self.student = Student.objects.get(wikischolar_id=self.register()["wikischolar_id"])
        self.t0 = timezone.now()
        self.first = fail(confirmation_of(self.student).get(), self.t0)
        mail.outbox.clear()

    def test_retried_after_each_wait_then_gives_up(self):
        at, log = self.t0, self.first
        for n, wait in enumerate(registration.CONFIRMATION_RETRY_WAITS, start=1):
            self.assertEqual(notify.run_retries(at + wait - timedelta(minutes=1)), 0)  # not yet
            self.assertEqual(notify.run_retries(at + wait + timedelta(minutes=1)), 1)
            new = NotificationLog.objects.get(resend_of=log)
            self.assertEqual((new.status, new.destination), ("sent", self.student.email))
            self.assertEqual(len(mail.outbox), n)
            self.assertIn(self.student.wikischolar_id, mail.outbox[-1].subject)
            at = at + wait + timedelta(minutes=1)
            log = fail(new, at)
        # 1 first try + 4 retries, all failed: no more
        self.assertEqual(notify.run_retries(at + timedelta(days=2)), 0)
        [incident] = registration.confirmation_incidents(self.t0 - timedelta(days=1))
        self.assertEqual((incident.state, len(incident.tries)), ("gave_up", 5))

    def test_a_retry_that_goes_through_ends_the_incident(self):
        notify.run_retries(self.t0 + timedelta(hours=1))
        [incident] = registration.confirmation_incidents(self.t0 - timedelta(days=1))
        self.assertEqual((incident.state, len(incident.tries)), ("sent_on_retry", 2))
        self.assertEqual(notify.run_retries(self.t0 + timedelta(days=2)), 0)

    def test_hard_bounced_address_is_not_retried_until_fixed(self):
        EmailSuppression.objects.create(email=self.student.email, reason="550 no such user")
        self.assertEqual(notify.run_retries(self.t0 + timedelta(hours=1)), 0)
        [incident] = registration.confirmation_incidents(self.t0 - timedelta(days=1))
        self.assertEqual(incident.state, "hard_bounce")
        Student.objects.filter(pk=self.student.pk).update(email="rahim.fixed@gmail.com")  # an admin fixed it
        self.assertEqual(notify.run_retries(self.t0 + timedelta(hours=1)), 1)
        self.assertEqual(mail.outbox[-1].to, ["rahim.fixed@gmail.com"])

    def test_archived_student_is_not_retried(self):
        Student.objects.filter(pk=self.student.pk).update(is_deleted=True)
        self.assertEqual(notify.run_retries(self.t0 + timedelta(hours=1)), 0)
        [incident] = registration.confirmation_incidents(self.t0 - timedelta(days=1))
        self.assertEqual(incident.state, "archived")

    def test_send_queued_runs_the_retries(self):
        NotificationLog.objects.filter(pk=self.first.pk).update(status_updated_at=self.t0 - timedelta(hours=1))
        call_command("send_queued", stdout=open("/dev/null", "w"))
        self.assertTrue(NotificationLog.objects.filter(resend_of=self.first, status="sent").exists())

    def test_confirmations_that_went_out_are_not_incidents(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.register(email="karim@gmail.com")
        self.assertEqual([i.first for i in registration.confirmation_incidents(self.t0 - timedelta(days=1))],
                         [self.first])


class DashboardTests(WSTestCase):
    def setUp(self):
        super().setUp()
        with self.captureOnCommitCallbacks(execute=True):
            self.student = Student.objects.get(wikischolar_id=self.register()["wikischolar_id"])
        self.first = fail(confirmation_of(self.student).get(), timezone.now())
        mail.outbox.clear()

    def test_page_lists_the_incident_with_its_reason_and_next_try(self):
        self.client.force_login(self.viewer)
        r = self.client.get(URL)
        self.assertContains(r, self.student.wikischolar_id)
        self.assertContains(r, "suspicious")
        self.assertContains(r, "Will try again")
        self.assertContains(r, "30 minutes, 2 hours, 8 hours and 24 hours")
        self.assertNotContains(r, "Resend now")  # viewers can't send
        self.assertEqual(self.client.post(f"{URL}{self.first.pk}/resend/").status_code, 403)
        self.assertEqual(self.client.get(URL, {"state": "gave_up"}).context["page"].object_list, [])

    def test_admin_resends_now(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(URL), "Resend now")
        r = self.client.post(f"{URL}{self.first.pk}/resend/", follow=True)
        self.assertContains(r, f"Confirmation sent again to {self.student.email}")
        self.assertEqual(NotificationLog.objects.get(resend_of=self.first).status, "sent")
        self.assertEqual(len(mail.outbox), 1)
        self.assertTrue(AuditLog.objects.filter(action="messages.confirmation_resent",
                                                entity_id=self.student.wikischolar_id).exists())
        # pressed twice: nothing more is sent
        r = self.client.post(f"{URL}{self.first.pk}/resend/", follow=True)
        self.assertContains(r, "Not sent")
        self.assertEqual(len(mail.outbox), 1)
        self.assertContains(self.client.get(URL), "Sent again")
