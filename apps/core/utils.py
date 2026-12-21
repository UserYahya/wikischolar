import re
from datetime import datetime

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError

BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
EN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


def to_bn_digits(value):
    return str(value).translate(BN_DIGITS)


BN_WEEKDAYS = ("সোমবার", "মঙ্গলবার", "বুধবার", "বৃহস্পতিবার", "শুক্রবার", "শনিবার", "রবিবার")  # Monday first
BN_MONTHS = ("জানুয়ারি", "ফেব্রুয়ারি", "মার্চ", "এপ্রিল", "মে", "জুন", "জুলাই", "আগস্ট", "সেপ্টেম্বর",
             "অক্টোবর", "নভেম্বর", "ডিসেম্বর")


def bn_part_of_day(hour):
    """The word said before a 12-hour time in Bangla: ভোর ৫টা, সকাল ৯টা, দুপুর ১টা, বিকাল ৪টা,
    সন্ধ্যা ৭টা, রাত ১১টা."""
    if 4 <= hour < 6:
        return "ভোর"
    if 6 <= hour < 12:
        return "সকাল"
    if 12 <= hour < 15:
        return "দুপুর"
    if 15 <= hour < 18:
        return "বিকাল"
    if 18 <= hour < 20:
        return "সন্ধ্যা"
    return "রাত"


def bn_datetime(value):
    """An aware datetime in Bangladesh time, in Bangla: "শনিবার, ১২ ডিসেম্বর ২০২৬, রাত ১১:৫৯"."""
    from django.utils import timezone
    d = timezone.localtime(value)
    hour12 = d.hour % 12 or 12
    return to_bn_digits(f"{BN_WEEKDAYS[d.weekday()]}, {d.day} {BN_MONTHS[d.month - 1]} {d.year}, "
                        f"{bn_part_of_day(d.hour)} {hour12}:{d.minute:02d}")


def to_en_digits(value):
    return str(value).translate(EN_DIGITS)


# Every free-text value (student, guardian and school names, roll, SID) is stored in
# English so the database holds one script only. Keep static/js/register.js in sync.
_ENGLISH = re.compile(r"^[A-Za-z0-9 .,'()&/\-]*$")
ENGLISH_ONLY_MESSAGE = "Please write this in English (A-Z letters and 0-9 digits only)."


def english_text(raw):
    """Collapse whitespace and turn Bangla digits into 0-9, then insist on English."""
    value = " ".join(to_en_digits(raw or "").split())
    if not _ENGLISH.match(value):
        raise ValidationError(ENGLISH_ONLY_MESSAGE, code="not_english")
    return value


# Dates are typed and shown British style, dd/mm/yyyy. yyyy-mm-dd is still read so older links,
# saved filters and API clients keep working. Keep static/js/datefield.js in sync.
DATE_INPUT_FORMATS = ["%d/%m/%Y", "%Y-%m-%d"]
DATE_FORMAT = "%d/%m/%Y"
DATE_INVALID_MESSAGE = "Enter the date as dd/mm/yyyy, for example 14/03/2012."


def parse_date(raw):
    """dd/mm/yyyy (or yyyy-mm-dd, Bangla digits allowed) → date, or None."""
    value = to_en_digits(raw or "").strip()
    for fmt in DATE_INPUT_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


class BritishDateField(forms.DateField):
    """A DateField that reads dd/mm/yyyy first (see DATE_INPUT_FORMATS) and Bangla digits."""
    input_formats = DATE_INPUT_FORMATS
    default_error_messages = {"invalid": DATE_INVALID_MESSAGE}

    def to_python(self, value):
        return super().to_python(to_en_digits(value).strip() if isinstance(value, str) else value)


def client_ip(request):
    if getattr(settings, "TRUST_X_FORWARDED_FOR", False):
        fwd = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


# ---- CSV downloads ----------------------------------------------------------- #
# A cell starting with one of these is run as a formula by Excel / Google Sheets / LibreOffice when the
# file is opened. Text typed on the public form can start with "-" (names) or "=" "+" "-" (email
# addresses), so every CSV download writes such text with a leading apostrophe: it shows as typed.
CSV_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_cell(value):
    """`value` made safe for a CSV cell (only text is changed; numbers stay numbers)."""
    if isinstance(value, str) and value.startswith(CSV_FORMULA_START):
        return "'" + value
    return value


def csv_row(values):
    return [csv_cell(v) for v in values]
