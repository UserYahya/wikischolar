"""MiM SMS balance warning: regular checks, low / empty / expiring warnings, emails to Super Admins,
and resending the confirmation SMS that failed while the balance was empty."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.utils import timezone

from apps.core.models import AuditLog
from apps.notifications import sms_balance
from apps.notifications.models import NotificationLog, SmsSettings
from apps.notifications.providers.base import SendResult
from apps.notifications.providers.sms import MimSmsProvider

from .base import WSTestCase

EMPTY = "MiM SMS 216: Insufficient Balance"


class BalanceCase(WSTestCase):
    def setUp(self):
        super().setUp()
        cfg = SmsSettings(pk=1, provider="mimsms", username="sms@ws.test", sender_name="WS", is_active=True)
        cfg.set_api_key("KEY")
        cfg.save()
        self.cfg = cfg
        self.balance = "5000.00 (valid until 10/12/2027)"
        self.sms_ok = True
        p1 = mock.patch.object(MimSmsProvider, "balance", lambda _self: (True, self.balance))
        p2 = mock.patch.object(MimSmsProvider, "send", lambda _self, dest, body, subject="": (
            SendResult(ok=True, provider_message_id="T1") if self.sms_ok else SendResult(ok=False, error=EMPTY)))
        for p in (p1, p2):
            p.start()
            self.addCleanup(p.stop)
        mail.outbox.clear()

    def register(self, email="rahim@gmail.com", **over):  # runs the confirmation email and SMS (after commit)
        with self.captureOnCommitCallbacks(execute=True):
            return super().register(email=email, **over)

    def alerts(self):
        return [m for m in mail.outbox if m.subject.startswith("WikiScholar: SMS")]


class CheckTests(BalanceCase):
    def test_parse(self):
        self.assertEqual(sms_balance.parse("9762.98 (valid until 10/12/2027)"),
                         (Decimal("9762.98"), timezone.datetime(2027, 12, 10).date()))
        self.assertEqual(sms_balance.parse("51"), (Decimal("51"), None))
        self.assertEqual(sms_balance.parse("nonsense"), (None, None))

    def test_checked_at_most_every_30_minutes(self):
        calls = []
        with mock.patch.object(MimSmsProvider, "balance", lambda _s: calls.append(1) or (True, "5000")):
            now = timezone.now()
            sms_balance.check(now=now)
            sms_balance.check(now=now + timedelta(minutes=10))
            self.assertEqual(len(calls), 1)
            sms_balance.check(now=now + timedelta(minutes=31))
            sms_balance.check(force=True, now=now + timedelta(minutes=32))
            self.assertEqual(len(calls), 3)

    def test_fine_balance_no_warning(self):
        sms_balance.check()
        self.assertEqual(sms_balance.status()["level"], "ok")
        self.assertEqual(self.alerts(), [])
        self.client.force_login(self.admin)
        self.assertNotContains(self.client.get("/dashboard/"), "MiM SMS balance")

    def test_low_balance_warns_once(self):
        self.balance = "800.00 (valid until 10/12/2027)"
        sms_balance.check()
        st = sms_balance.status()
        self.assertEqual((st["level"], st["amount"]), ("low", Decimal("800.00")))
        self.assertEqual([m.to for m in self.alerts()], [[self.super.email]])  # Super Admins only
        self.assertIn("৳800.00", self.alerts()[0].subject)
        self.assertEqual(NotificationLog.objects.filter(kind="alert").count(), 1)
        sms_balance.check(force=True)
        self.assertEqual(len(self.alerts()), 1)  # not again within 6 hours
        self.client.force_login(self.admin)
        self.assertContains(self.client.get("/dashboard/"), "The MiM SMS balance is low: ৳800.00")

    def test_email_can_be_turned_off(self):
        self.cfg.balance_alert_email = False
        self.cfg.save()
        self.balance = "10"
        sms_balance.check()
        self.assertEqual(sms_balance.status()["level"], "low")
        self.assertEqual(self.alerts(), [])

    def test_expiring_soon(self):
        soon = timezone.localdate() + timedelta(days=5)
        self.balance = f"5000 (valid until {soon:%d/%m/%Y})"
        sms_balance.check()
        st = sms_balance.status()
        self.assertEqual((st["level"], st["expires_in"]), ("expiring", 5))
        self.assertIn("expires on", self.alerts()[0].subject)

    def test_failed_checks_keep_the_last_reading(self):
        sms_balance.check()
        with mock.patch.object(MimSmsProvider, "balance", lambda _s: (False, "MiM SMS request failed: timed out")):
            state = sms_balance.check(force=True)
        self.assertEqual((state["ok"], state["amount"]), (False, Decimal("5000.00")))
        self.assertIn("timed out", state["error"])

    def test_estimate(self):
        t = timezone.now()
        history = [(t, Decimal("1000"), 100), (t, Decimal("970"), 200), (t, Decimal("940"), 300)]
        cost, left, days = sms_balance.estimate(Decimal("940"), history, per_day=100)
        self.assertEqual((cost, left, days), (Decimal("0.3"), 3133, 31.3))
        # a top-up in between: only the readings after it count, and too few SMS for an estimate
        history = [(t, Decimal("10"), 100), (t, Decimal("1000"), 110), (t, Decimal("990"), 130)]
        self.assertEqual(sms_balance.estimate(Decimal("990"), history, per_day=100), (None, None, None))


class EmptyBalanceTests(BalanceCase):
    def test_empty_balance_is_noticed_at_once_and_resend_works(self):
        self.sms_ok = False
        self.balance = "0.12 (valid until 10/12/2027)"
        s1 = self.register(email="a1@gmail.com")["wikischolar_id"]
        self.register(email="a2@gmail.com", phone="01812345678")
        st = sms_balance.status()
        self.assertEqual((st["level"], st["missed"]), ("out", 2))
        # (the outbox is emptied by each registration's code email, so count the logged alert emails)
        self.assertEqual(NotificationLog.objects.filter(kind="alert", destination=self.super.email).count(), 1)
        self.client.force_login(self.admin)
        page = self.client.get("/dashboard/")
        self.assertContains(page, "SMS are not being sent")
        self.assertContains(page, "2 students haven&#x27;t had their registration SMS")
        # Still empty: the resend stops at the first failure
        self.client.post("/dashboard/sms/resend-missed-confirmations/")
        self.assertEqual(NotificationLog.objects.filter(channel="sms", resend_of__isnull=False).count(), 1)
        self.assertEqual(sms_balance.status()["missed"], 2)
        # Topped up
        self.sms_ok = True
        self.balance = "3000 (valid until 10/12/2027)"
        r = self.client.post("/dashboard/sms/resend-missed-confirmations/", follow=True)
        self.assertContains(r, "Every missed registration SMS has now been sent")
        st = sms_balance.status()
        self.assertEqual((st["level"], st["missed"]), ("ok", 0))
        resent = NotificationLog.objects.filter(channel="sms", resend_of__isnull=False, status="sent")
        self.assertEqual(resent.count(), 2)
        self.assertTrue(all(log.resend_of.error == EMPTY for log in resent))
        self.assertTrue(resent.filter(wikischolar_id=s1).exists())
        self.assertNotContains(self.client.get("/dashboard/"), "registration SMS")
        # nothing is sent twice
        self.client.post("/dashboard/sms/resend-missed-confirmations/")
        self.assertEqual(resent.count(), 2)
        self.assertEqual(AuditLog.objects.filter(action="messages.confirmation_sms_resent").count(), 3)

    def test_a_later_sms_counts_as_received(self):
        self.sms_ok = False
        self.register()
        self.assertEqual(sms_balance.status()["missed"], 1)
        self.sms_ok = True
        log = NotificationLog.objects.get(channel="sms")
        from apps.registration.services import send_confirmation_sms
        send_confirmation_sms(log.student)  # e.g. sent again some other way
        self.assertEqual(sms_balance.status()["missed"], 0)
        self.assertIsNone(cache.get(sms_balance.OUT_KEY))  # a successful SMS ends "empty"

    def test_viewer_cannot_resend(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.post("/dashboard/sms/resend-missed-confirmations/").status_code, 403)


class SettingsTests(BalanceCase):
    def test_card_and_warning_settings(self):
        self.client.force_login(self.super)
        r = self.client.post("/dashboard/settings/email/", {"op": "sms_balance"}, follow=True)
        self.assertContains(r, "MiM SMS balance: ৳5,000.00")
        self.assertContains(r, "valid until 10 Dec 2027")
        r = self.client.post("/dashboard/settings/email/", {"op": "sms_alert", "alert-balance_alert_below": "6000",
                                                            "alert-balance_alert_email": "on"})
        self.assertEqual(r.status_code, 302)
        self.cfg.refresh_from_db()
        self.assertEqual(self.cfg.balance_alert_below, Decimal("6000"))
        self.assertTrue(AuditLog.objects.filter(action="settings.sms_alert_changed").exists())
        self.assertEqual(sms_balance.status()["level"], "low")
        r = self.client.post("/dashboard/settings/email/", {"op": "sms_alert", "alert-balance_alert_below": "-5"})
        self.assertContains(r, "Enter an amount from 0 to 1,000,000.")

    def test_worker_checks_the_balance(self):
        from django.core.management import call_command
        call_command("send_queued", stdout=mock.MagicMock())
        self.assertEqual(sms_balance.status()["amount"], Decimal("5000.00"))
