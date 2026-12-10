"""Cooldown after repeated blocks: when receiving servers (e.g. Gmail) keep blocking what the main email
service sent, emails to that provider skip the main service for a while and go through the backup
(apps/notifications/failover.py note_block / cooling_for)."""
import time
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.utils import timezone

from apps.core.models import AuditLog
from apps.notifications import failover
from apps.notifications import services as notify
from apps.notifications.models import EmailCooldownSettings, NotificationLog
from apps.notifications.providers.email import DjangoMailProvider

import io
import urllib.error

from .test_email_failover import FailoverCase, Wire


class CooldownCase(FailoverCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.seq = 0

    def sent(self, email, provider="django-mail", created=None):
        self.seq += 1
        log = NotificationLog.objects.create(channel="email", kind="otp", destination=email, status="sent",
                                             provider=provider, provider_message_id=f"pm-{self.seq}")
        if created:
            NotificationLog.objects.filter(pk=log.pk).update(created_at=created)
        return log

    def block(self, log):
        notify.apply_delivery_event("email", *notify.normalize_event({
            "RecordType": "Bounce", "Type": "Blocked", "MessageID": log.provider_message_id,
            "Description": "Blocked from this ISP", "Details": "500 4.7.0 Gmail has detected"}))

    def blocks(self, n, domain="gmail.com", **kw):
        for _ in range(n):
            self.block(self.sent(f"s{self.seq + 1}@{domain}", **kw))

    def route(self, email):
        with Wire().on() as wire:
            result = DjangoMailProvider().send(email, "Your code is 123456", "Code", purpose="transactional")
        return wire.order, result


class CooldownTests(CooldownCase):
    def test_five_blocks_start_a_gmail_cooldown(self):
        self.blocks(4)
        self.assertIsNone(failover.cooling_for("new@gmail.com"))
        self.assertEqual(self.route("new@gmail.com")[0], ["main"])
        self.blocks(1)
        self.assertEqual(failover.cooling_for("new@gmail.com")["group"], "gmail")
        order, result = self.route("new@gmail.com")
        self.assertEqual((order, result.provider), (["backup"], "django-mail-backup"))
        self.assertTrue(AuditLog.objects.filter(action="messages.email_cooldown_started", entity_id="gmail").exists())

    def test_other_providers_keep_the_main_service(self):
        self.blocks(5)
        self.assertEqual(self.route("someone@yahoo.com")[0], ["main"])
        self.assertEqual(self.route("x@googlemail.com")[0], ["backup"])

    def test_blocks_outside_the_time_span_do_not_count(self):
        self.blocks(4)
        NotificationLog.objects.update(status_updated_at=timezone.now() - timedelta(minutes=11))
        self.blocks(1)
        self.assertIsNone(failover.cooling_for("new@gmail.com"))

    def test_blocks_of_backup_emails_do_not_count(self):
        self.blocks(5, provider="django-mail-backup")
        self.assertIsNone(failover.cooling_for("new@gmail.com"))

    def test_after_the_cooldown_main_is_used_and_late_reports_do_not_restart_it(self):
        self.blocks(5)
        later = time.time() + 31 * 60
        with mock.patch("apps.notifications.failover.time.time", return_value=later):
            self.assertEqual(self.route("new@gmail.com")[0], ["main"])
            # late reports for codes sent before the cooldown ended
            self.blocks(5)
            self.assertIsNone(failover.cooling_for("new@gmail.com"))
            # new codes, created after it ended, blocked again: the cycle repeats
            from datetime import datetime, timezone as tz
            created = datetime.fromtimestamp(later + 5, tz=tz.utc)
            self.blocks(5, created=created)
            self.assertEqual(failover.cooling_for("new@gmail.com")["group"], "gmail")

    def test_two_providers_cool_down_everything(self):
        self.blocks(5)
        self.assertEqual(self.route("a@yahoo.com")[0], ["main"])
        self.blocks(5, domain="yahoo.com")
        self.assertEqual(failover.cooling_for("a@school.edu.bd")["group"], "*")
        self.assertEqual(self.route("a@school.edu.bd")[0], ["backup"])

    def test_many_blocks_spread_over_providers_cool_down_everything(self):
        self.blocks(3)
        self.blocks(3, domain="yahoo.com")
        self.assertIsNone(failover.cooling_for("a@outlook.com"))
        self.blocks(2, domain="outlook.com")
        self.assertEqual(failover.cooling_for("a@outlook.com")["group"], "*")

    def test_backup_failing_falls_back_to_main_and_is_flagged(self):
        self.blocks(5)
        with Wire(backup=urllib.error.HTTPError("u", 401, "Unauthorized", {}, io.BytesIO(b'{"message": "Key not found"}'))).on() as wire:
            result = DjangoMailProvider().send("new@gmail.com", "Code 123456", "Code", purpose="transactional")
        self.assertEqual((wire.order, result.ok), (["backup", "main"], True))
        self.assertIsNotNone(failover.cooldowns()[0]["backup_failed_at"])

    def test_nothing_happens_without_backup_or_when_switched_off(self):
        EmailCooldownSettings.objects.create(pk=1, enabled=False)
        self.blocks(5)
        self.assertIsNone(failover.cooling_for("new@gmail.com"))
        EmailCooldownSettings.objects.filter(pk=1).update(enabled=True)
        self.backup.is_active = False
        self.backup.save()
        self.blocks(5)
        self.assertIsNone(failover.cooling_for("new@gmail.com"))

    def test_bulk_without_backup_for_bulk_still_uses_main(self):
        self.blocks(5)
        with Wire().on() as wire:
            DjangoMailProvider().send("new@gmail.com", "Hi", "Hi", purpose="bulk")
        self.assertEqual(wire.order, ["main"])

    def test_cooldowns_survive_the_groups_list_expiring(self):
        """The list of groups was kept a day from the first cooldown only: after that the dashboard
        showed none, and the 'providers at once' trigger couldn't count them."""
        self.blocks(5)
        cache.delete(failover.GROUPS_KEY)  # as if it had expired
        self.assertEqual([c["group"] for c in failover.cooldowns()], ["gmail"])  # named providers are checked
        failover.backup_failed("gmail")  # any further write renews the list
        self.assertEqual(cache.get(failover.GROUPS_KEY), ["gmail"])
        cache.delete(failover.GROUPS_KEY)
        self.blocks(5, domain="yahoo.com")  # Gmail + Yahoo at once still cools down everything
        self.assertEqual(failover.cooling_for("a@school.edu.bd")["group"], "*")

    def test_settings_are_used(self):
        EmailCooldownSettings.objects.create(pk=1, blocks=2, cooldown_minutes=5)
        self.blocks(2)
        c = failover.cooling_for("new@gmail.com")
        self.assertAlmostEqual(c["until"] - c["at"], 300, delta=1)


class CooldownDashboardTests(CooldownCase):
    def setUp(self):
        super().setUp()
        from django.urls import reverse
        self.URL = reverse("dashboard:email_settings")

    def test_save_settings_end_cooldown_and_permissions(self):
        self.client.force_login(self.super)
        r = self.client.post(self.URL, {"op": "cooldown_save", "cooldown-enabled": "on", "cooldown-blocks": 4,
                                        "cooldown-window_minutes": 10, "cooldown-cooldown_minutes": 30,
                                        "cooldown-all_providers_at": 2, "cooldown-all_blocks": 8})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(EmailCooldownSettings.current().blocks, 4)
        self.assertTrue(AuditLog.objects.filter(action="settings.email_cooldown_changed").exists())

        self.blocks(4)
        page = self.client.get(self.URL).content.decode()
        self.assertIn("Gmail: backup only until", page)
        self.client.post(self.URL, {"op": "cooldown_end", "group": "gmail"})
        self.assertIsNone(failover.cooling_for("new@gmail.com"))
        self.assertTrue(AuditLog.objects.filter(action="settings.email_cooldown_ended").exists())

        r = self.client.post(self.URL, {"op": "cooldown_save", "cooldown-blocks": 0, "cooldown-window_minutes": 10,
                                        "cooldown-cooldown_minutes": 30, "cooldown-all_providers_at": 2,
                                        "cooldown-all_blocks": 8})
        self.assertEqual(r.status_code, 200)  # refused: out of range
        self.assertEqual(EmailCooldownSettings.current().blocks, 4)

    def test_non_super_admin_is_refused(self):
        self.client.force_login(self.admin)
        self.blocks(5)
        r = self.client.post(self.URL, {"op": "cooldown_end", "group": "gmail"})
        self.assertIn(r.status_code, (302, 403))
        self.assertIsNotNone(failover.cooling_for("new@gmail.com"))
