from django.db import migrations

from apps.core.sql import append_only, forbid_delete, run


class Migration(migrations.Migration):
    """Database-level guarantees: papers, scans, sheets and events are never deleted; a decision a
    person made about a sheet can be neither changed nor removed."""
    dependencies = [("exams", "0001_initial"), ("core", "0002_integrity_triggers")]
    operations = run(migrations, [forbid_delete("exam_events"), forbid_delete("exam_papers"),
                                  forbid_delete("exam_scans"), forbid_delete("exam_sheets"),
                                  append_only("exam_decisions")])
