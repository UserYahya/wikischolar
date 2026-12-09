from django.core.management.base import BaseCommand

from apps.notifications.models import EmailBatch, SmsBatch
from apps.notifications.services import dispatch_batch, run_retries


class Command(BaseCommand):
    help = ("Send every queued bulk message, and retry emails that weren't delivered (e.g. registration "
            "confirmations). Run from cron every minute, or a worker loop. Safe to run while the dashboard is "
            "sending too: each message is claimed once.")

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
        from apps.notifications import sms_balance
        try:  # reads the MiM SMS balance at most every 30 minutes; warns the Super Admins when it's low
            sms_balance.check()
        except Exception as exc:
            self.stderr.write(f"SMS balance check failed: {exc}")
