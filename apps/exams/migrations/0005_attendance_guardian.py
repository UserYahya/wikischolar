"""Attendance is marked at the door of the hall: a guardian can be noted with the student, and the
set written in the paper register is no longer typed in (the register has no Set column now)."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def stop_waiting_for_the_register(apps, schema_editor):
    """A sheet that waited only because its set bubble differed from the set typed in from the
    register stops waiting for that. Its status is worked out as everywhere else, without the
    check of the answers against the other sets: that check runs again before any marking."""
    Sheet = apps.get_model("exams", "Sheet")
    for sheet in Sheet.objects.filter(set_issue="register").exclude(status="void"):
        status = "needs_id" if sheet.candidate_id is None else ("needs_review" if sheet.doubts else "ok")
        Sheet.objects.filter(pk=sheet.pk).update(set_issue="", status=status)
    Sheet.objects.filter(set_issue="register").update(set_issue="")


class Migration(migrations.Migration):

    dependencies = [
        ('exams', '0004_candidate_set_given'),
        ('registration', '0014_seed_email_domain_rules'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(stop_waiting_for_the_register, migrations.RunPython.noop),
        migrations.RemoveConstraint(
            model_name='candidate',
            name='exam_candidate_set_given',
        ),
        migrations.RemoveField(
            model_name='candidate',
            name='set_given',
        ),
        migrations.AddField(
            model_name='candidate',
            name='guardian_present',
            field=models.BooleanField(default=False, help_text='A guardian came with the student (only for a student marked present).'),
        ),
        migrations.AlterField(
            model_name='candidate',
            name='is_present',
            field=models.BooleanField(blank=True, help_text='Marked at the door of the exam hall. Empty = not marked.', null=True),
        ),
        migrations.AlterField(
            model_name='candidate',
            name='marked_at',
            field=models.DateTimeField(blank=True, help_text='When the attendance as it now stands was marked.', null=True),
        ),
        migrations.AlterField(
            model_name='candidate',
            name='marked_by',
            field=models.ForeignKey(blank=True, help_text='Who marked the attendance as it now stands.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddConstraint(
            model_name='candidate',
            constraint=models.CheckConstraint(condition=models.Q(('guardian_present', False), models.Q(('is_present', True), ('is_present__isnull', False)), _connector='OR'), name='exam_candidate_guardian_with_student'),
        ),
    ]
