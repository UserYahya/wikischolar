from django.core.management.base import BaseCommand

from apps.notifications.models import EmailBatch, SmsBatch
from apps.notifications.services import dispatch_batch, run_retries


class Command(BaseCommand):
    help = ("Send every queued bulk message, and retry emails that weren't delivered (e.g. registration "
            "confirmations). Once a day it also removes expired login sessions. Run from cron every minute, "
            "or a worker loop. Safe to run while the dashboard is sending too: each message is claimed once.")

    def handle(self, **opts):
        n = 0
        for model in (EmailBatch, SmsBatch):
            for batch in model.objects.filter(logs__status="queued").distinct():
                left = dispatch_batch(batch)
                n += 1
                self.stdout.write(f"{batch.batch_code}: {left} still queued")
        self.stdout.write(self.style.SUCCESS(f"Dispatched {n} batch(es)."))
        retried = run_retries()
        if retried:
            self.stdout.write(f"Retried {retried} undelivered email(s).")
        # Expired sessions are never removed by Django itself: clear them once a day here (this job already
        # runs every minute), so old sessions don't pile up in the database and its backups.
        from django.core.cache import cache
        from django.core.management import call_command
        if cache.add("send_queued:clearsessions", 1, 24 * 60 * 60):
            try:
                call_command("clearsessions")
            except Exception as exc:
                self.stderr.write(f"clearsessions failed: {exc}")
        from apps.notifications import sms_balance
        try:  # reads the MiM SMS balance at most every 30 minutes; warns the Super Admins when it's low
            sms_balance.check()
        except Exception as exc:
            self.stderr.write(f"SMS balance check failed: {exc}")
