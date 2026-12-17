"""
An SMS batch from an uploaded sheet (one Google Sheet tab downloaded as CSV): students are matched by
WikiScholar ID and every column heading can be used in the message as a placeholder, e.g. {Access code}.
Used by Messages -> "Send SMS from a sheet" and by the queue_sms_from_csv command.
"""
import csv
import hashlib
import io
import re
from dataclasses import dataclass, field

from apps.registration import services as registration
from apps.registration.models import PHONE_REGEX

from . import services as notify
from .models import Channel

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 20000
BUILTINS = {"name", "wikischolar_id"}


class CsvBatchError(ValueError):
    """A problem with the file or the message, in words an admin can act on."""


@dataclass
class Prepared:
    headings: dict  # placeholder key -> heading as written in the file
    rows: int
    recipients: list  # Student objects, in file order
    values: dict  # student pk -> {placeholder key: value} (only the columns the message uses)
    destinations: dict  # student pk -> phone from the CSV (only with phone_from_csv)
    blank: int = 0
    repeated: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    bad_phone: list = field(default_factory=list)
    differ: list = field(default_factory=list)  # (wikischolar id, phone on record, phone in CSV)
    texts: list = field(default_factory=list)  # the rendered message per recipient
    segments: list = field(default_factory=list)  # (encoding, segments) per recipient

    @property
    def total_segments(self):
        return sum(n for _, n in self.segments)

    @property
    def min_segments(self):
        return min((n for _, n in self.segments), default=0)

    @property
    def max_segments(self):
        return max((n for _, n in self.segments), default=0)

    @property
    def unicode_count(self):
        return sum(1 for enc, _ in self.segments if enc == "unicode")

    def phone_for(self, student):
        return self.destinations.get(student.pk, student.phone)

    def samples(self, n=3):
        return [(self.phone_for(s), s.wikischolar_id, t) for s, t in list(zip(self.recipients, self.texts))[:n]]


def decode(data):
    """Bytes of the uploaded file -> text (UTF-8, with or without the BOM Excel and Google add)."""
    if len(data) > MAX_BYTES:
        raise CsvBatchError("The file is larger than 5 MB. Split it into smaller files.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise CsvBatchError("The file isn't UTF-8 CSV. In Google Sheets use File → Download → CSV; "
                            "in Excel save as “CSV UTF-8”.")


def read(text):
    """CSV text -> (headings {key: heading}, rows [{key: value}])."""
    reader = csv.DictReader(io.StringIO(text))
    headings = {notify.placeholder_key(h): h.strip() for h in (reader.fieldnames or []) if h and h.strip()}
    if not headings:
        raise CsvBatchError("The file is empty: the first row should hold the column headings.")
    rows = []
    for row in reader:
        rows.append({notify.placeholder_key(k): (v or "").strip() for k, v in row.items() if k})
        if len(rows) > MAX_ROWS:
            raise CsvBatchError(f"The file has more than {MAX_ROWS} rows. Split it into smaller files.")
    return headings, rows


def fingerprint(text, body, phone_from_csv):
    """Ties a "Queue" click to exactly the file and message that were previewed."""
    return hashlib.sha256(f"{phone_from_csv}\0{body}\0{text}".encode()).hexdigest()[:32]


def prepare(text, body, *, id_column="WikiScholar ID", phone_column="Phone", phone_from_csv=False):
    """Check the file and message and work out who gets what. Saves nothing."""
    body = (body or "").strip()
    if not body:
        raise CsvBatchError("Write the message first.")
    headings, rows = read(text)
    id_key, phone_key = notify.placeholder_key(id_column), notify.placeholder_key(phone_column)
    if id_key not in headings:
        raise CsvBatchError(f"The file has no “{id_column}” column. Its columns: {', '.join(headings.values())}.")
    if phone_from_csv and phone_key not in headings:
        raise CsvBatchError(f"The file has no “{phone_column}” column to take phone numbers from.")

    used = []
    for written in notify.placeholders_in(body):
        key = notify.placeholder_key(written)
        if key in headings:
            used.append(key)
        elif written not in BUILTINS:
            raise CsvBatchError(f"Unknown placeholder {{{written}}}. Use one of the file's columns: "
                                + ", ".join(f"{{{h}}}" for h in headings.values()) + ".")

    by_id, blank, repeated = {}, 0, []
    for row in rows:
        wsid = row.get(id_key, "").upper()
        if not wsid:
            blank += 1
        elif wsid in by_id:
            repeated.append(wsid)
        else:
            by_id[wsid] = row
    ids, students = list(by_id), {}
    for i in range(0, len(ids), 1000):
        for s in registration.students_by_wikischolar_id(ids[i:i + 1000]):
            students[s.wikischolar_id] = s

    p = Prepared(headings=headings, rows=len(rows), recipients=[], values={}, destinations={}, blank=blank,
                 repeated=repeated, missing=[w for w in ids if w not in students])
    for wsid in ids:
        student = students.get(wsid)
        if student is None:
            continue
        row = by_id[wsid]
        csv_phone = re.sub(r"\D", "", row.get(phone_key, ""))[-11:] if phone_key in headings else ""
        if csv_phone and csv_phone != student.phone:
            p.differ.append((wsid, student.phone, csv_phone))
        if phone_from_csv:
            if not re.fullmatch(PHONE_REGEX, csv_phone):
                p.bad_phone.append(wsid)
                continue
            p.destinations[student.pk] = csv_phone
        p.values[student.pk] = {key: row.get(key, "") for key in used}
        p.recipients.append(student)
    if not p.recipients:
        raise CsvBatchError("None of the WikiScholar IDs in the file match a registered student.")
    p.texts = [notify.render(body, s, p.values[s.pk]) for s in p.recipients]
    p.segments = [notify.sms_segments(t) for t in p.texts]
    return p


def queue(prepared, *, body, name, file_name, request=None, user=None):
    """Create the SMS batch (nothing is sent yet: see notify.dispatch_batch / send_queued)."""
    return notify.create_batch(
        channel=Channel.SMS, students=registration.students_by_ids([s.pk for s in prepared.recipients]),
        body=body.strip(), name=name, request=request, user=user, values_by_student=prepared.values,
        destination_by_student=prepared.destinations,
        filter_snapshot={"source": "csv", "file": file_name, "rows": prepared.rows,
                         "missing": len(prepared.missing)})
