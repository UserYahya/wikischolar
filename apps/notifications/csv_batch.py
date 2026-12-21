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
MAX_CELL = 100_000  # a longer cell (or a long one with line breaks) almost always means an unclosed
# quote swallowed the rows after it
MAX_VALUE = 200  # longest sheet value that may be put into an SMS
BUILTINS = {"name", "wikischolar_id"}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_LINKISH = re.compile(r"https?:|www\.|\b[a-z0-9-]+\.(?:ly|me|gl|io|link|xyz|top|com|net|org|bd)/", re.I)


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
    flagged: list = field(default_factory=list)  # (wikischolar id, heading, value): a web address from the sheet
    phone_from_csv: bool = False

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

    @property
    def phone_overrides(self):
        """How many students are sent to a number other than the one on their record."""
        return len(self.differ) if self.phone_from_csv else 0

    def recipients_hash(self):
        """Who gets it and on which number: checked again on Send, so a student archived, added or
        changed between the preview and the click is noticed even when the count stays the same."""
        who = sorted(f"{s.pk}:{self.phone_for(s)}" for s in self.recipients)
        return hashlib.sha256(",".join(who).encode()).hexdigest()[:32]

    def _row(self, i):
        s = self.recipients[i]
        return (self.phone_for(s), s.wikischolar_id, self.texts[i])

    def samples(self, n=3):
        return [self._row(i) for i in range(min(n, len(self.recipients)))]

    def to_review(self, first=5):
        """The messages to show on the preview: the first few, plus every one worth a look (the three
        longest, any longer than the shortest, any with a web address from the sheet), so one odd row
        in a thousand is not hidden behind the first five."""
        picked = list(range(min(first, len(self.recipients))))
        longest = sorted(range(len(self.texts)), key=lambda i: -len(self.texts[i]))[:3]
        longer = [i for i, (_, n) in enumerate(self.segments) if n > self.min_segments]
        flagged_ids = {wsid for wsid, _, _ in self.flagged}
        linked = [i for i, s in enumerate(self.recipients) if s.wikischolar_id in flagged_ids]
        for i in longest + longer[:50] + linked[:50]:
            if i not in picked:
                picked.append(i)
        return [self._row(i) for i in picked]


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
    """CSV text -> (headings {key: heading}, rows [{key: value}]). Every problem is a CsvBatchError."""
    # Old Mac files end lines with \r only, which the csv module refuses outside quotes.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    reader = csv.DictReader(io.StringIO(text))
    try:
        fieldnames = reader.fieldnames or []
        headings = {}
        for h in fieldnames:
            if not (h and h.strip()):
                continue
            key = notify.placeholder_key(h)
            if key in headings:
                raise CsvBatchError(f"Two columns are both called “{headings[key]}” (“{h.strip()}”): "
                                    "rename or delete one, so it's clear which one to use.")
            headings[key] = h.strip()
        if not headings:
            raise CsvBatchError("The file is empty: the first row should hold the column headings.")
        rows = []
        for row in reader:
            clean = {}
            for k, v in row.items():
                if not k:
                    continue
                v = (v or "").strip()
                if len(v) > MAX_CELL or ("\n" in v and len(v) > 1000):
                    raise CsvBatchError(f"Row {len(rows) + 2} has a cell of {len(v):,} characters in “{k.strip()}”. "
                                        "Usually a quote mark (\") is not closed, so the rows after it were read "
                                        "as one cell. Fix that cell and download the file again.")
                clean[notify.placeholder_key(k)] = v
            rows.append(clean)
            if len(rows) > MAX_ROWS:
                raise CsvBatchError(f"The file has more than {MAX_ROWS} rows. Split it into smaller files.")
    except csv.Error as exc:
        raise CsvBatchError(f"Line {reader.line_num} of the file can't be read ({exc}). "
                            "Download it again as CSV (in Excel: save as “CSV UTF-8”).")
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

    # What goes into an SMS must be one short line of text: a cell edited to hold a long text or a
    # line break would otherwise reach students under WikiScholar's name.
    bad = []
    line_of = {wsid: n for n, row in enumerate(rows, start=2) if (wsid := row.get(id_key, "").upper())}
    for wsid, row in by_id.items():
        for key in used:
            value = row.get(key, "")
            if len(value) > MAX_VALUE:
                bad.append(f"row {line_of[wsid]} ({wsid}), “{headings[key]}”: {len(value)} characters "
                           f"(at most {MAX_VALUE})")
            elif _CONTROL.search(value):
                bad.append(f"row {line_of[wsid]} ({wsid}), “{headings[key]}”: a line break or hidden character")
    if bad:
        raise CsvBatchError("These cells can't be put into an SMS: " + "; ".join(bad[:10])
                            + (f" (and {len(bad) - 10} more)" if len(bad) > 10 else "") + ".")

    p = Prepared(headings=headings, rows=len(rows), recipients=[], values={}, destinations={}, blank=blank,
                 repeated=repeated, missing=[w for w in ids if w not in students], phone_from_csv=phone_from_csv)
    linkable = [k for k in used if "link" not in k and "url" not in k]
    for wsid in ids:
        student = students.get(wsid)
        if student is None:
            continue
        row = by_id[wsid]
        for key in linkable:
            if _LINKISH.search(row.get(key, "")):
                p.flagged.append((wsid, headings[key], row[key]))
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


def earlier_batches(fp):
    """Batches already made from exactly this file and message (see fingerprint)."""
    from .models import SmsBatch
    return SmsBatch.objects.filter(filter_snapshot__fingerprint=fp).select_related("created_by").order_by("-created_at")


def queue(prepared, *, body, name, file_name, fingerprint="", request=None, user=None):
    """Create the SMS batch (nothing is sent yet: see notify.dispatch_batch / send_queued). The snapshot
    keeps the fingerprint (to warn before the same file and message go out twice) and whether phone
    numbers came from the file instead of the students' records (shown on the batch page and audited)."""
    return notify.create_batch(
        channel=Channel.SMS, students=registration.students_by_ids([s.pk for s in prepared.recipients]),
        body=body.strip(), name=name, request=request, user=user, values_by_student=prepared.values,
        destination_by_student=prepared.destinations,
        filter_snapshot={"source": "csv", "file": file_name, "rows": prepared.rows,
                         "missing": len(prepared.missing), "fingerprint": fingerprint,
                         "phone_from_csv": prepared.phone_from_csv, "phone_overrides": prepared.phone_overrides})
