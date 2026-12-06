"""Moves the misspelt domains that used to be hard-coded in validators.py into the dashboard-managed
table, plus "gemail.com" (a new hard-bounce pattern, 6 Dec 2026)."""
from django.db import migrations

BLOCK = {
    "gamil.com": "gmail.com", "gnail.com": "gmail.com", "gmial.com": "gmail.com", "gmai.com": "gmail.com",
    "gmail.co": "gmail.com", "gmail.con": "gmail.com", "gmail.cm": "gmail.com", "gmaill.com": "gmail.com",
    "gemail.com": "gmail.com",
    "hotmial.com": "hotmail.com", "hotmai.com": "hotmail.com", "hotmil.com": "hotmail.com",
    "yaho.com": "yahoo.com", "yahooo.com": "yahoo.com", "yahoo.con": "yahoo.com",
    "outlok.com": "outlook.com", "outllook.com": "outlook.com",
}
WARN = {"email.com": "gmail.com", "mail.com": "gmail.com"}


def seed(apps, schema_editor):
    Rule = apps.get_model("registration", "EmailDomainRule")
    for rules, action in ((BLOCK, "block"), (WARN, "warn")):
        for pattern, correct in rules.items():
            Rule.objects.get_or_create(pattern=pattern, defaults={
                "action": action, "correct_to": correct, "note": "Added with the rules page (was in code)"})


class Migration(migrations.Migration):
    dependencies = [("registration", "0013_email_domain_rules")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
