import re

from django import forms
from django.contrib.auth.password_validation import validate_password

from apps.core.models import Admin, Role
from apps.core.utils import english_text
from apps.notifications import services as notify
from apps.notifications.models import Channel, EmailCooldownSettings, EmailSettings, InboxFullSettings, SmsSettings
from apps.reference.models import Region, School
from apps.registration.forms import StudentCoreFields
from apps.registration.validators import normalize_phone, validate_phone


class StudentEditForm(StudentCoreFields):
    school = forms.ModelChoiceField(queryset=School.objects.filter(merged_into__isnull=True))
    reason = forms.CharField(max_length=255, required=False, label="Reason for change")
    notify_student = forms.BooleanField(required=False, label="Email the student about this change")

    def clean(self):
        data = super().clean()
        # A student may attend a school in another thana of their district (as on the form)
        school, district = data.get("school"), data.get("district")
        if school and district and school.district_id != district.pk:
            self.add_error("school", "This school is not in the selected district.")
        return data


GOVERNMENT_FIELDS = ["eiin", "division", "institute_type", "education_level", "management", "mpo", "institute_for",
                     "geographical_position", "area_status", "post_office", "email"]


class SchoolDetailsForm(forms.ModelForm):
    """A school's government data (EIIN, management, MPO, …), as on the BANBEIS list."""

    class Meta:
        model = School
        fields = GOVERNMENT_FIELDS

    def clean_eiin(self):
        eiin = self.cleaned_data["eiin"].strip()
        if eiin and not (len(eiin) == 6 and eiin.isdigit()):
            raise forms.ValidationError("An EIIN is 6 digits.")
        if eiin and School.all_objects.filter(eiin=eiin).exclude(pk=self.instance.pk).exists():
            other = School.all_objects.filter(eiin=eiin).first()
            raise forms.ValidationError(f"EIIN {eiin} already belongs to {other.name}.")
        return eiin

    def clean_division(self):
        return english_text(self.cleaned_data["division"]) if self.cleaned_data["division"] else ""

    def clean_post_office(self):
        return english_text(self.cleaned_data["post_office"]) if self.cleaned_data["post_office"] else ""


class ComposeForm(forms.Form):
    name = forms.CharField(
        max_length=120, label="Batch name",
        error_messages={"required": "Give this batch a name, so you can find it and see who received it later."},
        widget=forms.TextInput(attrs={"placeholder": "e.g. Exam invite - Dhaka - Oct 2026"}))
    channel = forms.ChoiceField(choices=Channel.choices, widget=forms.RadioSelect)
    subject = forms.CharField(max_length=200, required=False)
    body = forms.CharField(widget=forms.Textarea(attrs={"rows": 8}), max_length=5000)
    opted_in_only = forms.BooleanField(required=False, initial=True)
    confirm_count = forms.IntegerField(widget=forms.HiddenInput)

    def clean_name(self):
        return english_text(self.cleaned_data["name"])  # names are searched later: one script only

    def clean(self):
        data = super().clean()
        if data.get("channel") == Channel.EMAIL and not data.get("subject"):
            self.add_error("subject", "Email needs a subject.")
        return data


class SmsCsvForm(forms.Form):
    """Messages -> Send SMS from a sheet (notifications.csv_batch)."""
    name = forms.CharField(
        max_length=120, label="Batch name",
        error_messages={"required": "Give this batch a name, so you can find it and see who received it later."},
        widget=forms.TextInput(attrs={"placeholder": "e.g. Round 1 SMS - Surma"}))
    file = forms.FileField(required=False, label="CSV file")
    body = forms.CharField(widget=forms.Textarea(attrs={"rows": 5}), max_length=1000, label="Message",
                           error_messages={"required": "Write the message."})
    phone_from_csv = forms.BooleanField(required=False)
    fingerprint = forms.CharField(required=False, widget=forms.HiddenInput)
    confirm_count = forms.IntegerField(required=False, widget=forms.HiddenInput)

    def clean_name(self):
        return english_text(self.cleaned_data["name"])


class AdminCreateForm(forms.Form):
    full_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    role = forms.ChoiceField(choices=Role.choices)
    password = forms.CharField(widget=forms.PasswordInput, help_text="Temporary password, at least 12 characters.")

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if Admin.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An admin with this email already exists.")
        return email

    def clean_password(self):
        validate_password(self.cleaned_data["password"])
        return self.cleaned_data["password"]


class RegionForm(forms.ModelForm):
    class Meta:
        model = Region
        fields = ["name", "name_bn", "code", "sort_order"]

    def clean_name(self):
        return english_text(self.cleaned_data["name"])


# Providers that only need an API key (no username)
API_PROVIDERS = (EmailSettings.Provider.BREVO_API, EmailSettings.Provider.POSTMARK)


class EmailSettingsForm(forms.ModelForm):
    password = forms.CharField(
        widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}), required=False,
        label="Password / SMTP key / API key", help_text="Stored encrypted. Leave blank to keep the saved one.")

    class Meta:
        model = EmailSettings
        fields = ["provider", "username", "from_email", "from_name", "reply_to", "host", "port", "security",
                  "postmark_stream", "is_active"]
        labels = {"username": "Username / SMTP login", "from_email": "From address", "from_name": "From name",
                  "reply_to": "Reply-to address",
                  "host": "SMTP host", "port": "Port", "is_active": "Use these settings for all outgoing email",
                  "postmark_stream": "Message stream"}
        help_texts = {"postmark_stream": "Postmark → your server → Message Streams → the stream's ID. "
                                         "Leave as outbound for the default transactional stream."}

    def clean_postmark_stream(self):
        stream = (self.cleaned_data.get("postmark_stream") or "").strip() or "outbound"
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", stream):
            raise forms.ValidationError("Copy the stream ID exactly as Postmark shows it "
                                        "(lowercase letters, digits and hyphens).")
        return stream

    def clean(self):
        data = super().clean()
        provider = data.get("provider")
        if provider == EmailSettings.Provider.CONSOLE:
            return data
        if not data.get("username") and provider not in API_PROVIDERS:
            self.add_error("username", "Required for this provider.")
        if not data.get("password") and not self.instance.has_password:
            self.add_error("password", "Required for this provider.")
        elif not data.get("password") and not self.instance._state.adding and provider != self.instance.provider:
            # the saved secret belongs to the old provider (e.g. a Gmail app password is not a Brevo API key)
            self.add_error("password", "You changed the provider: enter the password / key for the new one.")
        if provider == EmailSettings.Provider.BREVO_API and (data.get("password") or "").startswith("xsmtpsib-"):
            self.add_error("password", "That is a Brevo SMTP key. Use an API key (starts with xkeysib-) "
                                       "from SMTP & API → API keys, or choose “Brevo (SMTP relay)”.")
        if provider == EmailSettings.Provider.POSTMARK and (data.get("password") or "").startswith(("xkeysib-", "xsmtpsib-")):
            self.add_error("password", "That is a Brevo key. Use the Postmark Server API token "
                                       "(your server → API Tokens).")
        if provider == EmailSettings.Provider.SMTP and not data.get("host"):
            self.add_error("host", "Enter the SMTP server host name.")
        return data

    def save(self, commit=True):
        obj = super().save(commit=False)
        if self.cleaned_data.get("password"):
            obj.set_password(self.cleaned_data["password"])
        if commit:
            obj.save()
        return obj


class EmailCooldownForm(forms.ModelForm):
    """When receiving servers keep blocking the main email service: how many blocks, in what time,
    and for how long the backup then takes over (EmailCooldownSettings, failover.note_block)."""

    class Meta:
        model = EmailCooldownSettings
        fields = ["enabled", "blocks", "window_minutes", "cooldown_minutes", "all_providers_at", "all_blocks"]
        labels = {"enabled": "Cool down the main service when receiving servers keep blocking it",
                  "blocks": "Blocks", "window_minutes": "Within (minutes)", "cooldown_minutes": "Cooldown (minutes)",
                  "all_providers_at": "Providers cooling down at once",
                  "all_blocks": "Blocks from all providers together"}
        help_texts = {"all_providers_at": "When this many providers (e.g. Gmail and Yahoo) are cooling down at "
                                          "the same time, every email skips the main service.",
                      "all_blocks": "Or when this many blocks from any providers arrive within the same time."}

    LIMITS = {"blocks": (1, 100), "window_minutes": (1, 240), "cooldown_minutes": (1, 1440),
              "all_providers_at": (1, 20), "all_blocks": (1, 500)}

    def clean(self):
        data = super().clean()
        for name, (low, high) in self.LIMITS.items():
            value = data.get(name)
            if value is not None and not low <= value <= high:
                self.add_error(name, f"Enter a number from {low} to {high}.")
        return data


class InboxFullForm(forms.ModelForm):
    """Waits after "inbox full" bounces, and when the address goes on the bounced list (InboxFullSettings)."""

    class Meta:
        model = InboxFullSettings
        fields = ["first_wait_minutes", "second_wait_minutes", "later_wait_minutes", "block_after", "within_hours"]
        labels = {"first_wait_minutes": "Wait after the 1st bounce (minutes)",
                  "second_wait_minutes": "Wait after the 2nd bounce (minutes)",
                  "later_wait_minutes": "Wait after the 3rd and later (minutes)",
                  "block_after": "Add to the bounced list after this many bounces",
                  "within_hours": "Count bounces within (hours)"}
        help_texts = {"block_after": "0 = never add it automatically."}

    LIMITS = {"first_wait_minutes": (1, 1440), "second_wait_minutes": (1, 1440), "later_wait_minutes": (1, 1440),
              "block_after": (0, 50), "within_hours": (1, 720)}

    def clean(self):
        data = super().clean()
        for name, (low, high) in self.LIMITS.items():
            value = data.get(name)
            if value is not None and not low <= value <= high:
                self.add_error(name, f"Enter a number from {low} to {high}.")
        return data


class BackupEmailSettingsForm(EmailSettingsForm):
    """The backup email service (EmailSettings row pk=2), used when the main service fails to send.
    The same credentials form, without the console provider (it would "send" nothing and hide the
    failure) and without a Reply-to (the main service's is used)."""

    class Meta(EmailSettingsForm.Meta):
        fields = ["provider", "username", "from_email", "from_name", "host", "port", "security", "postmark_stream",
                  "is_active", "backup_for_bulk"]
        labels = {**EmailSettingsForm.Meta.labels,
                  "is_active": "Use this service when the main email service fails",
                  "backup_for_bulk": "Also use it for bulk messages"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["provider"].choices = [(value, label) for value, label in EmailSettings.Provider.choices
                                           if value != EmailSettings.Provider.CONSOLE]

    def clean(self):
        data = super().clean()
        main = EmailSettings.objects.filter(pk=EmailSettings.MAIN_PK).first()
        username = (data.get("username") or "").strip().lower()
        if main and username and data.get("provider") == main.provider and username == main.username.strip().lower():
            self.add_error("username", "This is the main service's own account, so it would fail at the same time. "
                                       "Use a different service or account as the backup.")
        return data


class TestEmailForm(forms.Form):
    to = forms.EmailField(label="Send a test email to")


class SmsSettingsForm(forms.ModelForm):
    api_key = forms.CharField(
        widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}), required=False,
        label="API key", help_text="Stored encrypted. Leave blank to keep the saved one.")

    class Meta:
        model = SmsSettings
        fields = ["provider", "username", "sender_name", "api_url", "is_active"]
        labels = {"username": "API username (MiM SMS login email)", "sender_name": "Sender ID",
                  "api_url": "API base URL", "is_active": "Use these settings for all outgoing SMS"}

    def clean_username(self):
        return self.cleaned_data["username"].strip()

    def clean_sender_name(self):
        return self.cleaned_data["sender_name"].strip()

    def clean(self):
        data = super().clean()
        if data.get("provider") == SmsSettings.Provider.CONSOLE:
            return data
        if not data.get("username"):
            self.add_error("username", "Required: the email you use to sign in at sms.mimsms.com.")
        if not data.get("api_key") and not self.instance.has_api_key:
            self.add_error("api_key", "Required: copy it from sms.mimsms.com → Utility → Developer.")
        if not data.get("sender_name"):
            self.add_error("sender_name", "Required: an approved Sender ID from sms.mimsms.com → Utility → Sender ID.")
        return data

    def save(self, commit=True):
        obj = super().save(commit=False)
        if self.cleaned_data.get("api_key"):
            obj.set_api_key(self.cleaned_data["api_key"].strip())
        if commit:
            obj.save()
        return obj


class TestSmsForm(forms.Form):
    phone = forms.CharField(max_length=20, label="Send a test SMS to")

    def clean_phone(self):
        phone = normalize_phone(self.cleaned_data["phone"])
        validate_phone(phone)
        return phone


class SystemEmailForm(forms.Form):
    """Wording of one registered system email (see notifications.services.register_system_email)."""
    subject = forms.CharField(max_length=200)
    body = forms.CharField(widget=forms.Textarea(attrs={"rows": 12}), max_length=10000, strip=False)

    def __init__(self, *args, email, **kwargs):
        super().__init__(*args, prefix=email.key, **kwargs)
        self.email = email

    def clean_subject(self):
        subject = " ".join(self.cleaned_data["subject"].split())  # one line
        if not subject:
            raise forms.ValidationError("Enter a subject.")
        return subject

    def clean_body(self):
        body = self.cleaned_data["body"].replace("\r\n", "\n")
        if not body.strip():
            raise forms.ValidationError("Enter the email text.")
        return body

    def clean(self):
        data = super().clean()
        if "subject" in data and "body" in data:
            for problem in notify.template_problems(self.email, data["subject"], data["body"]):
                self.add_error("body", problem)
        return data


class EmailDomainRuleForm(forms.ModelForm):
    """A misspelt email domain the registration form should catch (Email domain rules page)."""
    class Meta:
        from apps.registration.models import EmailDomainRule
        model = EmailDomainRule
        fields = ["pattern", "action", "correct_to", "note", "active"]
        labels = {"pattern": "Domain after @", "correct_to": "Correct domain"}
        help_texts = {
            "pattern": "Exactly as students type it, e.g. gemail.com. Use * for any letters: *gmail.com catches 12gmail.com.",
            "note": "Optional: why it was added.",
        }

    def __init__(self, *args, **kwargs):
        from apps.registration.validators import POPULAR_DOMAINS
        super().__init__(*args, **kwargs)
        self.fields["correct_to"] = forms.ChoiceField(label="Correct domain",
                                                      choices=[(d, d) for d in POPULAR_DOMAINS])

    def clean_pattern(self):
        from apps.registration.validators import LEGIT_LOOKALIKES, POPULAR_DOMAINS, pattern_matches
        p = self.cleaned_data["pattern"].strip().lower().lstrip("@")
        if not re.fullmatch(r"[a-z0-9*][a-z0-9.*-]*\.[a-z0-9*-]+", p) or "**" in p:
            raise forms.ValidationError("Write a domain like gemail.com (letters, digits, dots, - and *).")
        if p.replace("*", "") == "" or len(p.replace("*", "").replace(".", "")) < 3:
            raise forms.ValidationError("Too broad: write more of the domain.")
        hit = [d for d in POPULAR_DOMAINS if pattern_matches(p, d)]
        if hit:
            raise forms.ValidationError(f"This would catch the real address {hit[0]}, so it can't be a rule.")
        if p in LEGIT_LOOKALIKES and self.data.get("action") == "block":
            raise forms.ValidationError(f"{p} is a real email provider: use Warn so students can keep it.")
        return p


class RegistrationWindowForm(forms.ModelForm):
    """Dashboard -> Registration window. Times are entered in Bangladesh time (TIME_ZONE)."""
    DT = {"type": "datetime-local", "step": "60"}

    class Meta:
        from apps.registration.models import RegistrationWindow
        model = RegistrationWindow
        fields = ["opens_at", "closes_at", "override", "grace_minutes", "countdown_days",
                  "before_message_html", "after_message_html"]
        labels = {"opens_at": "Opens (Bangladesh time)", "closes_at": "Closes (Bangladesh time)",
                  "override": "Open or closed", "grace_minutes": "Grace time (minutes)",
                  "countdown_days": "Show “closes on …” on the form from (days before)",
                  "before_message_html": "Message before it opens", "after_message_html": "Message after it closes"}
        help_texts = {
            "opens_at": "Leave empty to open straight away.",
            "closes_at": "Leave empty to never close.",
            "grace_minutes": "Someone already filling in the form at the close can still finish for this long.",
            "countdown_days": "0 = don't show it.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("opens_at", "closes_at"):
            self.fields[name].widget = forms.DateTimeInput(attrs=self.DT, format="%Y-%m-%dT%H:%M")
            self.fields[name].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"]
        for name in ("before_message_html", "after_message_html"):
            self.fields[name].widget = forms.Textarea(attrs={"rows": 8, "data-richtext": "1"})

    def clean_before_message_html(self):
        from apps.core.richtext import clean
        return clean(self.cleaned_data.get("before_message_html", ""))

    def clean_after_message_html(self):
        from apps.core.richtext import clean
        return clean(self.cleaned_data.get("after_message_html", ""))

    def clean(self):
        data = super().clean()
        opens, closes = data.get("opens_at"), data.get("closes_at")
        if opens and closes and closes <= opens:
            self.add_error("closes_at", "The closing time must be after the opening time.")
        for name, (low, high) in {"grace_minutes": (0, 240), "countdown_days": (0, 60)}.items():
            value = data.get(name)
            if value is not None and not low <= value <= high:
                self.add_error(name, f"Enter a number from {low} to {high}.")
        return data


class RegistrationInviteForm(forms.Form):
    note = forms.CharField(max_length=200, label="Who it's for, and why",
                           help_text="For example: Rahim, Tongi school, missed the deadline because of an email problem.")
    hours = forms.IntegerField(min_value=1, max_value=720, initial=48, label="Valid for (hours)")
    max_uses = forms.IntegerField(min_value=1, max_value=200, initial=1, label="How many registrations it allows")


class SmsAlertForm(forms.ModelForm):
    """When to warn that the MiM SMS balance is low (notifications.sms_balance)."""

    class Meta:
        model = SmsSettings
        fields = ["balance_alert_below", "balance_alert_email"]
        labels = {"balance_alert_below": "Warn when the balance is below (Taka)",
                  "balance_alert_email": "Also email the Super Admins (at most every 6 hours)"}

    def clean_balance_alert_below(self):
        value = self.cleaned_data["balance_alert_below"]
        if value < 0 or value > 1_000_000:
            raise forms.ValidationError("Enter an amount from 0 to 1,000,000.")
        return value
