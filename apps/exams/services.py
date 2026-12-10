"""Exams: everything the pages do goes through these functions.

Rules enforced here, not in the pages:
  * an examiner works only on events they are assigned to;
  * the answer key is never shown, and no sheet is scanned or marked, before the event's end time
    by the server's clock;
  * a sheet of an exam with question sets is marked only once its set is known: one clear set
    bubble, or a person's decision. The set is never guessed, and a sheet whose answers fit
    another set far better than the one marked on it waits for a person too;
  * every decision a person makes about a sheet is written to `exam_decisions` (append-only) and
    the audit log;
  * once an event is submitted, only a Super Admin can change anything; once final, nothing changes
    until a Super Admin reopens it (audited).
"""
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import uuid
from collections import Counter
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import Http404
from django.utils import timezone

from apps.core import audit
from apps.registration import services as registration

from . import crypto, sets, xlsx
from .models import BLANK, MULTI, Candidate, Decision, ExamEvent, ExamStaff, Paper, Result, Scan, Sheet, SheetDesign
from .omr import render, spec

READ_PY = Path(__file__).parent / "omr" / "read.py"
LETTERS = {"bn": ["ক", "খ", "গ", "ঘ"], "en": ["A", "B", "C", "D"]}
SAME_SHEET_MAX_DIFFS = 5  # a second photo with the same ID and up to this many different reads is the same paper
SET_WORD = {"bn": "সেট", "en": "Set"}
# Why a person must choose the set of a sheet (Sheet.set_issue).
SET_ISSUES = {
    "blank": "No set bubble is filled on this sheet.",
    "several": "More than one set bubble is filled.",
    "unclear": "The mark in the set bubbles is not clear.",
    "unused": "The set marked on this sheet is not one of this exam's sets.",
    "misfit": "The answers fit another set far better than the set marked on this sheet.",
}

REJECT_MESSAGES = {
    "decode": "That file is not a photo this app can open. Take the photo again.",
    "no_corners": "The four black corner squares are not all visible. Show the whole sheet, flat, and try again.",
    "registration": "The sheet is bent, cut off or too angled. Lay it flat, hold the phone straight above it and try again.",
    "wrong_form": "This is a different version of the answer sheet, not the one this exam uses.",
    "error": "The photo could not be read. Take it again.",
    "unavailable": "The sheet reader is not installed on this server. Tell a Super Admin.",
}


class ExamError(Exception):
    """A rule stopped the action; the message is shown to the person."""


# --------------------------------------------------------------------------- #
# Access
# --------------------------------------------------------------------------- #
def can_manage(user):
    return user.has_perm_code("exams.manage")


def events_for(user):
    qs = ExamEvent.objects.filter(is_archived=False).select_related("region", "design")
    if can_manage(user):
        return qs
    return qs.filter(staff__admin=user)


def get_event(user, pk):
    """The event, or 404 when this person may not work on it (an examiner sees only assigned events)."""
    event = events_for(user).filter(pk=pk).first()
    if event is None:
        raise Http404("No such exam")
    return event


def is_lead(user, event):
    return can_manage(user) or ExamStaff.objects.filter(event=event, admin=user, is_lead=True).exists()


def require_ended(event):
    if not event.has_ended:
        raise ExamError(f"This opens when the exam ends ({timezone.localtime(event.ends_at):%d/%m/%Y %H:%M}).")


def require_open(event, user):
    """Sheets can change while the event is open; after submission only a Super Admin may change them."""
    if event.is_final:
        raise ExamError("The results are final. A Super Admin must reopen the exam first.")
    if not event.is_open and not can_manage(user):
        raise ExamError("The exam has been submitted. A Super Admin must reopen it first.")


# --------------------------------------------------------------------------- #
# Answer sheet designs
# --------------------------------------------------------------------------- #
def id_prefix():
    ws = settings.WIKISCHOLAR
    year = ws["ID_YEAR"] or timezone.localdate().year
    return f'{ws["ID_PREFIX"]}-{year}-'


def design_dict(design):
    lines = [ln for ln in design.instructions.splitlines() if ln.strip()]
    count = str(design.question_count)
    footer = design.footer or (f"WS-OMR · সংস্করণ {render.bn(design.form_code)} · {render.bn(count)} প্রশ্ন · "
                               "এই শিটের ফটোকপি ব্যবহার করা যাবে না")
    return {"title": design.title, "subtitle": design.subtitle, "questions": design.question_count,
            "form_code": design.form_code, "sets": design.set_count, "labels": design.labels, "ink": design.ink,
            "instructions": lines,
            "id_prefix": id_prefix(), "version_label": f"WS-OMR · v{design.form_code}", "footer": footer,
            "logo": design.show_logo}


def logo_path():
    """The logo as it is printed on a sheet: one solid black, so no part of it comes out grey."""
    path = Path(render.__file__).parent / "logo-black.png"
    return path if path.exists() else None


def sheet_pdf(design):
    return render.sheet_pdf(design_dict(design), logo_path())


def sheet_png(design, ppi=96):
    return render.sheet_png(design_dict(design), ppi=ppi, logo_path=logo_path())


def template_for(design):
    return spec.layout(design.question_count, design.form_code, design.set_count)


def next_form_code():
    used = set(SheetDesign.objects.values_list("form_code", flat=True))
    for code in range(1, 256):
        if code not in used:
            return code
    raise ExamError("All 255 sheet versions are used.")


def default_design(user=None):
    design = SheetDesign.objects.filter(is_default=True).first() or SheetDesign.objects.first()
    if design is None:
        year = settings.WIKISCHOLAR["ID_YEAR"] or timezone.localdate().year
        design = SheetDesign.objects.create(name=f"WikiScholar {year} answer sheet", form_code=next_form_code(),
                                            title=f"উইকিস্কলার {render.bn(year)}", is_default=True, created_by=user)
    return design


def fitting_design(user, questions, set_count, *, request=None):
    """The answer sheet for an exam that did not choose one: a sheet for exactly this many
    questions and sets. One that exists is used again (the "used for new exams" sheet first);
    otherwise one is made, looking like that sheet. Returns (design, True when it was made now)."""
    look = default_design(user)
    same = SheetDesign.objects.filter(question_count=questions, set_count=set_count)
    design = same.filter(is_default=True).first() or same.order_by("-id").first()
    if design is not None:
        return design, False
    name = f"{look.name.split(' · ')[0][:44]} · {questions} questions"
    if set_count > 1:
        name += f" · {set_count} sets"
    design = SheetDesign.objects.create(
        name=name, form_code=next_form_code(), title=look.title, subtitle=look.subtitle, question_count=questions,
        set_count=set_count, labels=look.labels, ink=look.ink, instructions=look.instructions, footer=look.footer,
        show_logo=look.show_logo, created_by=user)
    audit.record("exam.design.created", request=request, entity=design,
                 meta={"made_for": f"{questions} questions, {set_count} set(s)", "looks_like": look.pk})
    return design, True


def lock_design(design, *, request=None):
    """After the first print the layout must not move: a locked design can only be copied."""
    if not design.locked_at:
        design.locked_at = timezone.now()
        design.save(update_fields=["locked_at", "updated_at"])
        audit.record("exam.design.locked", request=request, entity=design)


# --------------------------------------------------------------------------- #
# Candidates
# --------------------------------------------------------------------------- #
ID_RE = re.compile(r"^(?:([A-Za-z]+)-(\d{4})-)?(\d{1,6})$")


def normalise_ids(text):
    """WikiScholar IDs from pasted text (one per line or separated by commas, spaces or tabs).
    A bare number means this year's ID. Returns (ids, pieces that are not an ID)."""
    ids, bad = [], []
    for token in re.split(r"[\s,;]+", text.strip()):
        if not token:
            continue
        m = ID_RE.match(token.strip())
        if not m:
            bad.append(token)
            continue
        prefix = f"{m.group(1).upper()}-{m.group(2)}-" if m.group(1) else id_prefix()
        wsid = f"{prefix}{int(m.group(3)):06d}"
        if wsid not in ids:
            ids.append(wsid)
    return ids, bad


def find_candidate(event, text):
    """The candidate a person typed or picked ("WS-2027-000123 · Name", an ID, or just its last digits)."""
    ids, _bad = normalise_ids((text or "").split("·")[0])
    if len(ids) != 1:
        return None
    number = int(ids[0].rsplit("-", 1)[-1])
    typed_full = "-" in (text or "").split("·")[0]
    qs = Candidate.objects.filter(event=event, id_number=number)
    return (qs.filter(wikischolar_id=ids[0]) if typed_full else qs).first()


def _copy_details(candidate, student):
    region = student.district.region if student.district.region_id and not student.district.region.is_deleted else None
    candidate.wikischolar_id = student.wikischolar_id
    candidate.id_number = int(student.wikischolar_id.rsplit("-", 1)[-1])
    candidate.name = student.student_name
    candidate.current_class = student.current_class
    candidate.section = student.section
    candidate.class_roll = student.class_roll
    candidate.sid = student.student_id_sid
    candidate.school_name = student.school.name
    candidate.district_name = student.district.name
    candidate.region_name = region.name if region else ""


@transaction.atomic
def add_candidates(event, text, *, request):
    """Add registered students to the event by WikiScholar ID. Returns (added, already there, problems)."""
    require_open(event, request.user)
    ids, bad = normalise_ids(text)
    problems = [f"“{b}” is not a WikiScholar ID." for b in bad[:20]]
    if len(ids) > 2000:
        raise ExamError("Add at most 2,000 IDs at a time.")
    students = {s.wikischolar_id: s for s in registration.students_by_wikischolar_id(ids)}
    existing = set(event.candidates.filter(wikischolar_id__in=ids).values_list("wikischolar_id", flat=True))
    numbers = dict(event.candidates.values_list("id_number", "wikischolar_id"))
    added = 0
    for wsid in ids:
        if wsid in existing:
            continue
        student = students.get(wsid)
        if student is None:
            problems.append(f"{wsid}: no registered student has this ID.")
            continue
        number = int(wsid.rsplit("-", 1)[-1])
        if number in numbers:  # the sheet carries only the last six digits, so they must be unique in one exam
            problems.append(f"{wsid}: ends in the same six digits as {numbers[number]}, already on this exam.")
            continue
        numbers[number] = wsid
        c = Candidate(event=event, student=student)
        _copy_details(c, student)
        c.save()
        added += 1
    if added:
        audit.record("exam.candidates.added", request=request, entity=event, meta={"added": added})
    return added, len(existing), problems


def remove_candidate(candidate, *, request):
    require_open(candidate.event, request.user)
    if candidate.sheets.exists():
        raise ExamError("This student already has a scanned sheet and cannot be removed.")
    audit.record("exam.candidate.removed", request=request, entity=candidate.event,
                 meta={"wikischolar_id": candidate.wikischolar_id})
    candidate.delete()


def refresh_candidates(event, *, request):
    """Copy the latest basic details from registration (a name corrected after the list was made)."""
    require_open(event, request.user)
    cands = list(event.candidates.all())
    students = {s.pk: s for s in registration.students_by_wikischolar_id([c.wikischolar_id for c in cands])}
    for c in cands:
        if c.student_id in students:
            _copy_details(c, students[c.student_id])
            c.save()
    audit.record("exam.candidates.refreshed", request=request, entity=event, meta={"count": len(cands)})
    return len(cands)


ATTENDANCE_MARKS = {"present": True, "absent": False, "clear": None}
_MARK_WORDS = {True: "present", False: "absent", None: ""}


@transaction.atomic
def mark_present(candidate, present, user, *, request=None):
    """Mark a student present (True), absent (False) or not marked (None) at the door of the hall,
    with who did it and when. Marking what is already marked changes nothing, so when two people
    at the door press Present for the same student the first click keeps its time and name.
    A guardian is kept only for a student who is present. Returns the candidate as it now stands."""
    require_open(candidate.event, user)
    row = Candidate.objects.select_for_update().get(pk=candidate.pk)
    if row.is_present is present:
        return row
    before = row.is_present
    row.is_present = present
    if present is not True:
        row.guardian_present = False
    row.marked_by, row.marked_at = user, timezone.now()
    row.save(update_fields=["is_present", "guardian_present", "marked_by", "marked_at", "updated_at"])
    audit.record("exam.attendance.marked", request=request, actor=user, entity=candidate.event,
                 meta={"student": row.wikischolar_id, "before": _MARK_WORDS[before], "after": _MARK_WORDS[present]})
    return row


@transaction.atomic
def set_guardian(candidate, came, user, *, request=None):
    """Note whether a guardian came with the student. Only a student marked present can have one."""
    require_open(candidate.event, user)
    row = Candidate.objects.select_for_update().get(pk=candidate.pk)
    came = bool(came)
    if row.guardian_present == came:
        return row
    if came and row.is_present is not True:
        raise ExamError("Mark the student present first, then the guardian.")
    row.guardian_present = came
    row.save(update_fields=["guardian_present", "updated_at"])
    audit.record("exam.attendance.guardian", request=request, actor=user, entity=candidate.event,
                 meta={"student": row.wikischolar_id, "guardian": came})
    return row


def attendance_counts(event):
    """How many students are on the list, present, absent, not marked, and came with a guardian."""
    n = event.candidates.aggregate(
        candidates=Count("pk"), present=Count("pk", filter=Q(is_present=True)),
        absent=Count("pk", filter=Q(is_present=False)), guardians=Count("pk", filter=Q(guardian_present=True)))
    n["unmarked"] = n["candidates"] - n["present"] - n["absent"]
    return n


def attendance_row(candidate):
    """One student's attendance as the page shows it (JSON-ready). The time and the name are shown
    only while the student is marked present or absent."""
    marked = candidate.is_present is not None and candidate.marked_at is not None
    when = timezone.localtime(candidate.marked_at) if marked else None
    return {"id": candidate.pk, "mark": _MARK_WORDS[candidate.is_present], "guardian": candidate.guardian_present,
            "when": f"{when:%H:%M}" if when else "", "when_full": f"{when:%d/%m/%Y %H:%M}" if when else "",
            "who": candidate.marked_by.full_name if marked and candidate.marked_by_id else ""}


def find_by_contact(event, text):
    """For a student at the door who forgot the WikiScholar ID: the ids of this exam's candidates
    registered with exactly this guardian phone number or email address. None when `text` is not
    a whole phone number or email address. Only a whole number or address matches and the contact
    itself is never sent back, so the page cannot be used to collect contacts."""
    text = (text or "").strip()
    students = registration.student_ids_by_contact(**({"email": text} if "@" in text else {"phone": text}))
    if students is None:
        return None
    return list(event.candidates.filter(student_id__in=students).values_list("pk", flat=True))


def attendance_list(event, find=""):
    """The candidates for the attendance page, with who marked each. `find` narrows the list to an
    ID or a name that contains it, or to the students registered with it when it is a whole phone
    number or email address (this is what the page's search does when JavaScript is off)."""
    rows = event.candidates.select_related("marked_by")
    find = (find or "").strip()
    if find:
        match = Q(wikischolar_id__icontains=find) | Q(name__icontains=find)
        by_contact = find_by_contact(event, find)
        if by_contact:
            match |= Q(pk__in=by_contact)
        rows = rows.filter(match)
    return rows


# --------------------------------------------------------------------------- #
# Question paper and answer key
# --------------------------------------------------------------------------- #
def current_paper(event):
    return event.papers.order_by("-version").first()


def set_letters(event):
    """The names of this exam's sets, in order (the option letters of its answer sheet); empty without sets."""
    return LETTERS[event.design.labels][:event.set_count] if event.has_sets else []


def set_letter(event, index):
    if index is None or not 0 <= index < sets.MAX_SETS:
        return "?"
    return LETTERS[event.design.labels][index]


def paper_orders(paper, event):
    """The question order of each set of this exam, or None when the exam has no sets."""
    if not event.has_sets:
        return None
    if paper.question_count != event.question_count or not sets.valid(paper.orders, paper.question_count):
        raise ExamError("This question paper has no sets. Upload the question file again.")
    return paper.orders[:event.set_count]


def _marking(event):
    """(key, set orders) for checking sheets against the sets, or None while that is not possible:
    the exam has no sets, has not ended, or has no paper."""
    if not event.has_sets or not event.has_ended:
        return None
    paper = current_paper(event)
    if paper is None:
        return None
    try:
        orders = paper_orders(paper, event)
    except ExamError:
        return None
    return crypto.unseal(paper.key_enc), orders


@transaction.atomic
def upload_paper(event, data, *, request, note=""):
    """Check and store a question file. Returns (paper or None, errors, warnings)."""
    if event.is_final:
        raise ExamError("The results are final. Reopen the exam before changing the paper.")
    questions, errors, warnings = xlsx.read_questions(data, expected=event.question_count, sets=event.has_sets)
    if errors:
        return None, errors, warnings
    has_sheets = event.sheets.exists()
    if has_sheets and not note.strip():
        return None, ["Sheets have already been scanned. Write why the paper is being replaced."], warnings
    body = [{"text": q["text"], "options": q["options"]} for q in questions]
    key = [q["answer"] for q in questions]
    last = current_paper(event)
    # The sets keep their question order from one version to the next: a set that is already
    # printed must still be marked the way it was printed.
    kept = last is not None and sets.valid(last.orders, len(questions))
    orders = last.orders if kept else sets.make_orders(len(questions))
    paper = Paper.objects.create(
        event=event, version=(last.version + 1 if last else 1), question_count=len(questions),
        questions_enc=crypto.seal(body), key_enc=crypto.seal(key),
        fingerprint=crypto.fingerprint({"questions": body, "key": key}), orders=orders, note=note.strip()[:255],
        uploaded_by=request.user)
    audit.record("exam.paper.uploaded", request=request, entity=event,
                 meta={"version": paper.version, "questions": len(questions), "fingerprint": paper.fingerprint,
                       "sets": event.set_count, "set_orders": crypto.fingerprint(orders),
                       "set_orders_kept": kept, "note": paper.note})
    if has_sheets:
        refresh_sheets(event)  # a corrected key can change which sheets fit their set
    if not event.is_open:
        compute_results(event)
    return paper, [], warnings


def paper_pdf(event, *, request, set_number=None):
    """The printable question paper (questions only: the key is not opened for this). An exam with
    sets has one paper per set: `set_number` 1 is the first set."""
    paper = current_paper(event)
    if paper is None:
        raise ExamError("Upload the questions first.")
    questions = crypto.unseal(paper.questions_enc)
    orders = paper_orders(paper, event)
    if orders is None and set_number is not None:
        raise ExamError("This exam has one question paper, without sets.")
    if orders is not None and (set_number is None or not 1 <= set_number <= event.set_count):
        raise ExamError("Choose one of this exam's sets.")
    start, end = timezone.localtime(event.starts_at), timezone.localtime(event.ends_at)
    minutes = int((event.ends_at - event.starts_at).total_seconds() // 60)
    bangla = event.design.labels == "bn"
    num = render.bn if bangla else str
    full = event.marks_correct * len(questions)
    marks = num(int(full) if full == int(full) else full)
    facts = [f"তারিখ: {num(start.strftime('%d/%m/%Y'))}", f"সময়: {num(minutes)} মিনিট", f"পূর্ণমান: {marks}"]
    lines = [ln for ln in event.paper_instructions.splitlines() if ln.strip()]
    data = {"title": event.design.title, "subtitle": event.name, "facts": facts, "labels": event.design.labels}
    if orders is not None:
        letter = set_letter(event, set_number - 1)
        questions = [questions[q] for q in orders[set_number - 1]]
        first = (f"এই প্রশ্নপত্রের সেট “{letter}”। উত্তরপত্রের সেট কোডের ঘরে “{letter}” লিখে তার বৃত্ত ভরাট করতে হবে।" if bangla
                 else f"This is set {letter}. Write {letter} in the set code box of the answer sheet and fill its bubble.")
        lines = [first] + lines
        data.update(set_label=f"{SET_WORD[event.design.labels]} {letter}", code=f"v{paper.version}")
    pdf = render.paper_pdf({**data, "instructions": lines, "questions": questions})
    audit.record("exam.paper.downloaded", request=request, entity=event,
                 meta={"version": paper.version, "set": set_number, "before_end": timezone.now() < end})
    return pdf, paper


def answer_key(event, *, request=None):
    """Questions with their correct option. Refused until the exam time is over."""
    require_ended(event)
    paper = current_paper(event)
    if paper is None:
        raise ExamError("No question paper has been uploaded.")
    questions = crypto.unseal(paper.questions_enc)
    key = crypto.unseal(paper.key_enc)
    if request is not None:
        audit.record("exam.key.viewed", request=request, entity=event, meta={"version": paper.version})
    return paper, questions, key


def _key(event):
    """The key for marking. Internal: every caller has already checked the time lock."""
    require_ended(event)
    paper = current_paper(event)
    if paper is None:
        raise ExamError("No question paper has been uploaded, so sheets cannot be marked yet.")
    return paper, crypto.unseal(paper.key_enc)


# --------------------------------------------------------------------------- #
# Reading photos
# --------------------------------------------------------------------------- #
def reader_available():
    return all(importlib.util.find_spec(m) is not None for m in ("cv2", "numpy"))


def scans_dir(event):
    path = Path(settings.EXAMS["SCANS_DIR"]) / f"event-{event.pk}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def image_path(relative):
    """Absolute path of a stored sheet image, refusing anything outside the private folder."""
    root = Path(settings.EXAMS["SCANS_DIR"]).resolve()
    path = (root / relative).resolve()
    if not relative or root not in path.parents or not path.is_file():
        raise Http404("No image")
    return path


def run_reader(photo, template, out=None, canonical=False):
    """Read one photo file. Returns the reader's dict; never raises for a bad photo."""
    if not reader_available():
        return {"ok": False, "reason": "unavailable"}
    if settings.EXAMS["READER_SUBPROCESS"]:
        request = json.dumps({"photo": str(photo), "out": str(out) if out else None, "template": template,
                              "canonical": canonical}).encode()
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "SystemRoot", "PATH", "TEMP", "TMP", "LD_LIBRARY_PATH", "HOME")
               if k in os.environ}  # none of this app's secrets reach the reader
        try:
            proc = subprocess.run([sys.executable, "-I", str(READ_PY)], input=request, capture_output=True,
                                  timeout=40, env=env, cwd=str(Path(photo).parent))
            return json.loads(proc.stdout.decode("utf-8"))
        except (subprocess.TimeoutExpired, OSError, ValueError):
            return {"ok": False, "reason": "error"}
    from .omr import read
    try:
        return read.read_file(str(photo), template, str(out) if out else None, canonical=canonical)
    except Exception:  # the reader must never take a page down
        return {"ok": False, "reason": "error"}


def _stored_answers(reading, count):
    """Reader output -> (answers as stored, question numbers a person must decide)."""
    answers, doubts = [], []
    for i, a in enumerate(reading[:count]):
        if a == "B":
            answers.append(BLANK)
        elif a == "M":
            answers.append(MULTI)
        elif a == "F":
            answers.append(None)
            doubts.append(i + 1)
        else:
            answers.append(int(a))
    return answers, doubts


def _stored_set(value, event):
    """Reader output for the set bubbles -> (as stored, the set's index when exactly one bubble is
    clearly filled). Anything else leaves the index empty: a person chooses the set."""
    if not event.has_sets or isinstance(value, bool):
        return "", None
    if isinstance(value, int) and 0 <= value < sets.MAX_SETS:
        return str(value), value
    if value in ("B", "M", "F"):
        return value, None
    return "", None


def _set_issue(sheet, event, marking):
    """Why a person must choose this sheet's set ("" = the set is settled)."""
    if not event.has_sets:
        return ""
    if sheet.set_index is None:
        return {"M": "several", "F": "unclear"}.get(sheet.set_read, "blank")
    if not 0 <= sheet.set_index < event.set_count:
        return "unused"
    if sheet.set_manual or marking is None:
        return ""
    key, orders = marking
    answers = sheet.answers[:event.question_count]
    if len(answers) != len(key):
        return ""
    return "misfit" if sets.better_set(answers, key, orders, event.set_count, sheet.set_index) is not None else ""


_LOOK_UP = object()


def refresh_status(sheet, event=None, marking=_LOOK_UP):
    """Set the sheet's status (and `set_issue`) from what is known about it. Not saved here."""
    if sheet.status == Sheet.Status.VOID:
        return
    event = event or sheet.event
    sheet.set_issue = _set_issue(sheet, event, _marking(event) if marking is _LOOK_UP else marking)
    if sheet.candidate_id is None:
        sheet.status = Sheet.Status.NEEDS_ID
    elif sheet.set_issue:
        sheet.status = Sheet.Status.NEEDS_SET
    elif sheet.doubts:
        sheet.status = Sheet.Status.NEEDS_REVIEW
    else:
        sheet.status = Sheet.Status.OK


@transaction.atomic
def refresh_sheets(event):
    """Work out again which sheets wait for a person: after the paper or the number of sets
    changed, and before every marking. Returns how many sheets changed."""
    marking = _marking(event)
    changed = 0
    for sheet in Sheet.objects.select_for_update().filter(event=event).exclude(status=Sheet.Status.VOID):
        before = (sheet.status, sheet.set_issue)
        refresh_status(sheet, event, marking)
        if (sheet.status, sheet.set_issue) != before:
            sheet.save(update_fields=["status", "set_issue", "updated_at"])
            changed += 1
    return changed


def process_photo(event, upload, user):
    """Take one uploaded photo through the reader and file the result. Returns a JSON-ready dict."""
    require_ended(event)
    require_open(event, user)
    limit = settings.EXAMS["MAX_PHOTO_MB"] * 1024 * 1024
    if upload.size > limit:
        return {"ok": False, "state": "rejected", "message": f"The photo is larger than {settings.EXAMS['MAX_PHOTO_MB']} MB."}
    data = upload.read()
    digest = hashlib.sha256(data).hexdigest()
    again = Scan.objects.filter(event=event, sha256=digest).exclude(status=Scan.Status.REJECTED).select_related(
        "sheet__candidate").first()
    if again is not None and again.sheet_id:  # the phone sent the same photo twice (a retry on a weak network)
        return _scan_answer(again, again.sheet, "This photo was already received.")

    folder = scans_dir(event)
    name = uuid.uuid4().hex
    raw = folder / f"{name}.upload"
    out = folder / f"{name}.jpg"
    raw.write_bytes(data)
    try:
        res = run_reader(raw, template_for(event.design), out)
    finally:
        raw.unlink(missing_ok=True)
    if not res.get("ok"):
        reason = res.get("reason", "error")
        Scan.objects.create(event=event, status=Scan.Status.REJECTED, reason=reason, sha256=digest, uploaded_by=user)
        return {"ok": False, "state": "rejected", "reason": reason,
                "message": REJECT_MESSAGES.get(reason, REJECT_MESSAGES["error"])}

    relative = f"event-{event.pk}/{name}.jpg"
    reading = {"id": res["id"], "answers": res["answers"], "values": res.get("values"), "quality": res.get("quality"),
               "turn": res.get("turn", 0), "set": res.get("set"), "set_values": res.get("set_values")}
    answers, doubts = _stored_answers(res["answers"], event.question_count)
    digits = res["id"]
    for _ in range(2):
        try:
            with transaction.atomic():
                return _file_scan(event, user, relative, digest, reading, answers, doubts, digits)
        except IntegrityError:  # two phones sent the same ID at the same moment: file it again as a second sheet
            continue
    return {"ok": False, "state": "rejected", "message": "Could not save this sheet. Scan it again."}


def _file_scan(event, user, relative, digest, reading, answers, doubts, digits):
    candidate = None
    if "?" not in digits:
        candidate = Candidate.objects.select_for_update().filter(event=event, id_number=int(digits)).first()
    existing = None
    if candidate is not None:
        existing = Sheet.objects.filter(event=event, candidate=candidate).exclude(status=Sheet.Status.VOID).first()

    if existing is not None:
        first = existing.scans.filter(status=Scan.Status.ACCEPTED).order_by("id").first()
        before = (first.reading.get("answers") or [])[:event.question_count] if first else []
        now = reading["answers"][:event.question_count]
        diffs = [i + 1 for i, (a, b) in enumerate(zip(before, now)) if a != b]
        set_differs = bool(first is not None and event.has_sets and first.reading.get("set") != reading.get("set"))
        if first is not None and not diffs and not set_differs:
            scan = Scan.objects.create(event=event, sheet=existing, status=Scan.Status.REPEAT, image=relative,
                                       sha256=digest, reading=reading, uploaded_by=user)
            if not existing.second_scan_ok:
                existing.second_scan_ok = True
                existing.save(update_fields=["second_scan_ok", "updated_at"])
            return _scan_answer(scan, existing, "Already scanned. The second photo reads the same.")
        if first is not None and len(diffs) <= SAME_SHEET_MAX_DIFFS:
            scan = Scan.objects.create(event=event, sheet=existing, status=Scan.Status.CONFLICT, image=relative,
                                       sha256=digest, reading=reading, uploaded_by=user)
            existing.doubts = sorted(set(existing.doubts) | set(diffs))
            for q in diffs:
                existing.answers[q - 1] = None
            if set_differs and not existing.set_manual:  # the two photos disagree about the set: a person chooses
                existing.set_read, existing.set_index = "F", None
            refresh_status(existing, event)
            existing.save(update_fields=["doubts", "answers", "set_read", "set_index", "set_issue", "status", "updated_at"])
            what = f"{len(diffs)} mark(s)" if diffs else "the set code"
            if diffs and set_differs:
                what += " and the set code"
            return _scan_answer(scan, existing, f"Already scanned, but {what} read differently this time. "
                                                "A person must look.")
        candidate = None  # a different paper carrying an ID that is already used

    set_read, set_index = _stored_set(reading.get("set"), event)
    sheet = Sheet(event=event, candidate=candidate, id_read=digits, answers=answers, doubts=doubts, image=relative,
                  set_read=set_read, set_index=set_index, created_by=user, status=Sheet.Status.OK)
    refresh_status(sheet, event)
    sheet.save()
    scan = Scan.objects.create(event=event, sheet=sheet, status=Scan.Status.ACCEPTED, image=relative, sha256=digest,
                               reading=reading, uploaded_by=user)
    note = ""
    if existing is not None:
        note = f"{existing.candidate.wikischolar_id} already has a sheet. Check the ID written on this one."
    elif candidate is None:
        note = ("The ID bubbles are not clear. Choose the student." if "?" in digits
                else f"No student with ID ending {digits} is on this exam's list. Choose the student.")
    elif sheet.set_issue:
        note = SET_ISSUES[sheet.set_issue] + " A person must choose the set."
    return _scan_answer(scan, sheet, note)


def _scan_answer(scan, sheet, message=""):
    c = sheet.candidate
    answered = sum(1 for a in sheet.answers if a is not None and a != BLANK)
    state = {Sheet.Status.OK: "ok", Sheet.Status.NEEDS_ID: "needs_id", Sheet.Status.NEEDS_SET: "needs_set",
             Sheet.Status.NEEDS_REVIEW: "needs_review", Sheet.Status.VOID: "void"}[sheet.status]
    if scan.status == Scan.Status.REPEAT:
        state = "repeat"
    event = sheet.event
    set_name = set_letter(event, sheet.set_index) if event.has_sets and sheet.set_index is not None else ""
    return {"ok": True, "state": state, "sheet": sheet.pk, "wikischolar_id": c.wikischolar_id if c else "",
            "name": c.name if c else "", "id_read": sheet.id_read, "answered": answered,
            "doubts": len(sheet.doubts), "set": set_name, "message": message}


# --------------------------------------------------------------------------- #
# Decisions a person makes
# --------------------------------------------------------------------------- #
def answer_label(value, labels="en"):
    if value is None:
        return "?"
    if value == BLANK:
        return "Blank"
    if value == MULTI:
        return "Several"
    return LETTERS[labels][value]


@transaction.atomic
def decide_answer(sheet, question, value, *, request, reason=""):
    """A person settles one question on one sheet: 0..3, BLANK or MULTI."""
    event = sheet.event
    require_ended(event)
    require_open(event, request.user)
    sheet = Sheet.objects.select_for_update().get(pk=sheet.pk)
    if sheet.status == Sheet.Status.VOID:
        raise ExamError("This sheet has been set aside.")
    if value not in (0, 1, 2, 3, BLANK, MULTI) or not 1 <= question <= event.question_count:
        raise ExamError("That is not a possible answer.")
    doubtful = question in sheet.doubts
    if not doubtful:
        if not can_manage(request.user):
            raise ExamError("Only a mark the reader was unsure about can be decided here.")
        if not reason.strip():
            raise ExamError("Write why this answer is being changed.")
    before = sheet.answers[question - 1]
    sheet.answers[question - 1] = value
    sheet.doubts = [q for q in sheet.doubts if q != question]
    refresh_status(sheet, event)
    sheet.save(update_fields=["answers", "doubts", "set_issue", "status", "updated_at"])
    Decision.objects.create(event=event, sheet=sheet, kind=Decision.Kind.ANSWER, question=question,
                            before=answer_label(before), after=answer_label(value), reason=reason.strip()[:255],
                            actor=request.user)
    if not doubtful:
        audit.record("exam.answer.changed", request=request, entity=event,
                     meta={"sheet": sheet.pk, "question": question, "before": answer_label(before),
                           "after": answer_label(value), "reason": reason.strip()})
    return sheet


@transaction.atomic
def assign_candidate(sheet, candidate, *, request, reason=""):
    """A person chooses (or corrects) whose sheet this is."""
    event = sheet.event
    require_ended(event)
    require_open(event, request.user)
    sheet = Sheet.objects.select_for_update().get(pk=sheet.pk)
    if sheet.status == Sheet.Status.VOID:
        raise ExamError("This sheet has been set aside.")
    if candidate.event_id != event.pk:
        raise ExamError("That student is not on this exam's list.")
    if sheet.candidate_id == candidate.pk:
        return sheet
    other = Sheet.objects.filter(event=event, candidate=candidate).exclude(status=Sheet.Status.VOID).exclude(pk=sheet.pk).first()
    if other is not None:
        raise ExamError(f"{candidate.wikischolar_id} already has sheet #{other.pk}. Set one of the two aside first.")
    before = sheet.candidate.wikischolar_id if sheet.candidate_id else f"read as {sheet.id_read}"
    sheet.candidate = candidate
    sheet.id_manual = True
    refresh_status(sheet, event)
    sheet.save(update_fields=["candidate", "id_manual", "set_issue", "status", "updated_at"])
    Decision.objects.create(event=event, sheet=sheet, kind=Decision.Kind.ID, before=before,
                            after=candidate.wikischolar_id, reason=reason.strip()[:255], actor=request.user)
    audit.record("exam.sheet.student_chosen", request=request, entity=event,
                 meta={"sheet": sheet.pk, "before": before, "after": candidate.wikischolar_id})
    return sheet


def set_read_label(sheet, event):
    """What the set bubbles of a sheet showed, in words."""
    if sheet.set_read in ("0", "1", "2", "3"):
        return set_letter(event, int(sheet.set_read))
    return {"B": "no bubble filled", "M": "several bubbles filled", "F": "not clear"}.get(sheet.set_read, "no set bubbles read")


@transaction.atomic
def decide_set(sheet, index, *, request, reason=""):
    """A person settles which set a sheet belongs to. Examiners do this when the reader could not
    (or the answers fit another set); changing a set that was read clearly needs a Super Admin
    and a reason."""
    event = sheet.event
    require_ended(event)
    require_open(event, request.user)
    sheet = Sheet.objects.select_for_update().get(pk=sheet.pk)
    if sheet.status == Sheet.Status.VOID:
        raise ExamError("This sheet has been set aside.")
    if not event.has_sets:
        raise ExamError("This exam has no sets.")
    if index not in range(event.set_count):
        raise ExamError("That is not one of this exam's sets.")
    issue = _set_issue(sheet, event, _marking(event))
    if not issue:
        if sheet.set_index == index:
            return sheet
        if not can_manage(request.user):
            raise ExamError("Only a set the reader could not settle can be chosen here.")
        if not reason.strip():
            raise ExamError("Write why the set is being changed.")
    before = set_letter(event, sheet.set_index) if sheet.set_index is not None else set_read_label(sheet, event)
    sheet.set_index = index
    sheet.set_manual = True
    refresh_status(sheet, event)
    sheet.save(update_fields=["set_index", "set_manual", "set_issue", "status", "updated_at"])
    Decision.objects.create(event=event, sheet=sheet, kind=Decision.Kind.SET, before=before,
                            after=set_letter(event, index), reason=(reason.strip() or SET_ISSUES.get(issue, ""))[:255],
                            actor=request.user)
    audit.record("exam.sheet.set_chosen", request=request, entity=event,
                 meta={"sheet": sheet.pk, "read": sheet.set_read, "before": before, "after": set_letter(event, index),
                       "why": issue or "changed", "reason": reason.strip()})
    return sheet


@transaction.atomic
def void_sheet(sheet, *, request, reason):
    event = sheet.event
    require_open(event, request.user)
    if not reason.strip():
        raise ExamError("Write why this sheet is being set aside.")
    if sheet.status == Sheet.Status.VOID:
        return sheet
    before = sheet.status
    sheet.status = Sheet.Status.VOID
    sheet.void_reason = reason.strip()[:255]
    sheet.save(update_fields=["status", "void_reason", "updated_at"])
    Decision.objects.create(event=event, sheet=sheet, kind=Decision.Kind.VOID, before=before, after="void",
                            reason=sheet.void_reason, actor=request.user)
    audit.record("exam.sheet.set_aside", request=request, entity=event, meta={"sheet": sheet.pk, "reason": sheet.void_reason})
    return sheet


@transaction.atomic
def restore_sheet(sheet, *, request):
    event = sheet.event
    require_open(event, request.user)
    if sheet.status != Sheet.Status.VOID:
        return sheet
    if sheet.candidate_id and Sheet.objects.filter(event=event, candidate_id=sheet.candidate_id).exclude(
            status=Sheet.Status.VOID).exists():
        sheet.candidate = None  # that student has another sheet now: this one needs a person again
    sheet.status = Sheet.Status.OK
    sheet.void_reason = ""
    refresh_status(sheet, event)
    sheet.save(update_fields=["status", "void_reason", "candidate", "set_issue", "updated_at"])
    Decision.objects.create(event=event, sheet=sheet, kind=Decision.Kind.RESTORE, before="void", after=sheet.status,
                            actor=request.user)
    audit.record("exam.sheet.restored", request=request, entity=event, meta={"sheet": sheet.pk})
    return sheet


# --------------------------------------------------------------------------- #
# Counting, results
# --------------------------------------------------------------------------- #
def counts(event):
    """The numbers the event pages show, in one place."""
    by_status = Counter(event.sheets.values_list("status", flat=True))
    cands = event.candidates
    live = sum(n for s, n in by_status.items() if s != Sheet.Status.VOID)
    with_sheet = event.sheets.exclude(status=Sheet.Status.VOID).exclude(candidate=None).values("candidate").distinct().count()
    return {
        **attendance_counts(event),
        "sheets": live, "ok": by_status.get(Sheet.Status.OK, 0), "needs_id": by_status.get(Sheet.Status.NEEDS_ID, 0),
        "needs_set": by_status.get(Sheet.Status.NEEDS_SET, 0),
        "needs_review": by_status.get(Sheet.Status.NEEDS_REVIEW, 0), "void": by_status.get(Sheet.Status.VOID, 0),
        "open_items": (by_status.get(Sheet.Status.NEEDS_ID, 0) + by_status.get(Sheet.Status.NEEDS_SET, 0)
                       + by_status.get(Sheet.Status.NEEDS_REVIEW, 0)),
        "rejected": event.scans.filter(status=Scan.Status.REJECTED).count(),
        "with_sheet": with_sheet,
        "present_without_sheet": cands.filter(is_present=True).exclude(
            pk__in=event.sheets.exclude(status=Sheet.Status.VOID).exclude(candidate=None).values("candidate")).count(),
        "absent_with_sheet": cands.filter(is_present=False, pk__in=event.sheets.exclude(
            status=Sheet.Status.VOID).exclude(candidate=None).values("candidate")).count(),
    }


def mark_sheet(answers, key, event):
    correct = wrong = blank = multi = 0
    for a, k in zip(answers, key):
        if a == BLANK or a is None:
            blank += 1
        elif a == MULTI:
            multi += 1
        elif a == k:
            correct += 1
        else:
            wrong += 1
    score = event.marks_correct * correct - event.marks_wrong * (wrong + multi)
    return correct, wrong, blank, multi, score


@transaction.atomic
def compute_results(event):
    """Mark every ready sheet against the current key and rank. Equal marks share a rank (1, 2, 2, 4).
    In an exam with sets, each sheet's answers are first put back into the uploaded question order
    through the order of its own set; a sheet whose set is not settled is not ready, so not marked."""
    paper, key = _key(event)
    orders = paper_orders(paper, event)
    if len(key) != event.question_count:
        raise ExamError("The question paper does not have this exam's number of questions. Upload it again.")
    refresh_sheets(event)
    rows = []
    for sheet in event.sheets.filter(status=Sheet.Status.OK).select_related("candidate"):
        answers = sheet.answers[:event.question_count]
        if orders is not None:
            if sheet.set_index is None or not 0 <= sheet.set_index < len(orders):
                raise ExamError(f"Sheet #{sheet.pk} has no set. Choose its set first.")
            answers = sets.to_master(answers, orders[sheet.set_index])
        correct, wrong, blank, multi, score = mark_sheet(answers, key, event)
        flags = []
        if sheet.id_manual:
            flags.append("ID chosen by a person")
        if orders is not None and sheet.set_manual:
            flags.append("set chosen by a person")
        if sheet.decisions.filter(kind=Decision.Kind.ANSWER).exists():
            flags.append("marks decided by a person")
        rows.append(Result(event=event, candidate=sheet.candidate, sheet=sheet, paper_version=paper.version,
                           set_index=sheet.set_index if orders is not None else None,
                           correct=correct, wrong=wrong, blank=blank, multi=multi, score=score, rank=0,
                           flags="; ".join(flags)))
    rows.sort(key=lambda r: (-r.score, r.wrong + r.multi, r.candidate.wikischolar_id))
    tally = Counter(r.score for r in rows)
    rank = 0
    for i, r in enumerate(rows):
        if i == 0 or r.score != rows[i - 1].score:
            rank = i + 1
        r.rank = rank
        r.is_tied = tally[r.score] > 1
    Result.objects.filter(event=event).delete()
    Result.objects.bulk_create(rows)
    return len(rows)


def submit_problems(event, sheets_collected, note):
    """Why the event cannot be submitted yet (empty list = it can)."""
    c = counts(event)
    problems = []
    if not event.has_ended:
        problems.append("The exam time is not over yet.")
    if current_paper(event) is None:
        problems.append("No question paper (answer key) has been uploaded.")
    if c["sheets"] == 0:
        problems.append("No sheet has been scanned.")
    if c["needs_id"]:
        problems.append(f"{c['needs_id']} sheet(s) still need a student chosen.")
    if c["needs_set"]:
        problems.append(f"{c['needs_set']} sheet(s) still need their set chosen.")
    if c["needs_review"]:
        problems.append(f"{c['needs_review']} sheet(s) still have marks to decide.")
    mismatch = []
    if sheets_collected is not None and sheets_collected != c["sheets"]:
        mismatch.append(f"{sheets_collected} sheets were collected but {c['sheets']} are scanned")
    if c["present_without_sheet"]:
        mismatch.append(f"{c['present_without_sheet']} student(s) marked present have no sheet")
    if c["absent_with_sheet"]:
        mismatch.append(f"{c['absent_with_sheet']} student(s) marked absent have a sheet")
    if mismatch and not note.strip():
        problems.append("The numbers do not match (" + "; ".join(mismatch) + "). Fix it, or explain it in the note.")
    return problems


@transaction.atomic
def submit(event, *, request, sheets_collected, note=""):
    user = request.user
    if not event.is_open:
        raise ExamError("This exam has already been submitted.")
    if not is_lead(user, event):
        raise ExamError("Only the lead examiner can submit the results.")
    if sheets_collected is None:
        raise ExamError("Count the paper sheets and enter the number.")
    if event.has_ended:
        refresh_sheets(event)  # every sheet is checked against the sets once more before it is marked
    problems = submit_problems(event, sheets_collected, note)
    if problems:
        raise ExamError(" ".join(problems))
    n = compute_results(event)
    event.status = ExamEvent.Status.SUBMITTED
    event.sheets_collected = sheets_collected
    event.submit_note = note.strip()
    event.submitted_at = timezone.now()
    event.submitted_by = user
    event.save()
    lock_design(event.design, request=request)
    audit.record("exam.submitted", request=request, entity=event,
                 meta={"results": n, "sheets_collected": sheets_collected, "note": event.submit_note, **counts(event)})
    return n


@transaction.atomic
def reopen(event, *, request, reason):
    if not can_manage(request.user):
        raise ExamError("Only a Super Admin can reopen an exam.")
    if event.is_open:
        return
    if not reason.strip():
        raise ExamError("Write why the exam is being reopened.")
    before = event.status
    event.status = ExamEvent.Status.OPEN
    event.finalised_at = None
    event.finalised_by = None
    event.save()
    audit.record("exam.reopened", request=request, entity=event, meta={"from": before, "reason": reason.strip()})


def finalise(event, *, request):
    if not can_manage(request.user):
        raise ExamError("Only a Super Admin can make results final.")
    if event.status != ExamEvent.Status.SUBMITTED:
        raise ExamError("The lead examiner must submit the exam first.")
    refresh_sheets(event)
    waiting = counts(event)["open_items"]
    if waiting:  # kept outside the transaction below, so the waiting sheets stay marked as waiting
        raise ExamError(f"{waiting} sheet(s) are waiting for a person. Decide them before making the results final.")
    with transaction.atomic():
        n = compute_results(event)
        event.status = ExamEvent.Status.FINAL
        event.finalised_at = timezone.now()
        event.finalised_by = request.user
        event.save()
        audit.record("exam.finalised", request=request, entity=event, meta={"results": n})


def can_see_results(user, event):
    """Examiners see results once the lead has submitted; a Super Admin also sees a preview after the end."""
    return not event.is_open or (can_manage(user) and event.has_ended)


RESULT_HEADINGS = ["Rank", "WikiScholar ID", "Name", "Class", "Section", "Roll", "SID", "School", "District",
                   "Region", "Correct", "Wrong", "Blank", "Marks", "Status", "Notes"]


def result_rows(event, contacts=False):
    """Result table for download: ranked students, then students without a marked sheet.
    `contacts` adds the guardian phone and email (Super Admin only)."""
    extra = {}
    if contacts:
        ids = list(event.candidates.values_list("wikischolar_id", flat=True))
        extra = {s.wikischolar_id: (s.phone, s.email) for s in registration.students_by_wikischolar_id(ids)}
    rows, seen = [], set()
    with_sets = event.has_sets  # an exam with sets has a "Set" column after "Region"

    def base(c, set_name=""):
        return [c.wikischolar_id, c.name, c.current_class, c.section, c.class_roll, c.sid, c.school_name,
                c.district_name, c.region_name] + ([set_name] if with_sets else [])

    for r in event.results.select_related("candidate"):
        c = r.candidate
        seen.add(c.pk)
        note = "; ".join(x for x in [("tied" if r.is_tied else ""), r.flags] if x)
        marks = int(r.score) if r.score == int(r.score) else float(r.score)
        set_name = set_letter(event, r.set_index) if r.set_index is not None else ""
        row = [r.rank] + base(c, set_name) + [r.correct, r.wrong + r.multi, r.blank, marks, "Marked", note]
        rows.append(row + list(extra.get(c.wikischolar_id, ("", ""))) if contacts else row)
    for c in event.candidates.exclude(pk__in=seen):
        status = "Absent" if c.is_present is False else "No sheet"
        row = [""] + base(c) + ["", "", "", "", status, ""]
        rows.append(row + list(extra.get(c.wikischolar_id, ("", ""))) if contacts else row)
    headings = list(RESULT_HEADINGS)
    if with_sets:
        headings.insert(headings.index("Region") + 1, "Set")
    return headings + (["Guardian phone", "Email"] if contacts else []), rows


def item_analysis(event, key, orders=None):
    """Per question (in the uploaded order): how many ready sheets chose each option, left it blank
    or marked several. `orders`: the set orders of an exam with sets (`paper_orders`)."""
    table = [{"n": i + 1, "key": k, "picks": [0, 0, 0, 0], "blank": 0, "multi": 0, "correct": 0}
             for i, k in enumerate(key)]
    total = 0
    for answers, set_index in event.sheets.filter(status=Sheet.Status.OK).values_list("answers", "set_index"):
        if orders is not None:
            if set_index is None or not 0 <= set_index < len(orders) or len(answers) < len(key):
                continue
            answers = sets.to_master(answers[:len(key)], orders[set_index])
        total += 1
        for row, a in zip(table, answers):
            if a is None or a == BLANK:
                row["blank"] += 1
            elif a == MULTI:
                row["multi"] += 1
            else:
                row["picks"][a] += 1
                row["correct"] += a == row["key"]
    for row in table:
        row["percent"] = round(100 * row["correct"] / total) if total else None
    return table, total


def register_pdf(event):
    """The printable attendance register for the exam room: one line per candidate with room for a
    signature. (Who came is marked on the Attendance page, at the door.)"""
    s = render.s
    start = timezone.localtime(event.starts_at)
    out = ['#set page(paper: "a4", margin: (x: 14mm, y: 14mm), '
           'footer: context align(center, text(size: 8pt, counter(page).display("1 / 1", both: true))))',
           '#set text(font: "Hind Siliguri", size: 9.5pt)',
           f'#align(center, text(size: 14pt, weight: "bold", {s(event.name)}))',
           f'#align(center, text(size: 10pt, {s("Attendance register · " + start.strftime("%d/%m/%Y") + (" · " + event.venue if event.venue else ""))}))',
           '#v(2mm)']
    out.append('#table(columns: (9mm, 30mm, 1fr, 12mm, 1fr, 34mm), stroke: 0.4pt + black, inset: (x: 2mm, y: 2.6mm), '
               'table.header([*\\#*], [*WikiScholar ID*], [*Name*], [*Class*], [*School*], [*Signature*]),')
    for i, c in enumerate(event.candidates.all()):
        out.append(f'[{i + 1}], [#text({s(c.wikischolar_id)})], [#text({s(c.name)})], [#text({s(c.current_class)})], '
                   f'[#text(size: 8.5pt, {s(c.school_name)})], [],')
    out.append(')')
    return render.compile_typst("\n".join(out))


def no_decimal_zero(value):
    """7.00 -> 7, 7.50 -> 7.5 (for showing marks)."""
    if isinstance(value, Decimal):
        value = value.normalize()
        return format(value, "f")
    return value


# --------------------------------------------------------------------------- #
# Messages to an exam's students (sent as the site's normal email / SMS batches)
# --------------------------------------------------------------------------- #
MESSAGE_GROUPS = [
    ("all", "Everyone on the list"),
    ("present", "Marked present"),
    ("absent", "Marked absent"),
    ("unmarked", "Attendance not marked"),
    ("result", "Everyone with a result"),
    ("top", "Top students by rank"),
]
MESSAGE_WORDS = ["{exam}", "{venue}", "{date}", "{time}"]


def clean_message_group(group, top):
    """(group, top) made safe: an unknown group is "all"; top is 1..10000 and only kept for "top"."""
    group = group if group in dict(MESSAGE_GROUPS) else "all"
    try:
        top = max(1, min(int(top), 10000))
    except (TypeError, ValueError):
        top = 10
    return group, (top if group == "top" else None)


def message_group_label(group, top=None):
    if group == "top":
        return f"top {top} by rank (ties included)"
    return dict(MESSAGE_GROUPS).get(group, "").lower()


def message_recipients(event, group, top=None):
    """The registered students behind a group of this exam's candidates, as a queryset.
    Results exist only after the exam is submitted, so "result" and "top" are empty before that."""
    cands = event.candidates.all()
    if group == "present":
        cands = cands.filter(is_present=True)
    elif group == "absent":
        cands = cands.filter(is_present=False)
    elif group == "unmarked":
        cands = cands.filter(is_present__isnull=True)
    elif group in ("result", "top"):
        results = event.results.all()
        if group == "top":
            results = results.filter(rank__lte=top or 10)
        cands = cands.filter(pk__in=results.values("candidate_id"))
    return registration.students_by_ids(cands.values("student_id"))


def fill_exam_words(event, text):
    """Replace {exam}, {venue}, {date} and {time} (the same for every recipient). {name} and
    {wikischolar_id} are left for the sender, which fills them per student."""
    start = timezone.localtime(event.starts_at)
    hour = start.strftime("%I:%M %p").lstrip("0")
    values = {"{exam}": event.name, "{venue}": event.venue, "{date}": start.strftime("%d/%m/%Y"), "{time}": hour}
    for word, value in values.items():
        text = text.replace(word, value)
    return text


def message_snapshot(event, group, top=None):
    """Stored with the batch: where it came from and who it went to (shown on the batch page)."""
    snap = {"exam": event.pk, "exam_name": event.name, "exam_group": message_group_label(group, top),
            "exam_group_code": group}
    if top:
        snap["exam_top"] = top
    return snap
