"""Garde-fous en base et permissions des rôles (SPEC §11, ARCHITECTURE §7.3)."""

from django.db import migrations

from apps.identity.api import sync_role_permissions


def forwards(apps, schema_editor):
    sync_role_permissions(apps, ["autodata"])


class Migration(migrations.Migration):
    dependencies = [("autodata", "0001_initial"), ("identity", "0003_operations_roles")]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
