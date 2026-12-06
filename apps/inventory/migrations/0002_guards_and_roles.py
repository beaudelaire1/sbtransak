"""Garde-fous en base et permissions des rôles (SPEC §11, ARCHITECTURE §7.3)."""

from django.db import migrations

from apps.core.db import append_only
from apps.identity.api import sync_role_permissions


def forwards(apps, schema_editor):
    sync_role_permissions(apps, ["inventory"])


class Migration(migrations.Migration):
    dependencies = [("inventory", "0001_initial"), ("core", "0003_extensions_and_guards"), ("identity", "0003_operations_roles")]

    operations = [
        append_only("inventory_stockmovement"),
        append_only("inventory_allocationstatuschange"),
        append_only("inventory_stockcountstatuschange"),
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
