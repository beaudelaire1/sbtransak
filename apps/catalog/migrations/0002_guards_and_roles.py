"""Garde-fous en base et permissions des rôles (SPEC §11, ARCHITECTURE §7.3)."""

from django.db import migrations

from apps.core.db import append_only
from apps.identity.api import sync_role_permissions


def forwards(apps, schema_editor):
    sync_role_permissions(apps, ["catalog"])


class Migration(migrations.Migration):
    dependencies = [("catalog", "0001_initial"), ("core", "0003_extensions_and_guards"), ("identity", "0003_operations_roles")]

    operations = [
        append_only("catalog_productstatuschange"),
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
