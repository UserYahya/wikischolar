"""
Registration module: students, email verifications, edit history.
students.wikischolar_id is the cross-module identity for all future modules.
"""
import uuid

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.core.models import AliveManager, SoftDeleteModel

from .choices import CLASS_CHOICES, CLASS_VALUES, FilledBy, Gender, GuardianRelation, HeardFrom

PHONE_REGEX = r"^01[3-9][0-9]{8}$"


class StudentManager(AliveManager):
    """Default manager: hides archived students and test registrations (made in the form's test mode),
    so lists, statistics, exports, messages and the "already registered" check never see a test."""

    def get_queryset(self):
        return super().get_queryset().filter(is_test=False)


class Student(SoftDeleteModel):
    class SchoolResolution(models.TextChoices):
        SELECTED = "selected", "Picked from suggestions"
        EXACT = "exact", "Exact name match"
        ALIAS = "alias", "Matched a known alias"
        AUTO = "auto", "Auto-matched (high similarity)"
        CREATED = "created", "New school added (pending)"
        ADMIN = "admin", "Set by admin"

    wikischolar_id = models.CharField(max_length=20, unique=True, editable=False)

    # Step 1 — who fills in the form, student & guardian
    filled_by = models.CharField(max_length=10, choices=FilledBy.choices, default=FilledBy.STUDENT)
    guardian_declared_at = models.DateTimeField(null=True, blank=True)  # when the guardian ticked the declaration
    student_name = models.CharField(max_length=150)
    gender = models.CharField(max_length=12, choices=Gender.choices)
    guardian_name = models.CharField(max_length=150)
    guardian_relation = models.CharField(max_length=10, choices=GuardianRelation.choices)
    guardian_relation_other = models.CharField(max_length=60, blank=True)  # only when relation is "other"

    # Step 2 — academic (region is derived from district at read time)
    district = models.ForeignKey("reference.District", on_delete=models.PROTECT, related_name="students")
    thana = models.ForeignKey("reference.Thana", on_delete=models.PROTECT, related_name="students")
    school = models.ForeignKey("reference.School", on_delete=models.PROTECT, related_name="students")
    school_name_as_entered = models.CharField(max_length=255)
    school_resolution = models.CharField(max_length=10, choices=SchoolResolution.choices)
    current_class = models.CharField(max_length=2, choices=CLASS_CHOICES, db_index=True)
    class_roll = models.CharField(max_length=20, blank=True)  # digits only (checked by the form)
    student_id_sid = models.CharField(max_length=40, blank=True)
    section = models.CharField(max_length=20, blank=True)  # optional: only classes that have sections

    # Step 3 — contact
    phone = models.CharField(max_length=11, db_index=True)
    email = models.EmailField(db_index=True)
    email_verified_at = models.DateTimeField()

    # Step 4 — consent
    policy_consent_at = models.DateTimeField()
    policy_version = models.CharField(max_length=20)
    updates_opt_in = models.BooleanField(default=False)
    # Youth Safety Policy 4.5: the guardian allows photos of the child at offline events (optional
    # checkbox). `photo_consent_at` is when it was given (registration or a dashboard edit); blank when not.
    photo_consent = models.BooleanField(default=False)
    photo_consent_at = models.DateTimeField(null=True, blank=True)

    # Survey: how the family heard about WikiScholar (blank for students registered before it was asked)
    heard_from = models.CharField(max_length=20, choices=HeardFrom.choices, blank=True)

    source_ip = models.GenericIPAddressField(null=True, blank=True)

    # Registration window: a test registration (admin test mode, ID TEST-…) is hidden everywhere and can
    # be deleted for good; `invite` is the late-registration link used after the close (if any).
    is_test = models.BooleanField(default=False, db_default=False, db_index=True)
    invite = models.ForeignKey("RegistrationInvite", null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="students")

    objects = StudentManager()

    class Meta:
        db_table = "students"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["district", "thana"], name="student_location_idx"),
            models.Index(fields=["school"], name="student_school_idx"),
            models.Index(fields=["gender"], name="student_gender_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=~Q(class_roll="") | ~Q(student_id_sid=""), name="student_roll_or_sid"),
            models.CheckConstraint(condition=Q(phone__regex=PHONE_REGEX), name="student_phone_bd_format"),
            models.CheckConstraint(condition=Q(current_class__in=CLASS_VALUES), name="student_class_6_to_10"),
            models.CheckConstraint(
                condition=(Q(guardian_relation=GuardianRelation.OTHER) & ~Q(guardian_relation_other=""))
                | (~Q(guardian_relation=GuardianRelation.OTHER) & Q(guardian_relation_other="")),
                name="student_relation_other_text"),
            models.CheckConstraint(
                condition=(Q(filled_by=FilledBy.GUARDIAN) & Q(guardian_declared_at__isnull=False))
                | (Q(filled_by=FilledBy.STUDENT) & Q(guardian_declared_at__isnull=True)),
                name="student_guardian_declaration"),
            models.CheckConstraint(condition=Q(heard_from__in=["", *HeardFrom.values]), name="student_heard_from_valid"),
            models.CheckConstraint(
                condition=(Q(photo_consent=True) & Q(photo_consent_at__isnull=False))
                | (Q(photo_consent=False) & Q(photo_consent_at__isnull=True)),
                name="student_photo_consent"),
        ]

    def __str__(self):
        return f"{self.wikischolar_id} {self.student_name}"

    @property
    def guardian_relation_label(self):
        if self.guardian_relation == GuardianRelation.OTHER and self.guardian_relation_other:
            return self.guardian_relation_other
        return self.get_guardian_relation_display()

    @property
    def region(self):
        from apps.reference.services import region_for_district
        return region_for_district(self.district)


class EmailVerification(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        VERIFIED = "verified", "Verified"
        USED = "used", "Used for a registration"
        SUPERSEDED = "superseded", "Replaced by a newer code"
        LOCKED = "locked", "Too many wrong attempts"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(db_index=True)
    code_hash = models.CharField(max_length=64)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField()
    verified_at = models.DateTimeField(null=True, blank=True)
    used_at = models.DateTimeField(null=True, blank=True)
    student = models.ForeignKey(Student, null=True, blank=True, on_delete=models.PROTECT,
                                related_name="email_verifications")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "email_verifications"
        ordering = ["-created_at"]

    @property
    def is_expired(self):
        return timezone.now() >= self.expires_at


class EditHistory(models.Model):
    """One row per changed field. Append-only (enforced by DB trigger)."""
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="edit_history")
    change_set = models.UUIDField(default=uuid.uuid4, db_index=True)
    field_name = models.CharField(max_length=64)
    old_value = models.JSONField(null=True, blank=True, encoder=DjangoJSONEncoder)
    new_value = models.JSONField(null=True, blank=True, encoder=DjangoJSONEncoder)
    reason = models.CharField(max_length=255, blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    changed_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        db_table = "edit_history"
        ordering = ["-changed_at", "-id"]


class EmailDomainRule(models.Model):
    """A misspelt email domain the registration form catches, managed from the dashboard instead of code.
    `pattern` is an exact domain ("gemail.com") or uses * for "any letters" ("*gmail.com" catches
    "12gmail.com"). Block = the code is not sent until it's fixed; Warn = "did you mean …?", the student
    may keep it (for real providers that are usually a slip, like email.com)."""
    class Action(models.TextChoices):
        BLOCK = "block", "Block (must fix)"
        WARN = "warn", "Warn (did you mean…?)"

    pattern = models.CharField(max_length=100, unique=True)
    action = models.CharField(max_length=5, choices=Action.choices, default=Action.BLOCK)
    correct_to = models.CharField(max_length=100)
    note = models.CharField(max_length=200, blank=True)
    active = models.BooleanField(default=True)
    times_matched = models.PositiveIntegerField(default=0)
    last_matched_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "email_domain_rules"
        ordering = ["pattern"]

    def __str__(self):
        return f"{self.pattern} → {self.correct_to} ({self.action})"


def _forget_domain_rules(**kwargs):
    from .validators import forget_domain_rules
    forget_domain_rules()


models.signals.post_save.connect(_forget_domain_rules, sender=EmailDomainRule)
models.signals.post_delete.connect(_forget_domain_rules, sender=EmailDomainRule)


class RegistrationWindow(models.Model):
    """When the public registration form is open (one row, pk=1, Dashboard -> Registration window).
    No times saved = always open, as before. See services.form_access for how it is enforced."""

    class Override(models.TextChoices):
        AUTO = "auto", "Follow the opening and closing times"
        OPEN = "open", "Open now (ignore the times)"
        CLOSED = "closed", "Closed now (ignore the times)"

    opens_at = models.DateTimeField(null=True, blank=True)
    closes_at = models.DateTimeField(null=True, blank=True)
    override = models.CharField(max_length=6, choices=Override.choices, default=Override.AUTO)
    override_closed_at = models.DateTimeField(null=True, blank=True)  # when "Closed now" was chosen (grace)
    grace_minutes = models.PositiveSmallIntegerField(default=15)
    countdown_days = models.PositiveSmallIntegerField(default=3)
    before_message_html = models.TextField(blank=True)
    after_message_html = models.TextField(blank=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "registration_window"

    CACHE_KEY = "ws:registration_window"

    @classmethod
    def current(cls):
        from django.core.cache import cache
        try:
            row = cache.get(cls.CACHE_KEY)
        except Exception:
            row = None
        if row is None:
            row = cls.objects.filter(pk=1).first() or cls(pk=1)
            try:
                cache.set(cls.CACHE_KEY, row, 30)
            except Exception:
                pass
        return row

    def close_time(self):
        """When the form closed or closes: the manual close if chosen, else `closes_at` (None = never)."""
        if self.override == self.Override.CLOSED:
            return self.override_closed_at or self.closes_at
        return None if self.override == self.Override.OPEN else self.closes_at

    def state(self, now=None):
        """"before", "open" or "after"."""
        now = now or timezone.now()
        if self.override == self.Override.OPEN:
            return "open"
        if self.override == self.Override.CLOSED:
            return "after"
        if self.opens_at and now < self.opens_at:
            return "before"
        if self.closes_at and now >= self.closes_at:
            return "after"
        return "open"

    def audit_view(self):
        def iso(d):
            return timezone.localtime(d).isoformat() if d else None
        return {"opens_at": iso(self.opens_at), "closes_at": iso(self.closes_at), "override": self.override,
                "grace_minutes": self.grace_minutes, "countdown_days": self.countdown_days,
                "before_message_chars": len(self.before_message_html),
                "after_message_chars": len(self.after_message_html)}


def _forget_window(**kwargs):
    from django.core.cache import cache
    try:
        cache.delete(RegistrationWindow.CACHE_KEY)
    except Exception:
        pass


models.signals.post_save.connect(_forget_window, sender=RegistrationWindow)


class RegistrationInvite(models.Model):
    """A late-registration link: opens the real form after the close, for a limited time and number of
    uses (Dashboard -> Registration window -> Invite links)."""
    token = models.CharField(max_length=43, unique=True)
    note = models.CharField(max_length=200)
    max_uses = models.PositiveSmallIntegerField(default=1)
    uses = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "registration_invites"
        ordering = ["-created_at"]

    def __str__(self):
        return self.note

    def usable(self, now=None):
        now = now or timezone.now()
        return not self.revoked_at and self.uses < self.max_uses and now < self.expires_at

    @property
    def status(self):
        if self.revoked_at:
            return "Revoked"
        if self.uses >= self.max_uses:
            return "Used up"
        if timezone.now() >= self.expires_at:
            return "Expired"
        return "Active"
