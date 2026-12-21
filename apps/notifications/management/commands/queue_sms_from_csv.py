import os

from django.core.management.base import BaseCommand, CommandError

from apps.core.models import Admin
from apps.notifications import csv_batch
from apps.notifications.models import SmsSettings


class Command(BaseCommand):
    help = ("Queue one SMS batch from a CSV (e.g. one tab of a Google Sheet, downloaded as CSV). Every column "
            "heading can be used in the message as a placeholder, e.g. {WikiScholar ID}, {Student name}, "
            "{Access code} (case and spaces don't matter). Students are matched by WikiScholar ID. "
            "Run with --dry-run first. The send_queued cron job sends the batch; follow it on Messages. "
            "The same is available on the dashboard: Messages -> Send SMS from a sheet.")

    def add_arguments(self, parser):
        parser.add_argument("csv_file")
        body = parser.add_mutually_exclusive_group(required=True)
        body.add_argument("--body", help="The message, with {Column heading} placeholders.")
        body.add_argument("--body-file", help="A UTF-8 text file holding the message.")
        parser.add_argument("--name", required=True, help='Batch label shown on Messages, e.g. "R1 SMS - Surma".')
        parser.add_argument("--user", required=True, help="Email of the admin the batch is recorded under.")
        parser.add_argument("--id-column", default="WikiScholar ID", help='Default: "WikiScholar ID".')
        parser.add_argument("--phone-column", default="Phone", help='Default: "Phone".')
        parser.add_argument("--phone-from-csv", action="store_true",
                            help="Send to the CSV's phone number instead of the one on the student's record.")
        parser.add_argument("--dry-run", action="store_true", help="Check and preview only; nothing is saved.")
        parser.add_argument("--send-again", action="store_true",
                            help="Queue it even though this exact file and message were sent before.")

    def handle(self, **opts):
        body = self._body(opts)
        user = Admin.objects.filter(email__iexact=opts["user"], is_active=True, is_deleted=False).first()
        if user is None:
            raise CommandError(f"No active admin with email {opts['user']}.")
        if not user.has_perm_code("messages.send"):
            raise CommandError(f"{user.email} may not send messages (needs the Admin or Super Admin role).")
        if opts["phone_from_csv"] and not user.has_perm_code("settings.manage"):
            raise CommandError("Only a Super Admin can send to the file's phone numbers (--phone-from-csv).")
        try:
            with open(opts["csv_file"], "rb") as fh:
                text = csv_batch.decode(fh.read(csv_batch.MAX_BYTES + 1))
            p = csv_batch.prepare(text, body, id_column=opts["id_column"], phone_column=opts["phone_column"],
                                  phone_from_csv=opts["phone_from_csv"])
        except OSError as exc:
            raise CommandError(f"Can't read {opts['csv_file']}: {exc}")
        except csv_batch.CsvBatchError as exc:
            raise CommandError(str(exc))

        w, warn = self.stdout.write, self.style.WARNING
        w(f"Rows in file: {p.rows}  |  recipients: {len(p.recipients)}")
        if p.blank:
            w(warn(f"Skipped {p.blank} row(s) with no WikiScholar ID."))
        if p.repeated:
            w(warn(f"Repeated ID(s), first row kept: {', '.join(p.repeated[:20])}" + (" …" if len(p.repeated) > 20 else "")))
        if p.missing:
            w(warn(f"Not found (or archived), skipped ({len(p.missing)}): {', '.join(p.missing[:50])}"
                   + (" …" if len(p.missing) > 50 else "")))
        if p.bad_phone:
            w(warn(f"No valid phone in the CSV, skipped ({len(p.bad_phone)}): {', '.join(p.bad_phone[:50])}"))
        if p.differ:
            using = "the CSV's number" if opts["phone_from_csv"] else "the number on record"
            w(warn(f"{len(p.differ)} phone(s) in the CSV differ from the student's record (sending to {using}):"))
            for wsid, record, sheet in p.differ[:20]:
                w(f"  {wsid}: record {record}, CSV {sheet}")
        w(f"SMS per message: {p.min_segments}–{p.max_segments}  |  total SMS credit needed: {p.total_segments}")
        if p.unicode_count:
            w(warn(f"{p.unicode_count} message(s) are Unicode (Bangla or other special characters): "
                   "only 70 characters fit in one SMS, so they cost more."))
        w("Samples:")
        for phone, _, text in p.samples():
            w(f"  → {phone}: {text}")
        self._balance()

        if opts["dry_run"]:
            w(self.style.SUCCESS("Dry run: nothing was saved. Run again without --dry-run to queue the batch."))
            return
        fp = csv_batch.fingerprint(text, body, opts["phone_from_csv"])
        earlier = csv_batch.earlier_batches(fp).first()
        if earlier and not opts["send_again"]:
            raise CommandError(f"This file and message were already sent as {earlier.batch_code}. "
                               "Add --send-again if you really mean to send it again.")
        batch = csv_batch.queue(p, body=body, name=opts["name"], file_name=os.path.basename(opts["csv_file"]),
                                fingerprint=fp, user=user)
        w(self.style.SUCCESS(f"Queued {batch.batch_code} ({batch.recipient_count} SMS). The send_queued job "
                             "sends it; follow it on Messages."))

    def _body(self, opts):
        if opts["body_file"]:
            try:
                with open(opts["body_file"], encoding="utf-8") as fh:
                    body = fh.read().strip()
            except OSError as exc:
                raise CommandError(f"Can't read {opts['body_file']}: {exc}")
        else:
            body = opts["body"].strip()
        if not body:
            raise CommandError("The message is empty.")
        return body

    def _balance(self):
        cfg = SmsSettings.active()
        provider = cfg.provider_instance() if cfg else None
        if provider is None or not hasattr(provider, "balance"):
            return
        ok, result = provider.balance()
        self.stdout.write(f"MiM SMS balance: {result}" if ok else self.style.WARNING(f"Balance check failed: {result}"))
