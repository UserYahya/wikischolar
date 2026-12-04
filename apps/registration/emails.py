"""The registration module's system emails. Their wording can be changed by a Super Admin on
Dashboard -> System emails; the defaults below are used until then (and after "Reset to default")."""
from django.conf import settings

from apps.notifications import html_email
from apps.notifications import services as notify

OTP = "registration.otp"
CONFIRMATION = "registration.confirmation"
CHANGED = "registration.changed"

# Exam announcements are sent by email, so the confirmation asks students to keep checking it.
# (Migration 0010 adds the same line to a customised confirmation saved before it existed.)
EXAM_EMAIL_LINE = ("Please check this email address regularly: exam announcements and other WikiScholar updates "
                   "will be sent here.")

# One line saying what the code is for, so the code email doesn't read as a bare number to spam filters.
# (Migration 0012 adds it to a customised code email saved before it existed.)
OTP_CONTEXT_LINE = "Use this code to complete your WikiScholar registration for {email}."

_STUDENT_PLACEHOLDERS = {
    "student_name": "student's full name",
    "wikischolar_id": "the new WikiScholar ID, e.g. WS-2027-000001",
    "details": "all registration details, one per line (name, guardian, district, thana / upazila, school, class, "
               "section, roll / student ID, phone, who filled in the form); a table in the HTML email",
    "gender": "gender",
    "guardian": "guardian's name and relation, e.g. Karim Uddin (Father)",
    "district": "district",
    "region": "region (may be empty)",
    "thana": "thana / upazila",
    "school": "school name",
    "current_class": "class, e.g. Class 8",
    "class_roll": "class roll (may be empty)",
    "student_id_sid": "school student ID (may be empty)",
    "section": "class section (may be empty)",
    "phone": "mobile number",
    "email": "email address",
    "filled_by": "who filled in the form: The student / The student's guardian",
    "contact_email": "the programme's contact address (WS_CONTACT_EMAIL)",
}

_SAMPLE_SUMMARY = {
    "wikischolar_id": "WS-2027-000123", "student_name": "Rahim Uddin",
    "gender": "Male", "guardian": "Karim Uddin (Father)", "district": "Gazipur", "region": "Dhaka",
    "thana": "Tongi", "school": "Tongi Government High School", "current_class": "Class 8",
    "class_roll": "12", "student_id_sid": "", "section": "B", "phone": "01712345678", "email": "rahim@gmail.com",
    "filled_by": "The student's guardian",
}


def details_rows(s):
    """The registration summary as (label, value) pairs (s = registration.services.summary())."""
    district = s["district"] + (f" ({s['region']} region)" if s.get("region") else "")
    rows = [("Name", s["student_name"]), ("Guardian", s["guardian"]), ("District", district),
            ("Thana / Upazila", s["thana"]), ("School", s["school"]), ("Class", s["current_class"])]
    for label, key in (("Section", "section"), ("Class roll", "class_roll"), ("Student ID", "student_id_sid")):
        if s.get(key):
            rows.append((label, s[key]))
    return rows + [("Phone", s["phone"]), ("Form filled in by", s["filled_by"])]


def details_block(s):
    """The registration summary as plain-text lines (the table in the HTML email)."""
    return "\n".join(f"{label}: {value}" for label, value in details_rows(s))


# The change notice uses the student placeholders too, plus {changes}.
_CHANGE_PLACEHOLDERS = {
    **_STUDENT_PLACEHOLDERS,
    "wikischolar_id": "the student's WikiScholar ID, e.g. WS-2027-000001",
    "details": "all registration details after the change, one per line; a table in the HTML email",
    "changes": "what changed, one per line, e.g. \"Class: Class 8 (was: Class 7)\"; a table in the HTML email",
}

_SAMPLE_CHANGES = [("Class", "Class 7", "Class 8"), ("Section", "not given", "B")]


def changes_block(rows):
    """[(label, old, new), ...] as plain-text lines (the table in the HTML email)."""
    return "\n".join(f"{label}: {new} (was: {old})" for label, old, new in rows)


def confirmation_values(s):
    """Placeholder values for the confirmation email, from registration.services.summary()."""
    keys = set(_STUDENT_PLACEHOLDERS) - {"details", "contact_email"}
    values = {k: s.get(k, "") for k in keys}
    values.update(details=details_block(s), contact_email=settings.WIKISCHOLAR["CONTACT_EMAIL"])
    values["upazila"] = values["thana"]  # wording saved before Oct 2026 may still say {upazila}
    values["_rows"] = details_rows(s)  # for the HTML table; not a placeholder
    return values


def change_values(s, rows):
    """Placeholder values for the change notice: the confirmation's values plus the changes."""
    values = confirmation_values(s)
    values.update(changes=changes_block(rows), _changes=rows)
    return values


def _otp_html(values):
    return {"code": html_email.code_box(values.get("code", ""))}


def _confirmation_html(values):
    return {"wikischolar_id": html_email.highlight(values.get("wikischolar_id", "")),
            "details": html_email.details_table(values.get("_rows", []))}


def _change_html(values):
    return {"changes": html_email.changes_table(values.get("_changes", [])),
            "details": html_email.details_table(values.get("_rows", []))}


def register():
    notify.register_system_email(notify.SystemEmail(
        key=OTP,
        label="Email verification code (OTP)",
        description="Sent when someone clicks “Send verification code” on the registration form.",
        subject="Your WikiScholar verification code is {code}",
        body=(f"{OTP_CONTEXT_LINE}\n\n"
              "{code}\n\n"
              "It expires in {minutes} minutes. If you didn't request it, you can ignore this email.\n"),
        placeholders={"code": "the 6-digit verification code", "minutes": "how many minutes the code is valid",
                      "email": "the email address the code was sent to"},
        required=("code",),
        sample={"code": "123456", "minutes": str(settings.WIKISCHOLAR["OTP_TTL_MINUTES"]), "email": "rahim@gmail.com"},
        html_values=_otp_html,
        links=False,  # no links or web addresses at all, to keep the code email as deliverable as possible
    ))
    notify.register_system_email(notify.SystemEmail(
        key=CONFIRMATION,
        label="Registration confirmation",
        description="Sent right after a student registers successfully.",
        subject="WikiScholar registration complete: {wikischolar_id}",
        body=("Dear {student_name},\n\n"
              "Your WikiScholar registration is complete.\n\n"
              "WikiScholar ID: {wikischolar_id}\n\n"
              "{details}\n\n"
              "Please use this ID in all future communication with WikiScholar.\n"
              f"{EXAM_EMAIL_LINE}\n"
              "Questions? Contact us: {contact_email}\n"),
        placeholders=_STUDENT_PLACEHOLDERS,
        required=("wikischolar_id",),
        sample=confirmation_values(_SAMPLE_SUMMARY),
        html_values=_confirmation_html,
    ))
    notify.register_system_email(notify.SystemEmail(
        key=CHANGED,
        label="Registration details changed",
        description="Sent when an admin edits a student on the dashboard and ticks “Email the student about this "
                    "change”. Goes to the student's email address as saved (the new one, if it was changed).",
        subject="Your WikiScholar details were updated: {wikischolar_id}",
        body=("Dear {student_name},\n\n"
              "We have updated your WikiScholar registration (WikiScholar ID: {wikischolar_id}).\n\n"
              "What changed:\n\n"
              "{changes}\n\n"
              "Your registration details now:\n\n"
              "{details}\n\n"
              "If anything here is wrong, please reply to this email or contact us: {contact_email}\n"),
        placeholders=_CHANGE_PLACEHOLDERS,
        required=("changes",),
        sample=change_values(_SAMPLE_SUMMARY, _SAMPLE_CHANGES),
        html_values=_change_html,
    ))
