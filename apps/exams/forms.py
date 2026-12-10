from django import forms

from apps.core.models import Admin, Role

from .models import ExamEvent, SheetDesign
from .omr import spec

DT = "%Y-%m-%dT%H:%M"
EXAM_SETS = [(1, "1 (one question paper, no sets)"), (2, "2 sets"), (3, "3 sets"), (4, "4 sets")]
SHEET_SETS = [(1, "No set code"), (2, "Set code with 2 bubbles"), (3, "Set code with 3 bubbles"),
              (4, "Set code with 4 bubbles")]
AUTO_SHEET = "Make a fitting answer sheet for me"


class DateTimeLocal(forms.DateTimeInput):
    input_type = "datetime-local"

    def __init__(self, **kwargs):
        super().__init__(format=DT, **kwargs)


class EventForm(forms.ModelForm):
    starts_at = forms.DateTimeField(label="Exam starts", widget=DateTimeLocal(), input_formats=[DT, "%Y-%m-%d %H:%M"])
    ends_at = forms.DateTimeField(label="Exam ends", widget=DateTimeLocal(), input_formats=[DT, "%Y-%m-%d %H:%M"],
                                  help_text="Bangladesh time. The answer key stays hidden and scanning stays closed until this time.")

    set_count = forms.TypedChoiceField(
        label="Number of sets", choices=EXAM_SETS, coerce=int, initial=1,
        help_text="Every set has the same questions in a different order, and its own question paper. "
                  "The student fills the set of their paper on the answer sheet.")

    class Meta:
        model = ExamEvent
        fields = ["name", "region", "venue", "starts_at", "ends_at", "question_count", "set_count", "design",
                  "marks_correct", "marks_wrong", "paper_instructions"]
        labels = {"design": "Answer sheet", "question_count": "Number of questions",
                  "marks_correct": "Marks for a correct answer", "marks_wrong": "Marks taken away for a wrong answer",
                  "paper_instructions": "Instructions printed on the question paper"}
        widgets = {"paper_instructions": forms.Textarea(attrs={"rows": 4})}
        help_texts = {"question_count": f"{spec.MIN_QUESTIONS} to {spec.MAX_QUESTIONS}.",
                      "design": f"“{AUTO_SHEET}” gives this exam a sheet for exactly this number of questions and "
                                "sets. Or choose a sheet you have already designed or printed.",
                      "marks_wrong": "0 = no negative marking. Two marks on one question always count as wrong.",
                      "paper_instructions": "One per line, in the language of the paper. Optional."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["region"].required = False
        self.fields["region"].empty_label = "All regions (national)"
        self.fields["design"].required = False
        self.fields["design"].empty_label = AUTO_SHEET
        self.has_sheets = bool(self.instance.pk and self.instance.sheets.exists())
        self.has_paper = bool(self.instance.pk and self.instance.papers.exists())
        if self.has_sheets:  # the layout being read must not change under scanned sheets
            for name in ("design", "question_count"):
                self.fields[name].disabled = True
            if self.instance.set_count == 1:  # sheets are being marked without sets: sets cannot appear now
                self.fields["set_count"].disabled = True
            else:
                self.fields["set_count"].choices = EXAM_SETS[1:]
            self.fields["set_count"].help_text = ("Sheets have been scanned: the exam can no longer change between "
                                                  "having sets and having none.")
        elif self.has_paper:
            self.fields["question_count"].disabled = True
            self.fields["question_count"].help_text = "Fixed by the uploaded question paper."

    def clean(self):
        data = super().clean()
        start, end, design, count = (data.get(k) for k in ("starts_at", "ends_at", "design", "question_count"))
        wanted = data.get("set_count") or 1
        if start and end and end <= start:
            self.add_error("ends_at", "The exam must end after it starts.")
        if count is not None and not spec.MIN_QUESTIONS <= count <= spec.MAX_QUESTIONS:
            self.add_error("question_count", f"Between {spec.MIN_QUESTIONS} and {spec.MAX_QUESTIONS} questions.")
        elif design and count and count > design.question_count:
            self.add_error("question_count", f"The answer sheet chosen below has room for {design.question_count} "
                                             f"questions. Choose another sheet, or “{AUTO_SHEET}”.")
        if design and wanted > 1 and design.set_count < wanted:
            has = (f"has set bubbles for {design.set_count} sets only" if design.set_count > 1
                   else "has no set code bubbles")
            self.add_error("design", f"This answer sheet {has}, and the exam has {wanted} sets. Choose a sheet with "
                                     f"a set code for {wanted} sets, or “{AUTO_SHEET}”.")
        for name in ("marks_correct", "marks_wrong"):
            if data.get(name) is not None and data[name] < 0:
                self.add_error(name, "This cannot be negative.")
        if data.get("marks_correct") is not None and data["marks_correct"] <= 0:
            self.add_error("marks_correct", "A correct answer must be worth something.")
        return data


class DesignForm(forms.ModelForm):
    set_count = forms.TypedChoiceField(
        label="Set code", choices=SHEET_SETS, coerce=int, initial=1,
        help_text="For exams whose question paper has sets (the same questions in a different order). The student "
                  "writes the set of their paper in a box and fills its bubble. Print as many bubbles as the exam has sets.")

    class Meta:
        model = SheetDesign
        fields = ["name", "title", "subtitle", "question_count", "set_count", "labels", "ink", "instructions", "footer",
                  "show_logo", "is_default"]
        labels = {"name": "Name (for staff)", "title": "Title printed on the sheet", "subtitle": "Line under the title",
                  "question_count": "Number of questions", "labels": "Option letters", "ink": "Colour of the bubbles",
                  "footer": "Small line at the bottom", "show_logo": "Print the WikiScholar logo",
                  "is_default": "Use for new exams"}
        widgets = {"instructions": forms.Textarea(attrs={"rows": 5})}
        help_texts = {"question_count": f"{spec.MIN_QUESTIONS} to {spec.MAX_QUESTIONS}. Up to 60 prints 20 rows per column; more prints 25.",
                      "ink": "Rose and marigold need a colour printer. Marks are read from black or blue ball pen on any of them.",
                      "instructions": "One instruction per line, at most five. Empty = the standard ones (with a line "
                                      "about the set code when the sheet has one).",
                      "footer": "Empty = the version, question count and a no-photocopy note."}

    LOCKED = ("title", "subtitle", "question_count", "set_count", "labels", "ink", "instructions", "footer", "show_logo")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and self.instance.is_locked:
            for name in self.LOCKED:
                self.fields[name].disabled = True

    def clean_question_count(self):
        n = self.cleaned_data["question_count"]
        if not spec.MIN_QUESTIONS <= n <= spec.MAX_QUESTIONS:
            raise forms.ValidationError(f"Between {spec.MIN_QUESTIONS} and {spec.MAX_QUESTIONS}.")
        return n

    def clean(self):
        """A sheet that an exam already uses must keep room for that exam's questions and sets."""
        data = super().clean()
        if self.instance.pk:
            for event in self.instance.events.all():
                if data.get("question_count") is not None and data["question_count"] < event.question_count:
                    self.add_error("question_count", f"“{event.name}” uses this sheet with {event.question_count} questions.")
                if data.get("set_count") is not None and event.set_count > 1 and data["set_count"] < event.set_count:
                    self.add_error("set_count", f"“{event.name}” uses this sheet with {event.set_count} sets.")
        return data

    def clean_instructions(self):
        text = self.cleaned_data["instructions"]
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if len(lines) > 5:
            raise forms.ValidationError("At most five lines fit in the box.")
        if any(len(ln) > 95 for ln in lines):
            raise forms.ValidationError("Keep each line under 95 characters so it fits on one line.")
        return text


class StaffForm(forms.Form):
    admin = forms.ModelChoiceField(label="Person", queryset=Admin.objects.none())
    is_lead = forms.BooleanField(label="Lead examiner (submits the results)", required=False)

    def __init__(self, *args, event, **kwargs):
        super().__init__(*args, **kwargs)
        taken = event.staff.values_list("admin_id", flat=True)
        self.fields["admin"].queryset = (Admin.objects.filter(is_active=True, role__in=[Role.EXAMINER, Role.SUPER_ADMIN])
                                         .exclude(pk__in=taken).order_by("full_name"))


class PaperForm(forms.Form):
    file = forms.FileField(label="Question file (.xlsx)")
    note = forms.CharField(label="Note", max_length=255, required=False,
                           help_text="Needed when replacing a paper after sheets have been scanned.")
