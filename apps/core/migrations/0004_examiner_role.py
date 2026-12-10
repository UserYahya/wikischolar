# New role "examiner" (assigned exams only). Only the field's choices change: no database change.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0003_organiser_role'),
    ]

    operations = [
        migrations.AlterField(
            model_name='admin',
            name='role',
            field=models.CharField(choices=[('super_admin', 'Super Admin'), ('admin', 'Admin'), ('viewer', 'Read-only Viewer'), ('organiser', 'Organiser (statistics only)'), ('examiner', 'Examiner (assigned exams only)')], default='viewer', max_length=20),
        ),
    ]
