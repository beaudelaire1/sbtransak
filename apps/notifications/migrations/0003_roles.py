from django.db import migrations

from apps.identity.api import sync_role_permissions


def forwards(apps, schema_editor):
    sync_role_permissions(apps, ["notifications"])


class Migration(migrations.Migration):
    dependencies = [("notifications", "0002_alter_emailmessage_options_notification"), ("identity", "0002_roles")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
