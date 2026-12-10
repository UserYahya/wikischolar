"""Exam pages. Super Admins set exams up ("exams.manage"); examiners work on the exams they are
assigned to ("exams.work"). Every event page goes through `services.get_event`, which answers 404
for an event the person is not assigned to."""
import csv
import io
import uuid

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core import audit
from apps.core.permissions import require_perm
from apps.dashboard.forms import ComposeForm
from apps.notifications import services as notify
from apps.notifications.models import Channel

from . import services, xlsx
from .forms import DesignForm, EventForm, PaperForm, StaffForm
from .models import BLANK, MULTI, Candidate, ExamEvent, ExamStaff, Scan, Sheet, SheetDesign
from .omr import render as omr_render
from .omr import spec
from .services import ExamError

manage = require_perm("exams.manage")
work = require_perm("exams.work")
WAITING = [Sheet.Status.NEEDS_ID, Sheet.Status.NEEDS_SET, Sheet.Status.NEEDS_REVIEW]  # sheets a person must decide


def _can_message(user):
    """Messages go to students' own addresses and numbers: only someone who may both manage exams and
    send messages (a Super Admin) gets the page."""
    return services.can_manage(user) and user.has_perm_code("messages.send")


def _ctx(request, event, tab, **extra):
    return {"event": event, "tab": tab, "can_manage": services.can_manage(request.user),
            "can_message": _can_message(request.user),
            "is_lead": services.is_lead(request.user, event), "c": services.counts(event),
            "can_results": services.can_see_results(request.user, event), **extra}


def _fail(request, error):
    messages.error(request, str(error))


def _download(body, filename, content_type):
    resp = HttpResponse(body, content_type=content_type)
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    resp["Cache-Control"] = "no-store"
    return resp


def _slug(event):
    return f"exam-{event.pk}"


# --------------------------------------------------------------------------- #
# Events
# --------------------------------------------------------------------------- #
@work
def event_list(request):
    events = list(services.events_for(request.user))
    for e in events:
        e.c = services.counts(e)
    return render(request, "exams/event_list.html", {
        "events": events, "can_manage": services.can_manage(request.user),
        "reader_ok": services.reader_available()})


@manage
def event_edit(request, pk=None):
    event = get_object_or_404(ExamEvent, pk=pk) if pk else None
    if event and event.is_final:
        _fail(request, "The results are final. Reopen the exam before changing it.")
        return redirect("exams:event", event.pk)
    initial = {}
    if not event:  # "New exam with this sheet" on an answer-sheet page carries ?design=
        chosen = SheetDesign.objects.filter(pk=request.GET.get("design")).first() if request.GET.get("design", "").isdigit() else None
        if chosen:
            initial = {"design": chosen, "question_count": chosen.question_count, "set_count": chosen.set_count}
        else:  # no sheet chosen: one that fits the numbers typed here is found or made on saving
            initial = {"question_count": services.default_design(request.user).question_count, "set_count": 1}
    # taken before the form is checked: checking it already puts the new values on the exam
    before = audit.snapshot(event) if event else None
    sets_before, design_before = (event.set_count, event.design_id) if event else (None, None)
    form = EventForm(request.POST or None, instance=event, initial=initial)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        made = False
        if form.cleaned_data.get("design") is None:
            obj.design, made = services.fitting_design(request.user, obj.question_count, obj.set_count, request=request)
        if not event:
            obj.created_by = request.user
        obj.save()
        audit.record("exam.updated" if event else "exam.created", request=request, entity=obj,
                     before=before, after=audit.snapshot(obj))
        if event and sets_before != obj.set_count and form.has_sheets:
            services.refresh_sheets(obj)  # which sheets need their set chosen depends on the number of sets
        if made:
            messages.warning(request, f"A new answer sheet was made for this exam: “{obj.design.name}” (version "
                                      f"{obj.design.form_code}). Check it and print this one: sheets of another "
                                      "version are refused when scanned.")
        elif design_before != obj.design_id:
            messages.info(request, f"This exam uses the answer sheet “{obj.design.name}” (version {obj.design.form_code}).")
        if event:
            messages.success(request, "Saved.")
            return redirect("exams:event", obj.pk)
        messages.success(request, "Exam created. Next: upload its questions.")
        return redirect("exams:paper", obj.pk)  # the questions come before students and examiners
    return render(request, "exams/event_form.html", {"form": form, "event": event})


@work
def event_home(request, pk):
    event = services.get_event(request.user, pk)
    paper = services.current_paper(event)
    c = services.counts(event)
    return render(request, "exams/event_home.html", _ctx(
        request, event, "home", paper=paper, staff=event.staff.select_related("admin"),
        problems=services.submit_problems(event, event.sheets_collected, "x") if event.is_open and c["sheets"] else [],
        reader_ok=services.reader_available()))


@manage
@require_POST
def event_archive(request, pk):
    event = get_object_or_404(ExamEvent, pk=pk)
    event.is_archived = not event.is_archived
    event.save(update_fields=["is_archived", "updated_at"])
    audit.record("exam.archived" if event.is_archived else "exam.unarchived", request=request, entity=event)
    messages.success(request, "Archived. It no longer shows in the list." if event.is_archived else "Restored.")
    return redirect("exams:events")


# --------------------------------------------------------------------------- #
# Candidates, attendance, examiners
# --------------------------------------------------------------------------- #
@manage
def candidates(request, pk):
    event = services.get_event(request.user, pk)
    if request.method == "POST":
        try:
            op = request.POST.get("op")
            if op == "add":
                added, already, problems = services.add_candidates(event, request.POST.get("ids", ""), request=request)
                messages.success(request, f"{added} student(s) added." + (f" {already} were already on the list." if already else ""))
                for p in problems[:15]:
                    messages.warning(request, p)
                if len(problems) > 15:
                    messages.warning(request, f"…and {len(problems) - 15} more lines with a problem.")
            elif op == "remove":
                services.remove_candidate(get_object_or_404(Candidate, pk=request.POST.get("candidate"), event=event),
                                          request=request)
                messages.success(request, "Removed from this exam.")
            elif op == "refresh":
                n = services.refresh_candidates(event, request=request)
                messages.success(request, f"Details of {n} student(s) copied again from registration.")
        except ExamError as e:
            _fail(request, e)
        return redirect("exams:candidates", event.pk)
    return render(request, "exams/candidates.html", _ctx(
        request, event, "candidates", rows=event.candidates.all(),
        with_sheet=set(event.sheets.exclude(candidate=None).values_list("candidate_id", flat=True))))


@work
def register_pdf(request, pk):
    event = services.get_event(request.user, pk)
    try:
        pdf = services.register_pdf(event)
    except omr_render.RenderError as e:
        _fail(request, e)
        return redirect("exams:event", event.pk)
    audit.record("exam.register.downloaded", request=request, entity=event)
    return _download(pdf, f"{_slug(event)}-register.pdf", "application/pdf")


@work
def attendance(request, pk):
    """Marked at the door of the hall: present or absent, whether a guardian came, and (kept by the
    service) who pressed it and when. The page asks again every few seconds, so several people at
    the door see each other's marks."""
    event = services.get_event(request.user, pk)
    fetch = request.headers.get("X-Requested-With") == "fetch"
    op = (request.POST.get("op") or "mark") if request.method == "POST" else ""
    find = ""
    if op == "find":  # a POST, so a phone number or an email address is never part of a URL
        find = request.POST.get("q", "").strip()[:254]
        if fetch:
            return JsonResponse({"ok": True, "ids": services.find_by_contact(event, find)})
    elif op:
        candidate = get_object_or_404(Candidate, pk=request.POST.get("candidate"), event=event)
        try:
            if op == "guardian":
                candidate = services.set_guardian(candidate, request.POST.get("guardian") == "1", request.user,
                                                  request=request)
            else:
                mark = request.POST.get("mark")
                if mark not in services.ATTENDANCE_MARKS:
                    raise ExamError("Choose Present or Absent.")
                candidate = services.mark_present(candidate, services.ATTENDANCE_MARKS[mark], request.user,
                                                  request=request)
        except ExamError as e:
            if fetch:
                return JsonResponse({"ok": False, "message": str(e)}, status=409)
            _fail(request, e)
            return redirect("exams:attendance", event.pk)
        if fetch:
            return JsonResponse({"ok": True, **services.attendance_counts(event), "row": services.attendance_row(candidate)})
        return redirect("exams:attendance", event.pk)
    if fetch:
        return JsonResponse({"ok": True, **services.attendance_counts(event),
                             "rows": [services.attendance_row(c) for c in services.attendance_list(event)]})
    return render(request, "exams/attendance.html", _ctx(
        request, event, "attendance", rows=services.attendance_list(event, find), find=find))


@manage
def staff(request, pk):
    event = services.get_event(request.user, pk)
    form = StaffForm(request.POST if request.POST.get("op") == "add" else None, event=event)
    if request.method == "POST":
        op = request.POST.get("op")
        if op == "add" and form.is_valid():
            s = ExamStaff.objects.create(event=event, admin=form.cleaned_data["admin"],
                                         is_lead=form.cleaned_data["is_lead"], added_by=request.user)
            audit.record("exam.examiner.assigned", request=request, entity=event,
                         meta={"examiner": s.admin.email, "lead": s.is_lead})
            messages.success(request, f"{s.admin.full_name} can now work on this exam.")
            return redirect("exams:staff", event.pk)
        if op in ("remove", "lead"):
            s = get_object_or_404(ExamStaff, pk=request.POST.get("staff"), event=event)
            if op == "remove":
                audit.record("exam.examiner.removed", request=request, entity=event, meta={"examiner": s.admin.email})
                s.delete()
                messages.success(request, "Removed from this exam.")
            else:
                s.is_lead = not s.is_lead
                s.save(update_fields=["is_lead", "updated_at"])
                audit.record("exam.examiner.lead_changed", request=request, entity=event,
                             meta={"examiner": s.admin.email, "lead": s.is_lead})
            return redirect("exams:staff", event.pk)
    return render(request, "exams/staff.html", _ctx(
        request, event, "staff", form=form, rows=event.staff.select_related("admin").order_by("-is_lead", "admin__full_name")))


# --------------------------------------------------------------------------- #
# Question paper and key
# --------------------------------------------------------------------------- #
@manage
def paper(request, pk):
    event = services.get_event(request.user, pk)
    form = PaperForm(request.POST or None, request.FILES or None)
    errors, warnings = [], []
    if request.method == "POST" and form.is_valid():
        try:
            obj, errors, warnings = services.upload_paper(event, form.cleaned_data["file"].read(), request=request,
                                                          note=form.cleaned_data["note"])
            if obj is not None:
                messages.success(request, f"Version {obj.version} saved: {obj.question_count} questions. "
                                          "The answers are locked until the exam ends.")
                for w in warnings[:10]:
                    messages.warning(request, w)
                return redirect("exams:paper", event.pk)
        except xlsx.QuestionFileError as e:
            errors = [str(e)]
        except ExamError as e:
            errors = [str(e)]
    return render(request, "exams/paper.html", _ctx(
        request, event, "paper", form=form, errors=errors, warnings=warnings,
        papers=event.papers.select_related("uploaded_by"), paper=services.current_paper(event),
        set_papers=[{"number": i + 1, "letter": letter} for i, letter in enumerate(services.set_letters(event))]))


@manage
def paper_pdf(request, pk, number=None):
    """The question paper; with sets, the paper of set `number` (1 = the first set)."""
    event = services.get_event(request.user, pk)
    try:
        pdf, obj = services.paper_pdf(event, request=request, set_number=number)
    except (ExamError, omr_render.RenderError) as e:
        _fail(request, e)
        return redirect("exams:paper", event.pk)
    name = f"-set-{'ABCD'[number - 1]}" if number else ""
    return _download(pdf, f"{_slug(event)}-questions{name}-v{obj.version}.pdf", "application/pdf")


@manage
def paper_template(request):
    return _download(xlsx.question_template(), "wikischolar-questions-template.xlsx",
                     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@manage
def answer_key(request, pk):
    event = services.get_event(request.user, pk)
    try:
        obj, questions, key = services.answer_key(event, request=request)
    except ExamError as e:
        _fail(request, e)
        return redirect("exams:paper", event.pk)
    try:
        orders = services.paper_orders(obj, event)
    except ExamError as e:
        _fail(request, e)
        return redirect("exams:paper", event.pk)
    table, total = services.item_analysis(event, key, orders)
    letters = services.LETTERS[event.design.labels]
    for row, q in zip(table, questions):
        row["text"] = q["text"]
        row["letter"] = letters[row["key"]]
        row["answer"] = q["options"][row["key"]]
    set_rows = []  # per place on the paper: which uploaded question each set prints there, and its answer
    if orders is not None:
        for place in range(len(key)):
            set_rows.append({"place": place + 1,
                             "cells": [{"question": order[place] + 1, "letter": letters[key[order[place]]]} for order in orders]})
    return render(request, "exams/answer_key.html", _ctx(
        request, event, "paper", table=table, total=total, paper=obj, letters=letters, set_rows=set_rows,
        set_letters=services.set_letters(event)))


# --------------------------------------------------------------------------- #
# Scanning
# --------------------------------------------------------------------------- #
@work
def scan(request, pk):
    event = services.get_event(request.user, pk)
    recent = (Sheet.objects.filter(event=event).exclude(status=Sheet.Status.VOID).select_related("candidate")
              .order_by("-id")[:8])
    return render(request, "exams/scan.html", _ctx(request, event, "scan", recent=recent,
                                                   reader_ok=services.reader_available(),
                                                   paper=services.current_paper(event),
                                                   upload_max_side=settings.EXAMS.get("UPLOAD_MAX_SIDE", 1600),
                                                   upload_quality=settings.EXAMS.get("UPLOAD_QUALITY", 0.8)))


@work
@require_POST
def scan_upload(request, pk):
    event = services.get_event(request.user, pk)
    photo = request.FILES.get("photo")
    if photo is None:
        return JsonResponse({"ok": False, "state": "rejected", "message": "No photo arrived. Try again."}, status=400)
    try:
        result = services.process_photo(event, photo, request.user)
    except ExamError as e:
        return JsonResponse({"ok": False, "state": "closed", "message": str(e)}, status=409)
    if result.get("ok"):
        services.lock_design(event.design, request=request)
    c = services.counts(event)
    result["counts"] = {"sheets": c["sheets"], "open_items": c["open_items"], "candidates": c["candidates"]}
    return JsonResponse(result)


# --------------------------------------------------------------------------- #
# Sheets: list, one sheet, decisions
# --------------------------------------------------------------------------- #
def _crop(box, zoom, name):
    """Inline style that shows one region (mm) of the straightened sheet image."""
    x0, y0, x1, y1 = box
    return {"name": name, "style": (f"width:{(x1 - x0) * zoom:.0f}px;height:{(y1 - y0) * zoom:.0f}px;"
                                    f"background-size:{spec.PAGE_W * zoom:.0f}px {spec.PAGE_H * zoom:.0f}px;"
                                    f"background-position:-{x0 * zoom:.0f}px -{y0 * zoom:.0f}px;")}


@work
def sheets(request, pk):
    event = services.get_event(request.user, pk)
    show = request.GET.get("show", "attention")
    qs = event.sheets.select_related("candidate", "created_by")
    if show == "attention":
        qs = qs.filter(status__in=WAITING)
    elif show == "ready":
        qs = qs.filter(status=Sheet.Status.OK)
    elif show == "aside":
        qs = qs.filter(status=Sheet.Status.VOID)
    else:
        show = "all"
    missing = []
    if show in ("all", "attention"):
        have = event.sheets.exclude(status=Sheet.Status.VOID).exclude(candidate=None).values("candidate")
        missing = event.candidates.exclude(pk__in=have).exclude(is_present=False)
    rows = list(qs)
    for s in rows:
        s.set_name = services.set_letter(event, s.set_index) if event.has_sets and s.set_index is not None else ""
        s.set_why = services.SET_ISSUES.get(s.set_issue, "")
    return render(request, "exams/sheets.html", _ctx(request, event, "sheets", rows=rows, show=show, missing=missing))


@work
def next_sheet(request, pk):
    event = services.get_event(request.user, pk)
    after = int(request.GET.get("after") or 0)
    todo = event.sheets.filter(status__in=WAITING)
    sheet = todo.filter(pk__gt=after).order_by("id").first() or todo.order_by("id").first()
    if sheet is None:
        messages.success(request, "Nothing is waiting for a person.")
        return redirect("exams:sheets", event.pk)
    return redirect("exams:sheet", event.pk, sheet.pk)


@work
def sheet(request, pk, sid):
    event = services.get_event(request.user, pk)
    obj = get_object_or_404(Sheet.objects.select_related("candidate"), pk=sid, event=event)
    can_manage = services.can_manage(request.user)
    if request.method == "POST":
        op = request.POST.get("op")
        # The decision buttons send their answer in the background (sheet.js), so the page with its
        # other rows stays where it is; without JavaScript the same form posts and the page reloads.
        quiet = op == "answer" and request.headers.get("X-Requested-With") == "fetch"
        try:
            if op == "answer":
                value = {"0": 0, "1": 1, "2": 2, "3": 3, "blank": BLANK, "multi": MULTI}.get(request.POST.get("value"))
                raw = request.POST.get("question", "")
                question = int(raw) if raw.isdigit() else 0
                services.decide_answer(obj, question, value, request=request, reason=request.POST.get("reason", ""))
            elif op == "set":
                raw = request.POST.get("set", "")
                services.decide_set(obj, int(raw) if raw.isdigit() else -1, request=request,
                                    reason=request.POST.get("reason", ""))
            elif op == "student":
                cand = services.find_candidate(event, request.POST.get("wsid", ""))
                if cand is None:
                    raise ExamError("No student with that ID is on this exam's list.")
                services.assign_candidate(obj, cand, request=request, reason=request.POST.get("reason", ""))
                messages.success(request, f"Sheet #{obj.pk} is now {cand.wikischolar_id} · {cand.name}.")
            elif op == "aside":
                services.void_sheet(obj, request=request, reason=request.POST.get("reason", ""))
                messages.success(request, f"Sheet #{obj.pk} set aside.")
            elif op == "restore":
                services.restore_sheet(obj, request=request)
        except ExamError as e:
            if quiet:
                return JsonResponse({"ok": False, "message": str(e)}, status=400)
            _fail(request, e)
            return redirect("exams:sheet", event.pk, obj.pk)
        obj.refresh_from_db()
        if quiet:
            done = obj.decisions.filter(kind="answer", question=question).order_by("-id").first()
            return JsonResponse({
                "ok": True, "question": question,
                "label": services.answer_label(obj.answers[question - 1], event.design.labels),
                "doubts": sum(1 for q in obj.doubts if q <= event.question_count),
                "status": obj.status, "status_label": "Ready" if obj.status == Sheet.Status.OK else obj.get_status_display(),
                "open_items": services.counts(event)["open_items"],
                "next": reverse("exams:next_sheet", args=[event.pk]) + f"?after={obj.pk}",
                "history": {"when": timezone.localtime(done.created_at).strftime("%d/%m %H:%M"),
                            "who": request.user.full_name or "—", "before": done.before, "after": done.after},
            })
        if op in ("answer", "student", "set") and obj.status == Sheet.Status.OK and request.POST.get("then") == "next":
            return redirect(reverse("exams:next_sheet", args=[event.pk]) + f"?after={obj.pk}")
        return redirect("exams:sheet", event.pk, obj.pk)

    lay = services.template_for(event.design)
    letters = services.LETTERS[event.design.labels]
    zoom = 6
    doubts = []
    for q in obj.doubts:
        if q > event.question_count:
            continue
        opts = lay["answers"][q - 1]
        y = opts[0][1]
        doubts.append({"q": q, **_crop((lay["numbers"][q - 1][0] - 9, y - 4.2, opts[-1][0] + 4.5, y + 4.2), zoom, "row")})
    answers = [{"q": i + 1, "label": services.answer_label(a, event.design.labels), "doubt": (i + 1) in obj.doubts,
                "value": a} for i, a in enumerate(obj.answers[:event.question_count])]
    editable = (event.is_open or (can_manage and not event.is_final)) and event.has_ended
    sets_ctx = None
    if event.has_sets:
        hint = None  # which set the answers themselves point to, when they point clearly to one
        marking = services._marking(event)
        if marking and obj.status != Sheet.Status.VOID:
            best = services.sets.clear_set(obj.answers[:event.question_count], marking[0], marking[1], event.set_count)
            hint = services.set_letter(event, best) if best is not None else None
        sets_ctx = {
            "letters": services.set_letters(event), "read": services.set_read_label(obj, event),
            "name": services.set_letter(event, obj.set_index) if obj.set_index is not None else "",
            "issue": obj.set_issue, "why": services.SET_ISSUES.get(obj.set_issue, ""), "hint": hint,
            "checked": marking is not None,
            "crop": _crop(lay["set_box"], 6, "set") if lay["set"] else None,
        }
    return render(request, "exams/sheet.html", _ctx(
        request, event, "sheets", sheet=obj, doubts=doubts, answers=answers, letters=letters, sets=sets_ctx,
        name_crop=_crop(lay["name_box"], 3.2, "name"), id_crop=_crop(lay["id_box"], 4.2, "id"),
        candidates=event.candidates.all() if editable else [], editable=editable,
        scans=obj.scans.select_related("uploaded_by"), decisions=obj.decisions.select_related("actor"),
        other=Sheet.objects.filter(event=event, id_read=obj.id_read).exclude(pk=obj.pk).exclude(id_read="").select_related("candidate")))


@work
def sheet_image(request, pk, sid):
    event = services.get_event(request.user, pk)
    obj = get_object_or_404(Sheet, pk=sid, event=event)
    resp = FileResponse(open(services.image_path(obj.image), "rb"), content_type="image/jpeg")
    resp["Cache-Control"] = "private, max-age=3600"
    return resp


# --------------------------------------------------------------------------- #
# Submit, results
# --------------------------------------------------------------------------- #
@work
def submit(request, pk):
    event = services.get_event(request.user, pk)
    c = services.counts(event)
    if request.method == "POST":
        raw = request.POST.get("sheets_collected", "").strip()
        note = request.POST.get("note", "")
        try:
            n = services.submit(event, request=request, sheets_collected=int(raw) if raw.isdigit() else None, note=note)
            messages.success(request, f"Submitted. {n} sheet(s) marked.")
            return redirect("exams:results", event.pk)
        except ExamError as e:
            _fail(request, e)
            return redirect("exams:submit", event.pk)
    return render(request, "exams/submit.html", _ctx(
        request, event, "submit", problems=services.submit_problems(event, None, "x") if event.is_open else []))


@work
def results(request, pk):
    event = services.get_event(request.user, pk)
    if not services.can_see_results(request.user, event):
        raise PermissionDenied("Results show after the lead examiner submits the exam.")
    can_manage = services.can_manage(request.user)
    if request.method == "POST":
        if not can_manage:
            raise PermissionDenied("Missing permission: exams.manage")
        op = request.POST.get("op")
        try:
            if op == "final":
                services.finalise(event, request=request)
                messages.success(request, "The results are final.")
            elif op == "reopen":
                services.reopen(event, request=request, reason=request.POST.get("reason", ""))
                messages.success(request, "Reopened. Examiners can scan and review again.")
            elif op == "recalculate":
                if event.is_final:
                    raise ExamError("The results are final.")
                n = services.compute_results(event)
                messages.success(request, f"Worked out again: {n} sheet(s) marked.")
        except ExamError as e:
            _fail(request, e)
        return redirect("exams:results", event.pk)
    if event.is_open:  # a Super Admin's preview: work it out fresh, nothing is published
        try:
            services.compute_results(event)
        except ExamError as e:
            _fail(request, e)
    rows = list(event.results.select_related("candidate", "sheet"))
    for r in rows:
        r.marks = services.no_decimal_zero(r.score)
        r.wrong_total = r.wrong + r.multi
        r.set_name = services.set_letter(event, r.set_index) if r.set_index is not None else ""
    marked = {r.candidate_id for r in rows}
    return render(request, "exams/results.html", _ctx(
        request, event, "results", rows=rows, unmarked=event.candidates.exclude(pk__in=marked),
        paper=services.current_paper(event), full_marks=services.no_decimal_zero(event.marks_correct * event.question_count)))


@work
def results_download(request, pk, kind):
    event = services.get_event(request.user, pk)
    if not services.can_see_results(request.user, event) or event.is_open:
        raise PermissionDenied("Results can be downloaded after the exam is submitted.")
    contacts = request.GET.get("contacts") == "1" and request.user.has_perm_code("students.export")
    headings, rows = services.result_rows(event, contacts=contacts)
    audit.record("exam.results.exported", request=request, entity=event,
                 meta={"format": kind, "rows": len(rows), "contacts": contacts, "status": event.status})
    stamp = "final" if event.is_final else "provisional"
    if kind == "xlsx":
        body = xlsx.write_table(headings, rows, "Results")
        return _download(body, f"{_slug(event)}-results-{stamp}.xlsx",
                         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headings)
    for row in rows:  # a leading = + - @ would be run as a formula by spreadsheet programs
        writer.writerow([("'" + v) if isinstance(v, str) and v and v[0] in "=+-@" else v for v in row])
    return _download("﻿" + buf.getvalue(), f"{_slug(event)}-results-{stamp}.csv", "text/csv; charset=utf-8")


# --------------------------------------------------------------------------- #
# Answer sheet designs
# --------------------------------------------------------------------------- #
@manage
def designs(request):
    services.default_design(request.user)
    return render(request, "exams/designs.html", {"rows": SheetDesign.objects.all()})


@manage
def design_edit(request, pk=None):
    design = get_object_or_404(SheetDesign, pk=pk) if pk else None
    if request.method == "POST" and request.POST.get("op") in ("lock", "copy") and design:
        if request.POST["op"] == "lock":
            services.lock_design(design, request=request)
            messages.success(request, "Locked. This version can be printed and will not change.")
            return redirect("exams:design", design.pk)
        copy = SheetDesign.objects.create(
            name=f"{design.name} (copy)"[:80], form_code=services.next_form_code(), title=design.title,
            subtitle=design.subtitle, question_count=design.question_count, set_count=design.set_count,
            labels=design.labels, ink=design.ink,
            instructions=design.instructions, footer=design.footer, show_logo=design.show_logo, created_by=request.user)
        audit.record("exam.design.created", request=request, entity=copy, meta={"copied_from": design.pk})
        messages.success(request, "Copied as a new version. Change it, then print it.")
        return redirect("exams:design", copy.pk)
    before = audit.snapshot(design) if design else None  # before the form puts the new values on it
    form = DesignForm(request.POST or None, instance=design)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not design:
            obj.form_code = services.next_form_code()
            obj.created_by = request.user
        obj.save()
        if obj.is_default:
            SheetDesign.objects.exclude(pk=obj.pk).filter(is_default=True).update(is_default=False)
        audit.record("exam.design.updated" if design else "exam.design.created", request=request, entity=obj,
                     before=before, after=audit.snapshot(obj))
        messages.success(request, "Saved.")
        return redirect("exams:design", obj.pk)
    return render(request, "exams/design_form.html", {"form": form, "design": design,
                                                      "events": design.events.all() if design else []})


@manage
def design_file(request, pk, kind):
    design = get_object_or_404(SheetDesign, pk=pk)
    try:
        if kind == "png":
            resp = HttpResponse(services.sheet_png(design), content_type="image/png")
            resp["Cache-Control"] = "no-store"
            return resp
        pdf = services.sheet_pdf(design)
    except omr_render.RenderError as e:
        if kind == "png":
            return HttpResponse(str(e), status=503, content_type="text/plain; charset=utf-8")
        _fail(request, e)
        return redirect("exams:design", design.pk)
    audit.record("exam.design.downloaded", request=request, entity=design)
    return _download(pdf, f"wikischolar-answer-sheet-v{design.form_code}.pdf", "application/pdf")


@manage
def design_test(request, pk):
    """Try a photo of a printed sheet: shows what the reader sees. Nothing is saved."""
    design = get_object_or_404(SheetDesign, pk=pk)
    result = None
    if request.method == "POST" and request.FILES.get("photo"):
        folder = settings.EXAMS["SCANS_DIR"] / "tmp"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{uuid.uuid4().hex}.upload"
        path.write_bytes(request.FILES["photo"].read())
        try:
            res = services.run_reader(path, services.template_for(design))
        finally:
            path.unlink(missing_ok=True)
        if res.get("ok"):
            letters = services.LETTERS[design.labels]
            show = {"B": "–", "M": "several", "F": "unsure"}
            set_seen = res.get("set")
            result = {"ok": True, "id": res["id"], "quality": res.get("quality", {}), "started": timezone.now(),
                      "has_set": design.set_count > 1,
                      "set": show.get(set_seen, letters[set_seen] if isinstance(set_seen, int) else "?"),
                      "set_flag": not isinstance(set_seen, int),
                      "answers": [{"q": i + 1, "label": show.get(a, letters[a] if isinstance(a, int) else "?"),
                                   "flag": a in ("F", "M")} for i, a in enumerate(res["answers"])],
                      "marked": sum(1 for a in res["answers"] if a != "B"),
                      "unsure": sum(1 for a in res["answers"] if a == "F") + res["id"].count("?")}
        else:
            reason = res.get("reason", "error")
            result = {"ok": False, "message": services.REJECT_MESSAGES.get(reason, services.REJECT_MESSAGES["error"])}
    return render(request, "exams/design_test.html", {"design": design, "result": result,
                                                      "reader_ok": services.reader_available()})


@work
def scan_stats(request, pk):
    """Small JSON for the scan page's counters (also used after a phone comes back from sleep)."""
    event = services.get_event(request.user, pk)
    c = services.counts(event)
    by = Scan.objects.filter(event=event, uploaded_by=request.user).exclude(status=Scan.Status.REJECTED).count()
    return JsonResponse({"sheets": c["sheets"], "open_items": c["open_items"], "candidates": c["candidates"], "mine": by})


# --------------------------------------------------------------------------- #
# Messages to the exam's students (the site's normal email / SMS batches)
# --------------------------------------------------------------------------- #
@manage
@require_perm("messages.send")
def message(request, pk):
    """Write one email or SMS to a group of this exam's students. Sending, the named batch, delivery
    status, "send remaining" and "resend failed" are the Messages module's: this page only chooses
    the recipients and hands over."""
    event = services.get_event(request.user, pk)
    source = request.POST if request.method == "POST" else request.GET
    group, top = services.clean_message_group(source.get("group"), source.get("top"))
    channel = source.get("channel") or Channel.EMAIL
    if channel not in Channel.values:
        channel = Channel.EMAIL
    if request.method == "POST":
        opted = request.POST.get("opted_in_only") == "on"
    else:  # exam notices are about an activity the student signed up for, so the box starts unticked
        opted = request.GET.get("opted_in_only") == "1"
    base = services.message_recipients(event, group, top)
    recipients = base.filter(updates_opt_in=True) if (channel == Channel.EMAIL and opted) else base
    count = recipients.count()
    form = ComposeForm(request.POST or None, initial={"channel": channel, "opted_in_only": opted})
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        if d["confirm_count"] != count:
            messages.error(request, f"The number of recipients changed to {count}. Check and send again.")
        elif count == 0:
            messages.error(request, "Nobody is in this group.")
        else:
            batch = notify.create_batch(
                channel=d["channel"], students=recipients, name=d["name"],
                body=services.fill_exam_words(event, d["body"]),
                subject=services.fill_exam_words(event, d.get("subject", "")),
                filter_snapshot=services.message_snapshot(event, group, top),
                opted_in_only=d["channel"] == Channel.EMAIL and d["opted_in_only"], request=request)
            audit.record("exam.message.created", request=request, entity=event,
                         meta={"batch": batch.batch_code, "channel": d["channel"], "recipients": count,
                               "group": services.message_group_label(group, top)})
            url = reverse("dashboard:batch", kwargs={"code": batch.batch_code})
            if count <= settings.WIKISCHOLAR["INLINE_DISPATCH_MAX"]:
                remaining = notify.dispatch_batch(batch, time_limit=settings.WIKISCHOLAR["INLINE_DISPATCH_SECONDS"])
                stats = notify.batch_stats(batch)
                text = f"“{batch.label}” ({batch.batch_code}): {stats['sent'] + stats['delivered']} sent"
                if stats["not_delivered"]:
                    text += f", {stats['not_delivered']} failed (see the list below)"
                if remaining:
                    text += f", {remaining} still to send (sending continues on this page)"
                (messages.warning if stats["not_delivered"] else messages.success)(request, text + ".")
                return redirect(url + ("?continue=1" if remaining else ""))
            messages.success(request, f"“{batch.label}” ({batch.batch_code}) queued for {count} recipients. "
                                      "The send_queued job delivers it; you can also send it from this page.")
            return redirect(url)
    return render(request, "exams/message.html", _ctx(
        request, event, "message", form=form, count=count, total_in_group=base.count(), channel=channel,
        opted=opted, group=group, top=top or 10, groups=services.MESSAGE_GROUPS,
        group_label=services.message_group_label(group, top), has_results=event.results.exists(),
        words=services.MESSAGE_WORDS, sent=notify.batches_from("exam", event.pk)))
