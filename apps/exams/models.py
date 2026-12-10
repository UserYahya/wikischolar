"""Exams: offline (paper) rounds marked from phone photos of answer sheets.

Tables are prefixed `exam_`. Students are only read from the registration module (a protected link
plus a copy of the basic details taken when the candidate is added), never changed.
"""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel

BLANK, MULTI = -1, -2  # stored answers: 0..3 = option, -1 = no mark, -2 = more than one mark


class SheetDesign(TimeStampedModel):
    """One version of the printed answer sheet. The number in `form_code` is printed on the sheet as
    machine-readable cells, so a photo of a different version is refused."""

    class Ink(models.TextChoices):
        ROSE = "rose", "Rose (classic OMR)"
        MARIGOLD = "marigold", "Marigold (website colour)"
        GREY = "grey", "Grey (black-and-white printer)"

    class Labels(models.TextChoices):
        BN = "bn", "ক খ গ ঘ, Bangla numerals"
        EN = "en", "A B C D, English numerals"

    name = models.CharField(max_length=80)
    form_code = models.PositiveSmallIntegerField(unique=True)
    title = models.CharField(max_length=60, default="উইকিস্কলার ২০২৭")
    subtitle = models.CharField(max_length=80, blank=True, default="উত্তরপত্র · আঞ্চলিক ও জাতীয় পর্ব")
    question_count = models.PositiveSmallIntegerField(default=60)
    set_count = models.PositiveSmallIntegerField(
        default=1, help_text="How many set bubbles are printed (1 = no set code on the sheet).")
    labels = models.CharField(max_length=4, choices=Labels.choices, default=Labels.BN)
    ink = models.CharField(max_length=10, choices=Ink.choices, default=Ink.ROSE)
    instructions = models.TextField(blank=True, help_text="One instruction per line, at most five. Empty = the standard four.")
    footer = models.CharField(max_length=120, blank=True)
    show_logo = models.BooleanField(default=True)
    is_default = models.BooleanField(default=False)
    locked_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        db_table = "exam_sheet_designs"
        ordering = ["-is_default", "-id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(set_count__gte=1, set_count__lte=4), name="exam_design_set_count"),
        ]

    def __str__(self):
        sets = f", set code for {self.set_count} sets" if self.set_count > 1 else ""
        return f"{self.name} (v{self.form_code}, {self.question_count} questions{sets})"

    @property
    def is_locked(self):
        return self.locked_at is not None


class ExamEvent(TimeStampedModel):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        SUBMITTED = "submitted", "Submitted by examiner"
        FINAL = "final", "Final"

    name = models.CharField(max_length=120)
    region = models.ForeignKey("reference.Region", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    venue = models.CharField(max_length=160, blank=True)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(help_text="Answers stay hidden and scanning stays closed until this time.")
    design = models.ForeignKey(SheetDesign, on_delete=models.PROTECT, related_name="events")
    question_count = models.PositiveSmallIntegerField()
    set_count = models.PositiveSmallIntegerField(
        default=1, help_text="Sets of the question paper: the same questions in a different order (1 = no sets).")
    marks_correct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("1"))
    marks_wrong = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"),
                                      help_text="Marks taken away for a wrong answer (0 = no negative marking).")
    paper_instructions = models.TextField(blank=True, help_text="Printed at the top of the question paper, one per line.")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    sheets_collected = models.PositiveIntegerField(null=True, blank=True)
    submit_note = models.TextField(blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    finalised_at = models.DateTimeField(null=True, blank=True)
    finalised_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    is_archived = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        db_table = "exam_events"
        ordering = ["-starts_at", "-id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(ends_at__gt=models.F("starts_at")), name="exam_event_ends_after_start"),
            models.CheckConstraint(condition=models.Q(set_count__gte=1, set_count__lte=4), name="exam_event_set_count"),
        ]

    def __str__(self):
        return self.name

    @property
    def has_sets(self):
        return self.set_count > 1

    @property
    def has_ended(self):
        """True once the exam time is over by the server's clock: only then are answers shown and sheets scanned."""
        return timezone.now() >= self.ends_at

    @property
    def is_open(self):
        return self.status == self.Status.OPEN

    @property
    def is_final(self):
        return self.status == self.Status.FINAL


class ExamStaff(TimeStampedModel):
    """An examiner assigned to one event. Examiners see only the events they are assigned to."""
    event = models.ForeignKey(ExamEvent, on_delete=models.CASCADE, related_name="staff")
    admin = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="exam_assignments")
    is_lead = models.BooleanField(default=False, help_text="The lead examiner submits the event's results.")
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        db_table = "exam_staff"
        constraints = [models.UniqueConstraint(fields=["event", "admin"], name="exam_staff_once")]


class Candidate(TimeStampedModel):
    """A student invited to one event, with a copy of the basic registration details."""
    event = models.ForeignKey(ExamEvent, on_delete=models.CASCADE, related_name="candidates")
    student = models.ForeignKey("registration.Student", on_delete=models.PROTECT, related_name="+")
    wikischolar_id = models.CharField(max_length=20)
    id_number = models.PositiveIntegerField(help_text="The digits after the last dash of the WikiScholar ID.")
    name = models.CharField(max_length=150)
    current_class = models.CharField(max_length=12, blank=True)
    section = models.CharField(max_length=40, blank=True)
    class_roll = models.CharField(max_length=40, blank=True)
    sid = models.CharField(max_length=60, blank=True)
    school_name = models.CharField(max_length=255, blank=True)
    district_name = models.CharField(max_length=80, blank=True)
    region_name = models.CharField(max_length=80, blank=True)
    is_present = models.BooleanField(null=True, blank=True, help_text="Marked at the door of the exam hall. Empty = not marked.")
    guardian_present = models.BooleanField(default=False, help_text="A guardian came with the student (only for a student marked present).")
    marked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                                  help_text="Who marked the attendance as it now stands.")
    marked_at = models.DateTimeField(null=True, blank=True, help_text="When the attendance as it now stands was marked.")

    class Meta:
        db_table = "exam_candidates"
        ordering = ["wikischolar_id"]
        constraints = [
            # "is_present IS NOT NULL" is spelt out: for a student not marked yet the check would otherwise be unknown, and pass
            models.CheckConstraint(condition=models.Q(guardian_present=False) | models.Q(is_present=True, is_present__isnull=False),
                                   name="exam_candidate_guardian_with_student"),
            models.UniqueConstraint(fields=["event", "student"], name="exam_candidate_once"),
            models.UniqueConstraint(fields=["event", "id_number"], name="exam_candidate_number_once"),
        ]

    def __str__(self):
        return f"{self.wikischolar_id} {self.name}"


class Paper(TimeStampedModel):
    """One upload of the questions and the answer key. Both are stored encrypted, in separate
    fields, so printing the question paper never needs the key. Rows are never changed: a
    correction is a new version. `orders` is the question order of each of the four possible sets
    (see `sets.py`); a new version of the same exam carries the earlier version's orders."""
    event = models.ForeignKey(ExamEvent, on_delete=models.PROTECT, related_name="papers")
    version = models.PositiveSmallIntegerField()
    question_count = models.PositiveSmallIntegerField()
    questions_enc = models.TextField()
    key_enc = models.TextField()
    fingerprint = models.CharField(max_length=64, help_text="SHA-256 of the questions and key: proves what was uploaded.")
    orders = models.JSONField(default=list, blank=True,
                              help_text="Four lists: for each set, the uploaded question printed at each place.")
    note = models.CharField(max_length=255, blank=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        db_table = "exam_papers"
        ordering = ["-version"]
        constraints = [models.UniqueConstraint(fields=["event", "version"], name="exam_paper_version_once")]


class Scan(TimeStampedModel):
    """One photo sent from a phone and what the reader made of it."""

    class Status(models.TextChoices):
        ACCEPTED = "accepted", "Accepted"
        REPEAT = "repeat", "Same sheet again (matches)"
        CONFLICT = "conflict", "Same ID, different answers"
        REJECTED = "rejected", "Could not be read"
        DISCARDED = "discarded", "Discarded"

    event = models.ForeignKey(ExamEvent, on_delete=models.PROTECT, related_name="scans")
    sheet = models.ForeignKey("Sheet", null=True, blank=True, on_delete=models.PROTECT, related_name="scans")
    status = models.CharField(max_length=10, choices=Status.choices)
    reason = models.CharField(max_length=40, blank=True)
    image = models.CharField(max_length=200, blank=True, help_text="Straightened sheet image, relative to the private scans folder.")
    sha256 = models.CharField(max_length=64, blank=True, help_text="SHA-256 of the photo exactly as it was uploaded.")
    reading = models.JSONField(default=dict, blank=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        db_table = "exam_scans"
        ordering = ["-id"]
        indexes = [models.Index(fields=["event", "sha256"], name="exam_scan_sha_idx")]


class Sheet(TimeStampedModel):
    """One student's answer sheet as it will be marked."""

    class Status(models.TextChoices):
        OK = "ok", "Ready"
        NEEDS_ID = "needs_id", "ID needs a person"
        NEEDS_SET = "needs_set", "Set needs a person"
        NEEDS_REVIEW = "needs_review", "Marks need a person"
        VOID = "void", "Set aside"

    event = models.ForeignKey(ExamEvent, on_delete=models.PROTECT, related_name="sheets")
    candidate = models.ForeignKey(Candidate, null=True, blank=True, on_delete=models.PROTECT, related_name="sheets")
    status = models.CharField(max_length=12, choices=Status.choices)
    id_read = models.CharField(max_length=12, blank=True, help_text="ID digits as the reader saw them; ? = not sure.")
    id_manual = models.BooleanField(default=False, help_text="A person chose or changed the student for this sheet.")
    answers = models.JSONField(default=list, help_text="Per question: 0..3, -1 blank, -2 several marks, null = not decided yet.")
    doubts = models.JSONField(default=list, help_text="Question numbers a person still has to decide.")
    set_read = models.CharField(max_length=1, blank=True,
                                help_text="Set bubbles as the reader saw them: 0-3, B none, M several, F not sure; empty = no set bubbles.")
    set_index = models.SmallIntegerField(null=True, blank=True,
                                         help_text="The set this sheet is marked as (0 = first set); empty until it is known.")
    set_manual = models.BooleanField(default=False, help_text="A person chose or changed the set of this sheet.")
    set_issue = models.CharField(max_length=10, blank=True,
                                 help_text="Why a person must choose the set: blank, several, unclear, unused, misfit.")
    image = models.CharField(max_length=200, blank=True)
    second_scan_ok = models.BooleanField(default=False)
    void_reason = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        db_table = "exam_sheets"
        ordering = ["id"]
        constraints = [
            # one live sheet per candidate: a second sheet with the same ID is a conflict a person resolves
            models.UniqueConstraint(fields=["event", "candidate"], condition=~models.Q(status="void"),
                                    name="exam_sheet_one_per_candidate"),
        ]


class Decision(models.Model):
    """Everything a person decided about a sheet. Append-only (database trigger)."""

    class Kind(models.TextChoices):
        ANSWER = "answer", "Answer decided"
        ID = "id", "Student chosen"
        SET = "set", "Set chosen"
        VOID = "void", "Sheet set aside"
        RESTORE = "restore", "Sheet restored"

    event = models.ForeignKey(ExamEvent, on_delete=models.PROTECT, related_name="decisions")
    sheet = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="decisions")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    question = models.PositiveSmallIntegerField(null=True, blank=True)
    before = models.CharField(max_length=40, blank=True)
    after = models.CharField(max_length=40, blank=True)
    reason = models.CharField(max_length=255, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "exam_decisions"
        ordering = ["id"]


class Result(TimeStampedModel):
    """A candidate's marks. Rewritten whenever results are worked out again; frozen once the event is final."""
    event = models.ForeignKey(ExamEvent, on_delete=models.CASCADE, related_name="results")
    candidate = models.ForeignKey(Candidate, on_delete=models.CASCADE, related_name="results")
    sheet = models.ForeignKey(Sheet, on_delete=models.PROTECT, related_name="+")
    paper_version = models.PositiveSmallIntegerField()
    set_index = models.SmallIntegerField(null=True, blank=True, help_text="The set the sheet was marked as; empty = the exam has no sets.")
    correct = models.PositiveSmallIntegerField()
    wrong = models.PositiveSmallIntegerField()
    blank = models.PositiveSmallIntegerField()
    multi = models.PositiveSmallIntegerField()
    score = models.DecimalField(max_digits=7, decimal_places=2)
    rank = models.PositiveIntegerField()
    is_tied = models.BooleanField(default=False)
    flags = models.CharField(max_length=80, blank=True)

    class Meta:
        db_table = "exam_results"
        ordering = ["rank", "candidate__wikischolar_id"]
        constraints = [models.UniqueConstraint(fields=["event", "candidate"], name="exam_result_once")]
