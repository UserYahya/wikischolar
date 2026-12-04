# The verification code email now opens with a line saying what the code is for and which address it was
# sent to. A Super Admin may have customised its wording on Dashboard -> System emails; the saved text is
# what gets sent, so add the line there too: in place of the old "Your WikiScholar verification code is:"
# opening, or at the top. Texts that already use {email} are left alone. A saved subject still reading the old
# default gets the code at the end, like the new default ("Your WikiScholar verification code is {code}").
from django.db import migrations

LINE = "Use this code to complete your WikiScholar registration for {email}."
OLD_OPENING = "Your WikiScholar verification code is:"
OLD_SUBJECT = "Your WikiScholar verification code"
NEW_SUBJECT = "Your WikiScholar verification code is {code}"


def add_line(body):
    if "{email}" in body:
        return body
    lines = body.split("\n")
    at = next((i for i, line in enumerate(lines) if line.strip() == OLD_OPENING), None)
    if at is not None:
        lines[at] = LINE
        return "\n".join(lines)
    return f"{LINE}\n\n{body.lstrip(chr(10))}"


def forwards(apps, schema_editor):
    EmailTemplate = apps.get_model("notifications", "EmailTemplate")
    for row in EmailTemplate.objects.filter(key="registration.otp", is_customized=True):
        body = add_line(row.body)
        subject = NEW_SUBJECT if row.subject.strip() == OLD_SUBJECT else row.subject
        if (body, subject) != (row.body, row.subject):
            row.body, row.subject = body, subject
            row.save(update_fields=["body", "subject"])


class Migration(migrations.Migration):
    dependencies = [
        ("registration", "0011_photo_consent"),
        ("notifications", "0012_emailsettings_postmark_stream"),
    ]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
