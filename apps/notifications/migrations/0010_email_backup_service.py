# Backup email service (Dashboard -> Email & SMS settings): row pk=2 of email_settings is used when
# the main service (row pk=1) fails. This adds its one extra option. The column keeps a database
# default, so the code running before and after the deploy can both write to the table.
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('notifications', '0009_notificationlog_change_kind'),
    ]

    operations = [
        migrations.AddField(
            model_name='emailsettings',
            name='backup_for_bulk',
            field=models.BooleanField(db_default=False, default=False),
        ),
    ]
