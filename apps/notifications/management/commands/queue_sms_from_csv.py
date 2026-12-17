import csv
import os
import re

from django.core.management.base import BaseCommand, CommandError

from apps.core.models import Admin
from apps.notifications import services as notify
from apps.notifications.models import Channel, SmsSettings
from apps.registration import services as registration
from apps.registration.models import PHONE_REGEX


class Command(BaseCommand):
    help = ("Queue one SMS batch from a CSV (e.g. one tab of a Google Sheet, downloaded as CSV). Every column "
            "heading can be used in the message as a placeholder, e.g. {WikiScholar ID}, {Student name}, "
            "{Access code} (case and spaces don't matter). Students are matched by WikiScholar ID. "
            "Run with --dry-run first. The send_queued cron job sends the batch; follow it on Messages.")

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

    def handle(self, **opts):
        body = self._body(opts)
        user = Admin.objects.filter(email__iexact=opts["user"], is_active=True, is_deleted=False).first()
        if user is None:
            raise CommandError(f"No active admin with email {opts['user']}.")

        try:
            with open(opts["csv_file"], newline="", encoding="utf-8-sig") as fh:
                reader = csv.DictReader(fh)
                headings = {notify.placeholder_key(h): h for h in (reader.fieldnames or []) if h and h.strip()}
                rows = [{notify.placeholder_key(k): (v or "").strip() for k, v in row.items() if k} for row in reader]
        except OSError as exc:
            raise CommandError(f"Can't read {opts['csv_file']}: {exc}")
        except UnicodeDecodeError:
            raise CommandError("The CSV isn't UTF-8. Download it from Google Sheets as CSV, or save it as CSV UTF-8.")

        id_key, phone_key = notify.placeholder_key(opts["id_column"]), notify.placeholder_key(opts["phone_column"])
        if id_key not in headings:
            raise CommandError(f'No "{opts["id_column"]}" column. Columns: {", ".join(headings.values())}')
        if opts["phone_from_csv"] and phone_key not in headings:
            raise CommandError(f'No "{opts["phone_column"]}" column for --phone-from-csv.')

        used = {}
        builtins = {"name", "wikischolar_id"}
        for written in notify.placeholders_in(body):
            key = notify.placeholder_key(written)
            if key in headings:
                used[key] = written
            elif written not in builtins:
                raise CommandError(f"Unknown placeholder {{{written}}}. Available: "
                                   + ", ".join(f"{{{h}}}" for h in headings.values()))

        # ---- match rows to students ----
        by_id, blank, repeated = {}, 0, []
        for row in rows:
            wsid = row.get(id_key, "").upper()
            if not wsid:
                blank += 1
            elif wsid in by_id:
                repeated.append(wsid)
            else:
                by_id[wsid] = row
        students = {}
        ids = list(by_id)
        for i in range(0, len(ids), 1000):
            for s in registration.students_by_wikischolar_id(ids[i:i + 1000]):
                students[s.wikischolar_id] = s
        missing = [w for w in ids if w not in students]

        values, destinations, differ, bad_phone = {}, {}, [], []
        for wsid, student in students.items():
            row = by_id[wsid]
            values[student.pk] = {key: row.get(key, "") for key in used}
            csv_phone = re.sub(r"\D", "", row.get(phone_key, ""))[-11:] if phone_key in headings else ""
            if csv_phone and csv_phone != student.phone:
                differ.append((wsid, student.phone, csv_phone))
            if opts["phone_from_csv"]:
                if re.fullmatch(PHONE_REGEX, csv_phone):
                    destinations[student.pk] = csv_phone
                else:
                    bad_phone.append(wsid)
        skip = set(bad_phone)
        recipients = [s for w, s in students.items() if w not in skip]

        # ---- report ----
        w = self.stdout.write
        w(f"Rows in file: {len(rows)}  |  recipients: {len(recipients)}")
        if blank:
            w(self.style.WARNING(f"Skipped {blank} row(s) with no WikiScholar ID."))
        if repeated:
            w(self.style.WARNING(f"Repeated ID(s), first row kept: {', '.join(repeated[:20])}"
                                 + (" …" if len(repeated) > 20 else "")))
        if missing:
            w(self.style.WARNING(f"Not found (or archived), skipped ({len(missing)}): {', '.join(missing[:50])}"
                                 + (" …" if len(missing) > 50 else "")))
        if bad_phone:
            w(self.style.WARNING(f"No valid phone in the CSV, skipped ({len(bad_phone)}): {', '.join(bad_phone[:50])}"))
        if differ:
            using = "the CSV's number" if opts["phone_from_csv"] else "the number on record"
            w(self.style.WARNING(f"{len(differ)} phone(s) in the CSV differ from the student's record "
                                 f"(sending to {using}):"))
            for wsid, record, sheet in differ[:20]:
                w(f"  {wsid}: record {record}, CSV {sheet}")
        if not recipients:
            raise CommandError("Nobody to send to.")

        texts = [notify.render(body, s, values[s.pk]) for s in recipients]
        segs = [notify.sms_segments(t) for t in texts]
        unicode_count = sum(1 for enc, _ in segs if enc == "unicode")
        counts = [n for _, n in segs]
        w(f"SMS per message: {min(counts)}–{max(counts)}  |  total SMS credit needed: {sum(counts)}")
        if unicode_count:
            w(self.style.WARNING(f"{unicode_count} message(s) are Unicode (Bangla or other special characters): "
                                 "only 70 characters fit in one SMS, so they cost more."))
        w("Samples:")
        for s, text in list(zip(recipients, texts))[:3]:
            w(f"  → {destinations.get(s.pk, s.phone)}: {text}")
        self._balance()

        if opts["dry_run"]:
            w(self.style.SUCCESS("Dry run: nothing was saved. Run again without --dry-run to queue the batch."))
            return
        batch = notify.create_batch(
            channel=Channel.SMS, students=registration.students_by_ids([s.pk for s in recipients]), body=body,
            name=opts["name"], request=None, user=user, values_by_student=values,
            destination_by_student=destinations,
            filter_snapshot={"source": "csv", "file": os.path.basename(opts["csv_file"]), "rows": len(rows),
                             "missing": len(missing)})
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
